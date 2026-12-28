<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">货架管理</h2>
        <p class="page-subtitle">严格 DDD 仓库边界：全部库位货架编码、分区与上架物料集中在此维护</p>
      </div>
      <div class="filter-right">
        <el-input v-model="keyword" placeholder="搜货架编码 / 分区 / 仓库" clearable style="width: 210px;" />
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openEdit(null)">新增货架</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="filteredRows" v-loading="loading" empty-text="暂无货架数据">
        <el-table-column prop="location_code" label="货架编码" width="160">
          <template #default="{ row }"><span class="mono-code" style="font-weight: 600;">{{ row.location_code }}</span></template>
        </el-table-column>
        <el-table-column prop="depot_name" label="所属仓库" width="130" />
        <el-table-column prop="zone_name" label="库区" width="130" />
        <el-table-column prop="remark" label="备注说明" min-width="190" show-overflow-tooltip />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span class="status-pill"><span class="status-dot" :class="Number(row.enabled) === 1 ? 'ok' : 'info'" />{{ Number(row.enabled) === 1 ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="170" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openMaterials(row)">上架物料</el-button>
            <el-button link @click="openEdit(row)">编辑</el-button>
            <el-popconfirm title="确认停用并失效该货架吗？" @confirm="removeLocation(row.id)">
              <template #reference>
                <el-button link type="danger">失效</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 新增/编辑货架弹窗 -->
    <el-dialog v-model="dialogVisible" :title="form.id ? '编辑货架' : '新增货架'" width="460px">
      <el-form label-width="95px">
        <el-form-item label="所属仓库 *">
          <el-select v-model="form.depot_id" placeholder="请选择仓库" style="width: 100%;" :disabled="Boolean(form.id)">
            <el-option v-for="d in depots" :key="d.id" :label="d.depotName || d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="货架编码 *"><el-input v-model="form.location_code" placeholder="如 R01-A01-1-01" /></el-form-item>
        <el-form-item label="库区名称"><el-input v-model="form.zone_name" placeholder="如 电子料区 / 成品区" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" placeholder="选填" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveForm">保存</el-button>
      </template>
    </el-dialog>

    <!-- 货架上架物料抽屉 -->
    <el-drawer v-model="matDrawerVisible" :title="activeLoc ? `货架上架物料 — ${activeLoc.location_code}` : '上架物料'" size="58%">
      <el-table :data="locMaterials" v-loading="matLoading" size="small" empty-text="当前货架暂无上架物料">
        <el-table-column prop="bar_code" label="条码" width="135">
          <template #default="{ row }"><span class="mono-code">{{ row.bar_code || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="material_name" label="名称" min-width="140" show-overflow-tooltip />
        <el-table-column prop="standard" label="规格" min-width="130" show-overflow-tooltip />
        <el-table-column prop="stock_qty" label="货架库存" width="95" align="right" />
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, erpHttp } from '@/api/http'

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const depots = ref([])
const keyword = ref('')

const dialogVisible = ref(false)
const form = reactive({ id: null, depot_id: undefined, location_code: '', zone_name: '', remark: '' })

const matDrawerVisible = ref(false)
const matLoading = ref(false)
const activeLoc = ref(null)
const locMaterials = ref([])

const filteredRows = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return rows.value
  return rows.value.filter(
    (r) =>
      String(r.location_code || '').toLowerCase().includes(q) ||
      String(r.zone_name || '').toLowerCase().includes(q) ||
      String(r.depot_name || '').toLowerCase().includes(q)
  )
})

async function loadList() {
  loading.value = true
  try {
    const [locRes, depRes] = await Promise.allSettled([
      apiHttp.get('/erp-v2/depot-locations'),
      erpHttp.get('/depot/findDepotByCurrentUser')
    ])
    if (locRes.status === 'fulfilled') rows.value = locRes.value?.items || []
    if (depRes.status === 'fulfilled') depots.value = depRes.value?.data || []
  } catch (e) {
    ElMessage.error(e.message || '加载货架列表失败')
  } finally {
    loading.value = false
  }
}

function openEdit(row) {
  form.id = row?.id || null
  form.depot_id = row?.depot_id || depots.value[0]?.id
  form.location_code = row?.location_code || ''
  form.zone_name = row?.zone_name || ''
  form.remark = row?.remark || ''
  dialogVisible.value = true
}

async function saveForm() {
  if (!form.depot_id) return ElMessage.warning('请选择所属仓库')
  if (!form.location_code.trim()) return ElMessage.warning('请填写货架编码')
  saving.value = true
  try {
    if (form.id) {
      await apiHttp.put(`/erp-v2/depot-locations/${form.id}`, { ...form })
      ElMessage.success('已更新货架')
    } else {
      await apiHttp.post('/erp-v2/depot-locations', { ...form })
      ElMessage.success('已新增货架')
    }
    dialogVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function removeLocation(id) {
  try {
    await apiHttp.delete(`/erp-v2/depot-locations/${id}`)
    ElMessage.success('已失效该货架')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

async function openMaterials(row) {
  activeLoc.value = row
  matDrawerVisible.value = true
  matLoading.value = true
  try {
    const res = await apiHttp.get(`/erp-v2/depot-locations/${row.id}/materials`)
    locMaterials.value = res?.items || res?.materials || []
  } catch (e) {
    ElMessage.error(e.message || '加载货架物料失败')
  } finally {
    matLoading.value = false
  }
}

onMounted(loadList)
</script>
