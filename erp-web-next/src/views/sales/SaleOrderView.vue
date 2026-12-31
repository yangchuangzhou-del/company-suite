<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">销售订单</h2>
        <p class="page-subtitle">客户下单、预收订金跟踪、审核并转销售出库与强制结单</p>
      </div>
      <div class="filter-right">
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openEditor('add')">+ 新增销售订单</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.number" placeholder="销售单号" clearable style="width: 150px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.materialParam" placeholder="商品信息" clearable style="width: 155px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.organId" placeholder="客户" filterable clearable style="width: 145px;" @change="onSearch">
          <el-option v-for="c in customerList" :key="c.id" :label="c.supplier" :value="String(c.id)" />
        </el-select>
        <el-select v-model="filters.status" placeholder="审核状态" clearable style="width: 120px;" @change="onSearch">
          <el-option label="全部审核状态" value="" />
          <el-option label="未审核" value="0" />
          <el-option label="审核中" value="9" />
          <el-option label="已审核" value="1" />
          <el-option label="审核不通过" value="4" />
        </el-select>
        <el-select v-model="filters.execStatus" placeholder="执行状态" clearable style="width: 120px;" @change="onSearch">
          <el-option label="全部执行状态" value="" />
          <el-option label="未出库" value="0" />
          <el-option label="部分出库" value="1" />
          <el-option label="已出库" value="2" />
        </el-select>
        <el-select v-model="filters.paymentStatus" placeholder="收款状态" clearable style="width: 122px;" @change="onSearch">
          <el-option label="全部收款状态" value="" />
          <el-option label="未收款" value="UNPAID" />
          <el-option label="部分收款" value="PARTIAL" />
          <el-option label="已结清" value="PAID" />
        </el-select>
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-date-picker
          v-model="filters.dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="~"
          start-placeholder="创建开始"
          end-placeholder="创建结束"
          style="width: 225px;"
          @change="onSearch"
        />
        <el-input v-model="filters.remark" placeholder="备注" clearable style="width: 120px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无销售订单">
        <el-table-column prop="number" label="销售单号" width="165">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="organName" label="客户" width="125" show-overflow-tooltip />
        <el-table-column prop="materialsList" label="商品信息" min-width="195" show-overflow-tooltip />
        <el-table-column label="数量" width="78" align="right">
          <template #default="{ row }"><span class="tabular-nums">{{ Math.round(Number(row.materialCount || 0)) }}</span></template>
        </el-table-column>
        <el-table-column label="订单金额" width="122" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.totalPrice, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="预收订金" width="118" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.changeAmount || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="收款状态 / 欠款" width="175" align="center">
          <template #default="{ row }">
            <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
              <span class="status-pill">
                <span
                  class="status-dot"
                  :class="row.paymentStatus === 'PAID' ? 'ok' : row.paymentStatus === 'PARTIAL' ? 'warn' : 'danger'"
                />
                {{ payStatusLabel(row.paymentStatus) }}
              </span>
              <span style="font-size: 11px; color: #71717a;">
                已收 ¥{{ fmtMoney(row.receivedAmount || 0, 6) }}
                <template v-if="Number(row.remainReceivable || 0) > 0">
                  · 待收 ¥{{ fmtMoney(row.remainReceivable || 0, 6) }}
                </template>
              </span>
              <span v-if="Number(row.pendingAuditReceipt || 0) > 0" class="mono-tag">
                待财务核账 ¥{{ fmtMoney(row.pendingAuditReceipt, 6) }}
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="审核 / 执行状态" width="142" align="center">
          <template #default="{ row }">
            <div style="display: flex; flex-direction: column; align-items: center; gap: 4px;">
              <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
              <el-tooltip v-else-if="String(row.status) === '4' && row.auditRemark" :content="`驳回原因：${row.auditRemark}`" placement="top">
                <span class="status-pill"><span class="status-dot danger" />审核不通过</span>
              </el-tooltip>
              <span v-else class="status-pill">
                <span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />
                {{ auditStatusLabel(row.status) }}
              </span>
              <span v-if="Number(row.pendingOutCount || 0) > 0" class="mono-tag">待仓库出库</span>
              <span v-else class="mono-tag">{{ execStatusLabel(row.execStatus) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="accountName" label="结算账户" width="100" show-overflow-tooltip />
        <el-table-column prop="userName" label="操作员" width="90" show-overflow-tooltip />
        <el-table-column prop="remark" label="备注" min-width="125" show-overflow-tooltip />
        <el-table-column prop="createTimeStr" label="创建时间" width="150" />
        <el-table-column label="操作" width="265" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openEditor('edit', row)">编辑</el-button>
              <el-button link @click="openEditor('copy', row)">复制</el-button>
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openAudit(row)">审核</el-button>
              <el-button v-if="String(row.status) === '1' && Number(row.execStatus) !== 2" link @click="transferToOut(row)">转销售出库</el-button>
              <el-button v-if="Number(row.pendingOutCount || 0) > 0 || Number(row.allocatedOutQty || 0) > 0" link @click="$router.push({ path: '/sales/out', query: { linkNumber: row.number } })">查看出库单</el-button>
              <el-button v-if="String(row.status) === '1' && Number(row.remainReceivable || 0) > 0" link @click="openRegisterReceipt(row)">登记回款</el-button>
              <el-popconfirm v-if="Number(row.execStatus) === 1" title="确认强制结单？" @confirm="forceClose(row)">
                <template #reference><el-button link>强制结单</el-button></template>
              </el-popconfirm>
              <el-popconfirm v-if="String(row.status) !== '1'" title="确认将该销售订单置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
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

    <el-drawer v-model="detailVisible" :title="activeRow ? `销售订单明细 — ${activeRow.number}` : '销售订单明细'" size="72%">
      <el-descriptions v-if="activeRow" :column="3" border size="small" style="margin-bottom: 14px;">
        <el-descriptions-item label="销售单号"><span class="mono-code">{{ activeRow.number }}</span></el-descriptions-item>
        <el-descriptions-item label="客户">{{ activeRow.organName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="审核 / 执行状态">{{ auditStatusLabel(activeRow.status) }} / {{ execStatusLabel(activeRow.execStatus) }}</el-descriptions-item>
        <el-descriptions-item label="订单金额"><span class="mono-code">¥{{ fmtMoney(activeRow.totalPrice, 6) }}</span></el-descriptions-item>
        <el-descriptions-item label="预收订金"><span class="mono-code">¥{{ fmtMoney(activeRow.changeAmount || 0, 6) }}</span></el-descriptions-item>
        <el-descriptions-item label="收款状态 / 待收">
          {{ payStatusLabel(activeRow.paymentStatus) }}（已收 ¥{{ fmtMoney(activeRow.receivedAmount || 0, 6) }} / 待收 ¥{{ fmtMoney(activeRow.remainReceivable || 0, 6) }}）
        </el-descriptions-item>
        <el-descriptions-item label="结算账户">{{ activeRow.accountName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="备注" :span="2">{{ activeRow.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
      <el-table :data="detailItems" v-loading="detailLoading" size="small" border>
        <el-table-column prop="barCode" label="条码" width="120" />
        <el-table-column prop="name" label="商品名称" min-width="140" />
        <el-table-column prop="standard" label="规格" min-width="140" show-overflow-tooltip />
        <el-table-column prop="unit" label="单位" width="70" align="center" />
        <el-table-column prop="operNumber" label="数量" width="85" align="right" />
        <el-table-column label="销售价" width="118" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.unitPrice || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="金额" width="122" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.allPrice || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="110" show-overflow-tooltip />
      </el-table>
      <AuditMetaBar :record="activeRow" />
    </el-drawer>

    <AuditDecisionDialog
      v-model="auditVisible"
      title="审核销售订单"
      :subtitle="auditTarget?.number || ''"
      :loading="auditSaving"
      @confirm="submitAudit"
    />

    <BillEditorDrawer
      v-model="editorVisible"
      :bill-kind="editorBillKind"
      :mode="editorMode"
      :record="editorRecord"
      @saved="loadList"
    />

    <RegisterReceiptDialog
      v-model="receiptVisible"
      :sale-order-no="receiptTarget?.number || ''"
      :target-no="receiptTarget?.number || ''"
      :customer-id="receiptTarget?.organId"
      :customer-name="receiptTarget?.organName || ''"
      :remain-amount="Number(receiptTarget?.remainReceivable || 0)"
      @saved="loadList"
    />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, erpHttp, fmtMoney } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditDecisionDialog from '@/components/AuditDecisionDialog.vue'
import BillEditorDrawer from '@/components/BillEditorDrawer.vue'
import RegisterReceiptDialog from '@/components/RegisterReceiptDialog.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const loading = ref(false)
const rows = ref([])
const customerList = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })

const filters = reactive({
  number: '',
  materialParam: '',
  organId: '',
  status: '',
  execStatus: '',
  paymentStatus: '',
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
const editorBillKind = ref('SALE_ORDER')
const editorMode = ref('add')
const editorRecord = ref(null)
const receiptVisible = ref(false)
const receiptTarget = ref(null)

function openRegisterReceipt(row) {
  receiptTarget.value = row
  receiptVisible.value = true
}

function auditStatusLabel(st) {
  return { '0': '未审核', '9': '审核中', '1': '已审核', '4': '审核不通过' }[String(st)] || String(st)
}

function execStatusLabel(ex) {
  return { 0: '未出库', 1: '部分出库', 2: '已出库' }[Number(ex || 0)] || '未出库'
}

function payStatusLabel(ps) {
  return { PAID: '已结清', PARTIAL: '部分收款', UNPAID: '未收款' }[ps] || '未收款'
}

function openEditor(mode, row = null) {
  editorBillKind.value = 'SALE_ORDER'
  editorMode.value = mode
  editorRecord.value = row
  editorVisible.value = true
}

function transferToOut(row) {
  editorBillKind.value = 'SALE_OUT'
  editorMode.value = 'add'
  editorRecord.value = { ...row, linkNumber: row.number, _sourceV2Items: '/erp-v2/orders/sale-order/items' }
  editorVisible.value = true
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { number: '', materialParam: '', organId: '', status: '', execStatus: '', paymentStatus: '', isValid: '0', dateRange: [], remark: '' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const search = {
      number: filters.number || '',
      materialParam: filters.materialParam || '',
      organId: filters.organId || '',
      status: filters.status || '',
      execStatus: filters.execStatus || '',
      paymentStatus: filters.paymentStatus || '',
      isValid: filters.isValid,
      remark: filters.remark || '',
      dateField: 'createTime',
      beginTime: filters.dateRange?.[0] || '',
      endTime: filters.dateRange?.[1] || ''
    }
    const res = await apiHttp.get('/erp-v2/orders/sale-order/list', {
      params: { currentPage: pagination.page, pageSize: pagination.size, search: JSON.stringify(search) }
    })
    const data = res?.data || res || {}
    rows.value = data?.rows || []
    pagination.total = Number(data?.total || rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载销售订单失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeRow.value = row
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/orders/sale-order/items', { params: { headerId: row.id, isReadOnly: '1' } })
    detailItems.value = (res?.data || res)?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

function openAudit(row) {
  auditTarget.value = row
  auditVisible.value = true
}

async function submitAudit({ status, auditRemark }) {
  auditSaving.value = true
  try {
    await apiHttp.post('/erp-v2/orders/sale-order/audit', {
      ids: String(auditTarget.value.id),
      status,
      auditRemark
    })
    ElMessage.success(status === '1' ? '销售订单已审核通过' : '销售订单已驳回')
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
    await apiHttp.post('/erp-v2/orders/sale-order/forceCloseBatch', { ids: String(row.id) })
    ElMessage.success('已强制结单')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '强制结单失败')
  }
}

async function invalidateRow(row) {
  try {
    await apiHttp.delete('/erp-v2/orders/sale-order/delete', { params: { id: row.id } })
    ElMessage.success('销售订单已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(() => {
  erpHttp.post('/supplier/findBySelect_cus', {}).then((r) => {
    customerList.value = Array.isArray(r) ? r : (r?.rows || [])
  }).catch(() => {})
  loadList()
})
</script>
