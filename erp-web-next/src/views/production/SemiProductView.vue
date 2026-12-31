<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">半成品中心</h2>
        <p class="page-subtitle">统一管理生产制造过程中的半成品档案（如 PCBA 贴片板、已烧录模块）、实时库存与加工成本</p>
      </div>
      <div class="filter-right">
        <el-input
          v-model="filters.q"
          placeholder="搜索条码 / 半成品名称 / 规格"
          clearable
          style="width: 220px;"
          @keyup.enter="onSearch"
          @clear="onSearch"
        />
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openModal(null)">+ 新建半成品</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无半成品档案（可在此新建，或在委外加工单目标产品中快速新建）">
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="bar_code" label="条码" width="132">
          <template #default="{ row }"><span class="mono-code">{{ row.bar_code || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="半成品名称" min-width="175" show-overflow-tooltip>
          <template #default="{ row }">
            <span style="font-weight: 500;">{{ row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="standard" label="规格型号" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">{{ row.standard || '-' }}</template>
        </el-table-column>
        <el-table-column prop="unit" label="单位" width="68" align="center" />
        <el-table-column label="实时库存" width="100" align="right">
          <template #default="{ row }"><b class="tabular-nums">{{ fmtNum(row.total_stock) }}</b></template>
        </el-table-column>
        <el-table-column label="最新加工成本" width="128" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.latest_cost || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="关联委外单" width="98" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ row.outsource_count || 0 }} 单</span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip>
          <template #default="{ row }">{{ row.remark || '-' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="88" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="isRowInvalid(row) ? 'danger' : 'ok'" />
              {{ isRowInvalid(row) ? '已失效' : '有效' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="155" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-popconfirm title="确认将该半成品置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference>
                  <el-button link type="danger">失效</el-button>
                </template>
              </el-popconfirm>
            </template>
          </template>
        </el-table-column>
      </el-table>

      <div style="display: flex; justify-content: flex-end; margin-top: 14px;">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.size"
          :page-sizes="[20, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadList"
          @size-change="onSearch"
        />
      </div>
    </div>

    <!-- 新建 / 编辑半成品弹窗 -->
    <el-dialog v-model="modalVisible" :title="form.id ? '编辑半成品' : '新建半成品'" width="500px">
      <el-form label-width="106px">
        <el-form-item label="半成品名称" required>
          <el-input v-model="form.name" placeholder="如：24G雷达PCBA半成品" />
        </el-form-item>
        <el-form-item label="规格型号">
          <el-input v-model="form.standard" placeholder="选填，如：V2.0 贴片板" />
        </el-form-item>
        <el-form-item label="基本单位">
          <el-input v-model="form.unit" placeholder="默认 PCS" />
        </el-form-item>
        <el-form-item label="半成品条码">
          <el-input v-model="form.bar_code" placeholder="留空自动生成（SEMI-xxxx）" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" placeholder="选填工序说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="modalVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>

    <!-- 详情抽屉 -->
    <el-drawer v-model="detailVisible" :title="activeRow ? `半成品详情 — ${activeRow.name}` : '半成品详情'" size="520px">
      <template v-if="activeRow">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="条码"><span class="mono-code">{{ activeRow.bar_code || '-' }}</span></el-descriptions-item>
          <el-descriptions-item label="单位">{{ activeRow.unit || 'PCS' }}</el-descriptions-item>
          <el-descriptions-item label="半成品名称" :span="2">{{ activeRow.name }}</el-descriptions-item>
          <el-descriptions-item label="规格型号" :span="2">{{ activeRow.standard || '-' }}</el-descriptions-item>
          <el-descriptions-item label="实时库存"><b class="tabular-nums">{{ fmtNum(activeRow.total_stock) }}</b></el-descriptions-item>
          <el-descriptions-item label="最新加工成本"><span class="tabular-nums">¥{{ fmtMoney(activeRow.latest_cost || 0, 6) }}</span></el-descriptions-item>
          <el-descriptions-item label="关联委外单">{{ activeRow.outsource_count || 0 }} 单</el-descriptions-item>
          <el-descriptions-item label="存放货架">{{ activeRow.position || '-' }}</el-descriptions-item>
          <el-descriptions-item label="备注" :span="2">{{ activeRow.remark || '-' }}</el-descriptions-item>
        </el-descriptions>
        <AuditMetaBar :record="activeRow" />
      </template>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney, fmtNum } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })
const filters = reactive({ q: '', isValid: '0' })

const modalVisible = ref(false)
const form = reactive({ id: null, name: '', standard: '', unit: 'PCS', bar_code: '', remark: '' })

const detailVisible = ref(false)
const activeRow = ref(null)

function onSearch() {
  pagination.page = 1
  loadList()
}

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/semi-materials', {
      params: { q: filters.q, is_valid: filters.isValid, page: pagination.page, page_size: pagination.size }
    })
    rows.value = res?.items || []
    pagination.total = Number(res?.total || 0)
  } catch (e) {
    ElMessage.error(e.message || '加载半成品中心失败')
  } finally {
    loading.value = false
  }
}

function openModal(row) {
  Object.assign(form, {
    id: row?.id || null,
    name: row?.name || '',
    standard: row?.standard || '',
    unit: row?.unit || 'PCS',
    bar_code: row?.bar_code || '',
    remark: row?.remark || ''
  })
  modalVisible.value = true
}

function openDetail(row) {
  activeRow.value = row
  detailVisible.value = true
}

async function submitForm() {
  if (!form.name.trim()) return ElMessage.warning('请输入半成品名称')
  saving.value = true
  try {
    if (form.id) {
      await apiHttp.put(`/erp-v2/semi-materials/${form.id}`, { ...form })
      ElMessage.success('半成品已更新')
    } else {
      await apiHttp.post('/erp-v2/semi-materials', { ...form })
      ElMessage.success('半成品已新建')
    }
    modalVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function invalidateRow(row) {
  try {
    await apiHttp.delete(`/erp-v2/semi-materials/${row.id}`)
    ElMessage.success('半成品已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

onMounted(loadList)
</script>
