<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">请购单</h2>
        <p class="page-subtitle">生产计划整包请购汇总、明细查看、审核自动转采购订单与强制结单</p>
      </div>
      <div class="filter-right">
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openEditor('add')">+ 新增请购单</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.number" placeholder="请购单号" clearable style="width: 155px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.materialParam" placeholder="采购商品（名称/规格/条码）" clearable style="width: 195px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.status" placeholder="审核状态" clearable style="width: 120px;" @change="onSearch">
          <el-option label="全部审核状态" value="" />
          <el-option label="未审核" value="0" />
          <el-option label="审核中" value="9" />
          <el-option label="已审核" value="1" />
          <el-option label="审核不通过" value="4" />
        </el-select>
        <el-select v-model="filters.execStatus" placeholder="执行状态" clearable style="width: 125px;" @change="onSearch">
          <el-option label="全部执行状态" value="" />
          <el-option label="未转采购" value="0" />
          <el-option label="部分转采购" value="1" />
          <el-option label="已转采购" value="2" />
        </el-select>
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-date-picker
          v-model="filters.dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="~"
          start-placeholder="创建开始"
          end-placeholder="创建结束"
          style="width: 230px;"
          @change="onSearch"
        />
        <el-input v-model="filters.remark" placeholder="备注" clearable style="width: 130px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无请购单">
        <el-table-column prop="number" label="请购单号" width="165">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column label="审核 / 执行状态" width="140" align="center">
          <template #default="{ row }">
            <div style="display: flex; flex-direction: column; align-items: center; gap: 4px;">
              <el-tooltip v-if="String(row.status) === '4' && row.auditRemark" :content="`驳回原因：${row.auditRemark}`" placement="top">
                <span class="status-pill"><span class="status-dot danger" />审核不通过</span>
              </el-tooltip>
              <span v-else class="status-pill">
                <span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />
                {{ auditStatusLabel(row.status) }}
              </span>
              <span class="mono-tag">{{ execStatusLabel(row.execStatus) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="materialsList" label="采购商品" min-width="200" show-overflow-tooltip />
        <el-table-column label="数量" width="82" align="right">
          <template #default="{ row }"><span class="tabular-nums">{{ Math.round(Number(row.materialCount || 0)) }}</span></template>
        </el-table-column>
        <el-table-column label="金额合计" width="110" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.totalPrice, 2) }}</span></template>
        </el-table-column>
        <el-table-column prop="userName" label="操作员" width="95" show-overflow-tooltip />
        <el-table-column prop="remark" label="备注" min-width="150" show-overflow-tooltip />
        <el-table-column prop="createTimeStr" label="创建时间" width="152" />
        <el-table-column prop="updateTimeStr" label="更新时间" width="152" />
        <el-table-column label="有效状态" width="88" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="isRowInvalid(row) ? 'danger' : 'ok'" />
              {{ isRowInvalid(row) ? '已失效' : '有效' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="275" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" v-perm="['0101', '2']" link type="primary" @click="openEditor('review', row)">审核并转采购订单</el-button>
              <el-button v-perm="['0101', '1']" link @click="openEditor('copy', row)">复制</el-button>
              <el-popconfirm
                v-if="Number(row.execStatus) === 1"
                title="确认强制结单？未转采购的剩余数量将不再继续下单。"
                @confirm="forceClose(row)"
              >
                <template #reference>
                  <el-button v-perm="['0101', '1']" link>强制结单</el-button>
                </template>
              </el-popconfirm>
              <el-popconfirm v-if="String(row.status) !== '1'" title="确认将该请购单置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference>
                  <el-button v-perm="['0101', '6']" link type="danger">失效</el-button>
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
          :page-sizes="[10, 20, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadList"
          @size-change="onSearch"
        />
      </div>
    </div>

    <el-drawer v-model="detailVisible" :title="activeRow ? `请购单明细 — ${activeRow.number}` : '请购单明细'" size="72%">
      <el-descriptions v-if="activeRow" :column="3" border size="small" style="margin-bottom: 14px;">
        <el-descriptions-item label="请购单号"><span class="mono-code">{{ activeRow.number }}</span></el-descriptions-item>
        <el-descriptions-item label="审核状态">{{ auditStatusLabel(activeRow.status) }}</el-descriptions-item>
        <el-descriptions-item label="执行状态">{{ execStatusLabel(activeRow.execStatus) }}</el-descriptions-item>
        <el-descriptions-item label="金额合计"><span class="mono-code">¥{{ fmtMoney(activeRow.totalPrice, 6) }}</span></el-descriptions-item>
        <el-descriptions-item label="请购总数">{{ Math.round(Number(activeRow.materialCount || 0)) }}</el-descriptions-item>
        <el-descriptions-item label="关联计划"><span class="mono-code">{{ activeRow.planNo || '-' }}</span></el-descriptions-item>
        <el-descriptions-item label="结算方式">{{ activeRow.settlementType === 'CREDIT' ? '货到/月结' : '先款后货' }}</el-descriptions-item>
        <el-descriptions-item label="备注" :span="2">{{ activeRow.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
      <el-table :data="detailItems" v-loading="detailLoading" size="small" border>
        <el-table-column prop="barCode" label="条码" width="120" />
        <el-table-column prop="name" label="物料名称" min-width="140" />
        <el-table-column prop="standard" label="规格" min-width="150" show-overflow-tooltip />
        <el-table-column prop="defaultSupplierName" label="默认供应商" width="125" show-overflow-tooltip />
        <el-table-column prop="unit" label="单位" width="64" align="center" />
        <el-table-column prop="operNumber" label="请购数量" width="90" align="right" />
        <el-table-column label="成本价" width="118" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.unitPrice || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="金额" width="122" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.allPrice || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="120" show-overflow-tooltip />
      </el-table>
      <AuditMetaBar :record="activeRow" />
    </el-drawer>

    <AuditDecisionDialog
      v-model="auditVisible"
      title="审核请购单"
      :subtitle="auditTarget?.number || ''"
      :loading="auditSaving"
      @confirm="submitAudit"
    />

    <BillEditorDrawer
      v-model="editorVisible"
      bill-kind="PURCHASE_APPLY"
      :mode="editorMode"
      :record="editorRecord"
      @saved="loadList"
    />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditDecisionDialog from '@/components/AuditDecisionDialog.vue'
import BillEditorDrawer from '@/components/BillEditorDrawer.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const route = useRoute()
const loading = ref(false)
const rows = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })

const filters = reactive({
  number: '',
  materialParam: '',
  status: '',
  execStatus: '',
  isValid: '0',
  dateRange: [],
  remark: ''
})

const detailVisible = ref(false)
const detailLoading = ref(false)
const activeRow = ref(null)
const detailItems = ref([])

const auditVisible = ref(false)
const auditSaving = ref(false)
const auditTarget = ref(null)

const editorVisible = ref(false)
const editorMode = ref('add')
const editorRecord = ref(null)

function auditStatusLabel(st) {
  return { '0': '未审核', '9': '审核中', '1': '已审核', '4': '审核不通过' }[String(st)] || String(st)
}

function execStatusLabel(ex) {
  return { 0: '未转采购', 1: '部分转采购', 2: '已转采购' }[Number(ex || 0)] || '未转采购'
}

function openEditor(mode, row = null) {
  editorMode.value = mode
  editorRecord.value = row
  editorVisible.value = true
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { number: '', materialParam: '', status: '', execStatus: '', isValid: '0', dateRange: [], remark: '' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const search = {
      number: filters.number || '',
      materialParam: filters.materialParam || '',
      status: filters.status || '',
      execStatus: filters.execStatus || '',
      isValid: filters.isValid,
      remark: filters.remark || '',
      dateField: 'createTime',
      beginTime: filters.dateRange?.[0] || '',
      endTime: filters.dateRange?.[1] || ''
    }
    const res = await apiHttp.get('/erp-v2/orders/purchase-apply/list', {
      params: { currentPage: pagination.page, pageSize: pagination.size, search: JSON.stringify(search) }
    })
    const data = res?.data || res || {}
    rows.value = data?.rows || []
    pagination.total = Number(data?.total || rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载请购单失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeRow.value = row
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/orders/purchase-apply/items', { params: { headerId: row.id, isReadOnly: '1' } })
    detailItems.value = (res?.data || res)?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

async function submitAudit({ status, auditRemark }) {
  if (!auditTarget.value) return
  auditSaving.value = true
  try {
    await apiHttp.post('/erp-v2/orders/purchase-apply/audit', {
      ids: String(auditTarget.value.id),
      status,
      auditRemark
    })
    ElMessage.success(status === '1' ? '请购单已审核通过并生成采购订单' : '请购单已驳回')
    auditVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '审核失败')
  } finally {
    auditSaving.value = false
  }
}

async function forceClose(row) {
  try {
    await apiHttp.post('/erp-v2/orders/purchase-apply/forceCloseBatch', { ids: String(row.id) })
    ElMessage.success('已强制结单')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '强制结单失败')
  }
}

async function invalidateRow(row) {
  try {
    await apiHttp.delete('/erp-v2/orders/purchase-apply/delete', { params: { id: row.id } })
    ElMessage.success('请购单已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(() => {
  if (route.query?.number) filters.number = String(route.query.number)
  loadList()
})
</script>
