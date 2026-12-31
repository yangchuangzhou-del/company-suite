<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">采购退货</h2>
        <p class="page-subtitle">不良来料退回供应商、退货出库审核与退款核算记录</p>
      </div>
      <div class="filter-right">
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openEditor('add')">+ 新增采购退货</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.number" placeholder="退货单号" clearable style="width: 150px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.linkNumber" placeholder="关联入库单号" clearable style="width: 150px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.materialParam" placeholder="采购商品" clearable style="width: 155px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.organId" placeholder="供应商" filterable clearable style="width: 140px;" @change="onSearch">
          <el-option v-for="s in supplierList" :key="s.id" :label="s.supplier" :value="String(s.id)" />
        </el-select>
        <el-select v-model="filters.depotId" placeholder="仓库" clearable style="width: 130px;" @change="onSearch">
          <el-option v-for="d in depotList" :key="d.id" :label="d.name" :value="String(d.id)" />
        </el-select>
        <el-select v-model="filters.status" placeholder="审核状态" clearable style="width: 120px;" @change="onSearch">
          <el-option label="全部状态" value="" />
          <el-option label="未审核" value="0" />
          <el-option label="审核中" value="9" />
          <el-option label="已审核" value="1" />
          <el-option label="完成出库" value="2" />
          <el-option label="部分出库" value="3" />
          <el-option label="审核不通过" value="4" />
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
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无采购退货单">
        <el-table-column label="退货单号" width="175">
          <template #default="{ row }">
            <span class="mono-code">{{ row.number }}</span>
            <span v-if="row.linkNumber" class="mono-tag" style="margin-left: 4px;">转</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="112" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <el-tooltip v-else-if="String(row.status) === '4' && row.auditRemark" :content="`驳回原因：${row.auditRemark}`" placement="top">
              <span class="status-pill"><span class="status-dot danger" />审核不通过</span>
            </el-tooltip>
            <span v-else class="status-pill">
              <span class="status-dot" :class="['1', '2'].includes(String(row.status)) ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />
              {{ statusLabel(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="organName" label="供应商" width="125" show-overflow-tooltip />
        <el-table-column prop="depotName" label="仓库" width="110" show-overflow-tooltip />
        <el-table-column prop="materialsList" label="退货商品" min-width="190" show-overflow-tooltip />
        <el-table-column label="数量" width="80" align="right">
          <template #default="{ row }"><span class="tabular-nums">{{ Math.round(Number(row.materialCount || 0)) }}</span></template>
        </el-table-column>
        <el-table-column label="退货金额" width="102" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(Math.abs(row.totalPrice || 0), 2) }}</span></template>
        </el-table-column>
        <el-table-column label="待退金额" width="102" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney((Number(row.discountLastMoney || 0) + Number(row.otherMoney || 0)), 2) }}</span></template>
        </el-table-column>
        <el-table-column label="本次退款" width="102" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(Math.abs(row.changeAmount || 0), 2) }}</span></template>
        </el-table-column>
        <el-table-column prop="linkNumber" label="关联入库单" width="150">
          <template #default="{ row }"><span class="mono-code">{{ row.linkNumber || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="userName" label="操作员" width="90" show-overflow-tooltip />
        <el-table-column prop="remark" label="备注" min-width="120" show-overflow-tooltip />
        <el-table-column prop="createTimeStr" label="创建时间" width="150" />
        <el-table-column label="操作" width="215" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openEditor('edit', row)">编辑</el-button>
              <el-button link @click="openEditor('copy', row)">复制</el-button>
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openAudit(row)">审核出库</el-button>
              <el-popconfirm v-if="String(row.status) !== '1'" title="确认将该采购退货单置为失效吗？" @confirm="invalidateRow(row)">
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
          :page-sizes="[10, 20, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadList"
          @size-change="onSearch"
        />
      </div>
    </div>

    <el-drawer v-model="detailVisible" :title="activeRow ? `采购退货单明细 — ${activeRow.number}` : '退货明细'" size="72%">
      <el-descriptions v-if="activeRow" :column="3" border size="small" style="margin-bottom: 14px;">
        <el-descriptions-item label="退货单号"><span class="mono-code">{{ activeRow.number }}</span></el-descriptions-item>
        <el-descriptions-item label="供应商">{{ activeRow.organName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="审核状态">{{ statusLabel(activeRow.status) }}</el-descriptions-item>
        <el-descriptions-item label="关联入库单"><span class="mono-code">{{ activeRow.linkNumber || '-' }}</span></el-descriptions-item>
        <el-descriptions-item label="退货仓库">{{ activeRow.depotName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="退款账户">{{ activeRow.accountName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="退货总额"><span class="mono-code">¥{{ fmtMoney(Math.abs(activeRow.totalPrice || 0), 6) }}</span></el-descriptions-item>
        <el-descriptions-item label="本次退款"><span class="mono-code">¥{{ fmtMoney(Math.abs(activeRow.changeAmount || 0), 6) }}</span></el-descriptions-item>
        <el-descriptions-item label="退货总数">{{ Math.round(Number(activeRow.materialCount || 0)) }}</el-descriptions-item>
        <el-descriptions-item label="单据备注" :span="3">{{ activeRow.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
      <el-table :data="detailItems" v-loading="detailLoading" size="small" border>
        <el-table-column prop="depotName" label="仓库" width="110" />
        <el-table-column prop="barCode" label="条码" width="118" />
        <el-table-column prop="name" label="物料名称" min-width="140" />
        <el-table-column prop="standard" label="规格" min-width="140" show-overflow-tooltip />
        <el-table-column prop="unit" label="单位" width="64" align="center" />
        <el-table-column prop="operNumber" label="退货数量" width="90" align="right" />
        <el-table-column label="单价" width="118" align="right">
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
      title="审核采购退货单"
      :subtitle="auditTarget?.number || ''"
      :loading="auditSaving"
      @confirm="submitAudit"
    />

    <BillEditorDrawer
      v-model="editorVisible"
      bill-kind="PURCHASE_BACK"
      :mode="editorMode"
      :record="editorRecord"
      @saved="loadList"
    />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, apiHttp, fmtMoney } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditDecisionDialog from '@/components/AuditDecisionDialog.vue'
import BillEditorDrawer from '@/components/BillEditorDrawer.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const loading = ref(false)
const rows = ref([])
const supplierList = ref([])
const depotList = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })

const filters = reactive({
  number: '',
  linkNumber: '',
  materialParam: '',
  organId: '',
  depotId: '',
  status: '',
  isValid: '0',
  dateRange: []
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

function statusLabel(st) {
  return { '0': '未审核', '9': '审核中', '1': '已审核', '2': '完成出库', '3': '部分出库', '4': '审核不通过' }[String(st)] || String(st)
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
  Object.assign(filters, { number: '', linkNumber: '', materialParam: '', organId: '', depotId: '', status: '', isValid: '0', dateRange: [] })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const search = {
      type: '出库',
      subType: '采购退货',
      number: filters.number || '',
      linkNumber: filters.linkNumber || '',
      materialParam: filters.materialParam || '',
      organId: filters.organId || '',
      depotId: filters.depotId || '',
      status: filters.status || '',
      dateField: 'createTime',
      beginTime: filters.dateRange?.[0] || '',
      endTime: filters.dateRange?.[1] || ''
    }
    const res = await fetchLegacyList('depotHead', {
      currentPage: pagination.page,
      pageSize: pagination.size,
      search: JSON.stringify(search)
    }, filters.isValid)
    rows.value = res?.rows || []
    pagination.total = Number(res?.total || rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载采购退货失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeRow.value = row
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: row.id, mpList: '制造商,自定义1,自定义2' } })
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
    await erpHttp.post('/depotHead/batchSetStatus', {
      ids: String(auditTarget.value.id),
      status,
      auditRemark
    })
    ElMessage.success(status === '1' ? '退货单已审核出库' : '退货单已驳回')
    auditVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '审核失败')
  } finally {
    auditSaving.value = false
  }
}

async function invalidateRow(row) {
  try {
    await erpHttp.delete('/depotHead/delete', { params: { id: row.id } })
    ElMessage.success('采购退货单已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(() => {
  apiHttp.get('/erp-bom/suppliers').then((r) => { supplierList.value = r?.items || [] }).catch(() => {})
  apiHttp.get('/erp-bom/depots').then((r) => {
    depotList.value = (r?.items || []).filter((d) => d.depot_type !== 'PLATFORM')
  }).catch(() => {})
  loadList()
})
</script>
