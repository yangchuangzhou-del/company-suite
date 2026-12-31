<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ isBack ? '销售退货' : '销售出库' }}</h2>
        <p class="page-subtitle">
          {{ isBack ? '客户退回成品入库审核、货架上架与退款记录' : '销售发货出库、仓库跨仓拣货审核扣库存、实收尾款与退货流转' }}
        </p>
      </div>
      <div class="filter-right">
        <el-button @click="loadList">刷新</el-button>
        <el-button v-if="isBack" type="primary" @click="openEditor('add')">+ 新增销售退货</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.number" :placeholder="isBack ? '退货单号' : '出库单号'" clearable style="width: 150px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.linkNumber" :placeholder="isBack ? '关联出库单号' : '销售订单号'" clearable style="width: 150px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.materialParam" placeholder="商品信息" clearable style="width: 155px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.organId" placeholder="客户" filterable clearable style="width: 140px;" @change="onSearch">
          <el-option v-for="c in customerList" :key="c.id" :label="c.supplier" :value="String(c.id)" />
        </el-select>
        <el-select v-model="filters.depotId" placeholder="仓库" clearable style="width: 130px;" @change="onSearch">
          <el-option v-for="d in depotList" :key="d.id" :label="d.name" :value="String(d.id)" />
        </el-select>
        <el-select v-model="filters.status" placeholder="审核状态" clearable style="width: 120px;" @change="onSearch">
          <el-option label="全部状态" value="" />
          <el-option label="未审核" value="0" />
          <el-option label="审核中" value="9" />
          <el-option label="已审核" value="1" />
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
      <el-table :data="rows" v-loading="loading" empty-text="暂无单据">
        <el-table-column prop="number" :label="isBack ? '退货单号' : '出库单号'" width="165">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="organName" label="客户" width="120" show-overflow-tooltip />
        <el-table-column :label="isBack ? '退回仓库 / 货架' : '仓库 / 货架'" width="145" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="!isBack && String(row.status) === '0' && !row.depotName" class="mono-tag">待仓库指定</span>
            <div v-else>{{ row.depotName || '-' }}</div>
            <div v-if="row.shelfPositions" style="margin-top: 2px;">
              <span class="mono-tag">{{ row.shelfPositions }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="materialsList" label="商品信息" min-width="190" show-overflow-tooltip />
        <el-table-column label="数量" width="76" align="right">
          <template #default="{ row }"><span class="tabular-nums">{{ Math.round(Number(row.materialCount || 0)) }}</span></template>
        </el-table-column>
        <el-table-column label="金额合计" width="122" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(Math.abs(row.totalPrice || 0), 6) }}</span></template>
        </el-table-column>
        <el-table-column v-if="!isBack" label="收款状态 / 欠款" width="168" align="center">
          <template #default="{ row }">
            <template v-if="receiptMap[String(row.id)]">
              <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
                <span class="status-pill">
                  <span
                    class="status-dot"
                    :class="receiptMap[String(row.id)].payment_status === 'PAID' ? 'ok' : receiptMap[String(row.id)].payment_status === 'PARTIAL' ? 'warn' : 'danger'"
                  />
                  {{ payStatusLabel(receiptMap[String(row.id)].payment_status) }}
                </span>
                <span v-if="receiptMap[String(row.id)].remain_amount > 0" style="font-size: 11px; color: #71717a;">
                  待收 ¥{{ fmtMoney(receiptMap[String(row.id)].remain_amount, 6) }}
                </span>
                <span v-if="Number(receiptMap[String(row.id)].pending_audit_amount || 0) > 0" class="mono-tag">
                  待财务核账 ¥{{ fmtMoney(receiptMap[String(row.id)].pending_audit_amount, 6) }}
                </span>
              </div>
            </template>
            <span v-else style="color: #a1a1aa; font-size: 12px;">-</span>
          </template>
        </el-table-column>
        <el-table-column v-else label="本次退款" width="118" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(Math.abs(row.changeAmount || 0), 6) }}</span></template>
        </el-table-column>
        <el-table-column prop="linkNumber" :label="isBack ? '关联出库单' : '关联订单'" width="150">
          <template #default="{ row }"><span class="mono-code">{{ row.linkNumber || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="108" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <el-tooltip v-else-if="String(row.status) === '4' && row.auditRemark" :content="`驳回原因：${row.auditRemark}`" placement="top">
              <span class="status-pill"><span class="status-dot danger" />审核不通过</span>
            </el-tooltip>
            <span v-else class="status-pill">
              <span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />
              {{ statusLabel(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="accountName" :label="isBack ? '退款账户' : '结算账户'" width="98" show-overflow-tooltip />
        <el-table-column prop="userName" label="操作员" width="88" show-overflow-tooltip />
        <el-table-column prop="remark" label="备注" min-width="120" show-overflow-tooltip />
        <el-table-column prop="createTimeStr" label="创建时间" width="150" />
        <el-table-column label="操作" width="235" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openEditor('edit', row)">编辑</el-button>
              <el-button v-if="isBack" link @click="openEditor('copy', row)">复制</el-button>
              <el-button v-if="String(row.status) === '0' || String(row.status) === '4'" link @click="openAudit(row)">
                {{ isBack ? '审核入库' : '审核出库' }}
              </el-button>
              <el-button v-if="!isBack && String(row.status) === '1' && Number(receiptMap[String(row.id)]?.remain_amount || 0) > 0" link @click="openRegisterReceipt(row)">登记回款</el-button>
              <el-button v-if="!isBack && String(row.status) === '1'" link @click="openReturn(row)">退货</el-button>
              <el-popconfirm v-if="String(row.status) !== '1'" title="确认将该单据置为失效吗？" @confirm="invalidateRow(row)">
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

    <!-- 明细抽屉 -->
    <el-drawer v-model="detailVisible" :title="activeRow ? `${isBack ? '销售退货' : '销售出库'}明细 — ${activeRow.number}` : '单据明细'" size="72%">
      <el-descriptions v-if="activeRow" :column="3" border size="small" style="margin-bottom: 14px;">
        <el-descriptions-item :label="isBack ? '退货单号' : '出库单号'"><span class="mono-code">{{ activeRow.number }}</span></el-descriptions-item>
        <el-descriptions-item label="客户">{{ activeRow.organName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="审核状态">{{ statusLabel(activeRow.status) }}</el-descriptions-item>
        <el-descriptions-item :label="isBack ? '关联出库单' : '关联订单'"><span class="mono-code">{{ activeRow.linkNumber || '-' }}</span></el-descriptions-item>
        <el-descriptions-item :label="isBack ? '退回仓库 / 货架' : '仓库 / 货架'">{{ activeRow.depotName || '-' }}{{ activeRow.shelfPositions ? `（${activeRow.shelfPositions}）` : '' }}</el-descriptions-item>
        <el-descriptions-item :label="isBack ? '退款账户' : '结算账户'">{{ activeRow.accountName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="金额合计"><span class="mono-code">¥{{ fmtMoney(Math.abs(activeRow.totalPrice || 0), 6) }}</span></el-descriptions-item>
        <el-descriptions-item v-if="!isBack" label="收款状态 / 待收">
          <template v-if="receiptMap[String(activeRow.id)]">
            {{ payStatusLabel(receiptMap[String(activeRow.id)].payment_status) }}（待收 ¥{{ fmtMoney(receiptMap[String(activeRow.id)].remain_amount || 0, 6) }}）
          </template>
          <span v-else>-</span>
        </el-descriptions-item>
        <el-descriptions-item v-else label="本次退款"><span class="mono-code">¥{{ fmtMoney(Math.abs(activeRow.changeAmount || 0), 6) }}</span></el-descriptions-item>
        <el-descriptions-item label="数量合计">{{ Math.round(Number(activeRow.materialCount || 0)) }}</el-descriptions-item>
        <el-descriptions-item label="备注" :span="3">{{ activeRow.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
      <el-table :data="detailItems" v-loading="detailLoading" size="small" border>
        <el-table-column prop="depotName" label="仓库" width="110" />
        <el-table-column prop="barCode" label="条码" width="118" />
        <el-table-column prop="name" label="商品名称" min-width="140" />
        <el-table-column prop="standard" label="规格" min-width="140" show-overflow-tooltip />
        <el-table-column prop="unit" label="单位" width="64" align="center" />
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

    <!-- 销售出库专属：仓库审核出库（跨仓拣货 + 全仓实时库存矩阵 + 并发安全扣库） -->
    <el-dialog v-model="outAuditVisible" :title="`仓库审核出库 — ${outAuditRow?.number || ''}`" width="920px" append-to-body>
      <div v-loading="outAuditLoading">
        <el-form label-width="90px">
          <el-form-item label="审核结果">
            <el-radio-group v-model="outAuditForm.status">
              <el-radio-button value="1">审核通过并扣库存</el-radio-button>
              <el-radio-button value="4">审核不通过</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-table v-if="outAuditForm.status === '1'" :data="outAuditItems" size="small" border style="margin-bottom: 12px;">
            <el-table-column prop="name" label="商品名称" min-width="140" show-overflow-tooltip />
            <el-table-column prop="standard" label="规格" min-width="115" show-overflow-tooltip />
            <el-table-column label="出库仓库（含实时库存）" width="215">
              <template #default="{ row }">
                <el-select v-model="row.depotId" size="small" style="width: 100%;" @change="syncRowStock(row)">
                  <el-option
                    v-for="d in depotList"
                    :key="d.id"
                    :label="`${d.name} (库存: ${getRowDepotStock(row, d.id)})`"
                    :value="d.id"
                  />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column prop="position" label="货架位" width="110" show-overflow-tooltip>
              <template #default="{ row }"><span class="mono-code">{{ row.position || '-' }}</span></template>
            </el-table-column>
            <el-table-column label="全厂可用" width="85" align="right">
              <template #default="{ row }">
                <el-tooltip v-if="row.stockDistText" :content="row.stockDistText" placement="top">
                  <span class="mono-code" style="text-decoration: underline dotted; cursor: help;">{{ row.totalStock }}</span>
                </el-tooltip>
                <span v-else class="mono-code">{{ row.totalStock }}</span>
              </template>
            </el-table-column>
            <el-table-column label="本仓可用" width="85" align="right">
              <template #default="{ row }">
                <span class="mono-code" :style="{ fontWeight: 600, color: Number(row.depotStock || 0) < Number(row.actualQty || 0) ? '#be123c' : '#18181b' }">
                  {{ row.depotStock }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="本次出库" width="105">
              <template #default="{ row }">
                <el-input-number v-model="row.actualQty" :min="0" :precision="0" :controls="false" size="small" style="width: 100%;" />
              </template>
            </el-table-column>
          </el-table>
          <el-form-item :label="outAuditForm.status === '4' ? '驳回原因 *' : '审核备注'">
            <el-input v-model="outAuditForm.auditRemark" type="textarea" :rows="2" placeholder="选填（驳回时必填）" />
          </el-form-item>
        </el-form>
      </div>
      <template #footer>
        <el-button @click="outAuditVisible = false">取消</el-button>
        <el-button type="primary" :loading="auditSaving" @click="submitOutAudit">确认提交</el-button>
      </template>
    </el-dialog>

    <AuditDecisionDialog
      v-model="backAuditVisible"
      title="审核销售退货单"
      :subtitle="backAuditTarget?.number || ''"
      :loading="auditSaving"
      @confirm="submitBackAudit"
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
      :bill-id="receiptTarget?.id"
      :sale-order-no="receiptTarget?.linkNumber || ''"
      :target-no="receiptTarget?.number || ''"
      :customer-id="receiptTarget?.organId"
      :customer-name="receiptTarget?.organName || ''"
      :remain-amount="Number(receiptMap[String(receiptTarget?.id)]?.remain_amount || 0)"
      @saved="loadList"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { erpHttp, apiHttp, fmtMoney } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditDecisionDialog from '@/components/AuditDecisionDialog.vue'
import BillEditorDrawer from '@/components/BillEditorDrawer.vue'
import RegisterReceiptDialog from '@/components/RegisterReceiptDialog.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const props = defineProps({ mode: { type: String, default: '' } })
const route = useRoute()
const isBack = computed(() => (props.mode || route.meta?.mode) === 'SALE_BACK')

const loading = ref(false)
const rows = ref([])
const customerList = ref([])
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

const outAuditVisible = ref(false)
const outAuditLoading = ref(false)
const outAuditRow = ref(null)
const outAuditItems = ref([])
const stockMatrix = ref({})
const receiptMap = ref({})
const outAuditForm = reactive({ status: '1', auditRemark: '' })

function payStatusLabel(s) {
  return { PAID: '已结清', PARTIAL: '部分收款', UNPAID: '未收款' }[s] || '未收款'
}

const backAuditVisible = ref(false)
const backAuditTarget = ref(null)
const auditSaving = ref(false)

const editorVisible = ref(false)
const editorBillKind = ref('SALE_OUT')
const editorMode = ref('add')
const editorRecord = ref(null)
const receiptVisible = ref(false)
const receiptTarget = ref(null)

function openRegisterReceipt(row) {
  receiptTarget.value = row
  receiptVisible.value = true
}

function statusLabel(st) {
  return { '0': '未审核', '9': '审核中', '1': '已审核', '2': '已完成', '3': '部分完成', '4': '审核不通过' }[String(st)] || String(st)
}

function openEditor(mode, row = null) {
  editorBillKind.value = isBack.value ? 'SALE_BACK' : 'SALE_OUT'
  editorMode.value = mode
  editorRecord.value = row
  editorVisible.value = true
}

function openReturn(row) {
  editorBillKind.value = 'SALE_BACK'
  editorMode.value = 'add'
  editorRecord.value = { ...row, linkNumber: row.number }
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
      type: isBack.value ? '入库' : '出库',
      subType: isBack.value ? '销售退货' : '销售',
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
    if (!isBack.value && rows.value.length) {
      const ids = rows.value.map((r) => r.id).filter(Boolean)
      apiHttp.post('/erp-v2/finance/sale-out-receipt-summary', { ids }).then((r) => {
        receiptMap.value = r?.summary || {}
      }).catch(() => { receiptMap.value = {} })
    } else {
      receiptMap.value = {}
    }
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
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

function getRowDepotStock(row, depotId) {
  const m = stockMatrix.value[String(row.materialId)] || {}
  if (Array.isArray(m.depots)) {
    const depInfo = m.depots.find((d) => Number(d.depot_id) === Number(depotId))
    return depInfo ? Math.round(Number(depInfo.stock || 0)) : 0
  }
  if (m.depots && typeof m.depots === 'object') {
    const depInfo = m.depots[String(depotId)]
    return depInfo ? Math.round(Number(depInfo.stock ?? depInfo ?? 0)) : 0
  }
  return 0
}

function syncRowStock(row) {
  row.depotStock = getRowDepotStock(row, row.depotId)
}

async function openAudit(row) {
  if (isBack.value) {
    backAuditTarget.value = row
    backAuditVisible.value = true
    return
  }
  outAuditRow.value = row
  outAuditVisible.value = true
  outAuditLoading.value = true
  outAuditForm.status = '1'
  outAuditForm.auditRemark = ''
  try {
    const res = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: row.id, mpList: '制造商,自定义1,自定义2' } })
    const items = (res?.data || res)?.rows || []
    const matIds = [...new Set(items.map((x) => x.materialId).filter(Boolean))].join(',')
    const matRes = matIds ? await apiHttp.get('/erp-v2/warehouse/stock-matrix', { params: { material_ids: matIds } }).catch(() => ({})) : {}
    stockMatrix.value = matRes?.by_material || matRes?.materials || matRes?.matrix || {}
    outAuditItems.value = items.map((it) => {
      const m = stockMatrix.value[String(it.materialId)] || {}
      const depList = Array.isArray(m.depots)
        ? m.depots
        : Object.entries(m.depots || {}).map(([did, info]) => ({
            depot_id: Number(did),
            depot_name: info?.depot_name || depotList.value.find((d) => Number(d.id) === Number(did))?.name || `仓#${did}`,
            stock: Number(info?.stock ?? info ?? 0)
          }))
      const computedTotal = Math.round(depList.reduce((s, d) => s + Math.max(0, Number(d.stock || 0)), 0))
      const totalStock = Math.round(Number(m.total_stock || 0)) || computedTotal
      const nonZeroDist = depList.filter((d) => Number(d.stock || 0) > 0)
      const stockDistText = nonZeroDist.length
        ? nonZeroDist.map((d) => `${d.depot_name}: ${Math.round(Number(d.stock))}`).join(' / ')
        : '全厂暂无库存'
      // 若原单据指定仓库可用库存为 0，且其他仓库有库存，自动切换至库存最充裕的仓库
      let chosenDepot = it.depotId ? Number(it.depotId) : undefined
      const origStock = chosenDepot ? getRowDepotStock({ materialId: it.materialId }, chosenDepot) : 0
      if ((!chosenDepot || origStock <= 0) && m.best_depot_id) {
        chosenDepot = Number(m.best_depot_id)
      }
      if (!chosenDepot) chosenDepot = depotList.value[0]?.id
      const r = {
        ...it,
        depotId: chosenDepot,
        position: m.position || '',
        totalStock,
        stockDistText,
        depotStock: 0,
        actualQty: Math.round(Number(it.operNumber || 0))
      }
      syncRowStock(r)
      return r
    })
  } catch (e) {
    ElMessage.error(e.message || '加载出库明细失败')
  } finally {
    outAuditLoading.value = false
  }
}

async function submitOutAudit() {
  if (outAuditForm.status === '4' && !outAuditForm.auditRemark.trim()) {
    return ElMessage.warning('审核不通过时请填写驳回原因')
  }
  if (outAuditForm.status === '1') {
    for (const it of outAuditItems.value) {
      if (!it.depotId) return ElMessage.warning(`请为「${it.name}」指定出库仓库`)
      if (Number(it.actualQty || 0) > Number(it.depotStock || 0)) {
        return ElMessage.warning(`「${it.name}」所选仓库实时库存不足（本仓可用 ${it.depotStock}，全厂可用 ${it.totalStock}）`)
      }
    }
  }
  auditSaving.value = true
  try {
    await apiHttp.post(`/erp-v2/warehouse/sale-out/${outAuditRow.value.id}/audit`, {
      status: outAuditForm.status,
      auditRemark: outAuditForm.auditRemark.trim(),
      itemQuantities: outAuditItems.value.map((it) => ({
        id: it.id,
        operNumber: Number(it.actualQty || 0),
        depotId: it.depotId
      }))
    })
    ElMessage.success(outAuditForm.status === '1' ? '审核出库成功（已实时锁库扣减）' : '已标记审核不通过')
    outAuditVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '审核失败')
  } finally {
    auditSaving.value = false
  }
}

async function submitBackAudit({ status, auditRemark }) {
  auditSaving.value = true
  try {
    await erpHttp.post('/depotHead/batchSetStatus', {
      ids: String(backAuditTarget.value.id),
      status,
      auditRemark
    })
    ElMessage.success(status === '1' ? '销售退货已审核入库' : '销售退货已驳回')
    backAuditVisible.value = false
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
    ElMessage.success('单据已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

watch(() => route.fullPath, () => {
  if (route.query?.linkNumber) filters.linkNumber = String(route.query.linkNumber)
  onSearch()
})

onMounted(() => {
  if (route.query?.linkNumber) filters.linkNumber = String(route.query.linkNumber)
  erpHttp.post('/supplier/findBySelect_cus', {}).then((r) => {
    customerList.value = Array.isArray(r) ? r : (r?.rows || [])
  }).catch(() => {})
  apiHttp.get('/erp-bom/depots').then((r) => {
    depotList.value = r?.items || []
  }).catch(() => {})
  loadList()
})
</script>
