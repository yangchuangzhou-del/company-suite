<template>
  <el-drawer
    :model-value="isOpen"
    :title="drawerTitle"
    size="78%"
    destroy-on-close
    @close="closeDrawer"
  >
    <div v-loading="loading">
      <div class="bill-head-grid">
        <div v-if="needOrgan" class="field" :style="cfg.organType === '供应商' ? 'grid-column: span 2;' : ''">
          <label>{{ cfg.organType === '供应商' ? '合作伙伴' : organLabel }} *</label>
          <PartnerSelect
            v-if="cfg.organType === '供应商'"
            v-model="form.organId"
            placeholder="先选类型或直接搜索合作伙伴"
            @change="onOrganChange"
          />
          <el-select v-else v-model="form.organId" filterable placeholder="请选择" style="width: 100%;" @change="onOrganChange">
            <el-option v-for="o in organList" :key="o.id" :label="o.supplier" :value="o.id" />
          </el-select>
        </div>

        <div v-if="needDepot" class="field">
          <label>{{ isAllocation ? '调出仓库 *' : '仓库 *' }}</label>
          <el-select v-model="form.depotId" filterable placeholder="请选择仓库" style="width: 100%;">
            <el-option v-for="d in depotList" :key="d.id" :label="d.depotName || d.name" :value="d.id" />
          </el-select>
        </div>

        <div v-if="isAllocation" class="field">
          <label>调入仓库 *</label>
          <el-select v-model="form.anotherDepotId" filterable placeholder="请选择调入仓库" style="width: 100%;">
            <el-option v-for="d in depotList" :key="d.id" :label="d.depotName || d.name" :value="d.id" />
          </el-select>
        </div>

        <div v-if="needAccount" class="field">
          <label>结算账户 *</label>
          <el-select v-model="form.accountId" filterable clearable placeholder="请选择结算账户" style="width: 100%;">
            <el-option v-for="a in accountList" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
        </div>

        <div v-if="effectiveKind === 'PURCHASE_ORDER' || effectiveKind === 'PURCHASE_APPLY'" class="field">
          <label>结算方式 *</label>
          <el-radio-group v-model="form.settlementType" size="small" style="margin-top: 2px;">
            <el-radio-button value="PREPAY">先款后货</el-radio-button>
            <el-radio-button value="CREDIT">货到/月结</el-radio-button>
          </el-radio-group>
        </div>

        <div v-if="effectiveKind === 'SALE_ORDER' || effectiveKind === 'SALE_OUT'" class="field">
          <label>{{ effectiveKind === 'SALE_OUT' ? '扣除订单订金 (¥)' : '预收定金 (¥)' }}</label>
          <el-input-number v-model="form.deposit" :min="0" :precision="6" :controls="false" style="width: 100%;" />
        </div>

        <div class="field" style="grid-column: span 2;">
          <label>单据备注</label>
          <el-input v-model="form.remark" placeholder="选填业务说明" />
        </div>
      </div>

      <div style="display: flex; align-items: center; justify-content: space-between; margin: 14px 0 8px; gap: 10px; flex-wrap: wrap;">
        <div style="display: flex; align-items: center; gap: 10px;">
          <span style="font-weight: 600; color: #18181b;">商品 / 物料明细</span>
          <span v-if="isSupplierScoped && selectedOrganName" style="font-size: 12px; color: #71717a;">
            仅展示「{{ selectedOrganName }}」关联报价物料
          </span>
        </div>
        <div style="display: flex; gap: 8px; align-items: center;">
          <el-button @click="openMaterialPicker">+ 选择商品 / SKU</el-button>
        </div>
      </div>

      <el-table :data="form.rows" size="small" max-height="380" empty-text="请点击上方「选择商品 / SKU」添加明细">
        <el-table-column type="index" label="#" width="44" align="center" />
        <el-table-column prop="barCode" label="条码" width="130">
          <template #default="{ row }"><span class="mono-code">{{ row.barCode || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="名称" min-width="155" show-overflow-tooltip>
          <template #default="{ row }">
            <span>{{ row.name }}</span>
            <span v-if="row.sku" class="mono-tag" style="margin-left: 6px;">{{ row.sku }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="standard" label="规格" min-width="120" show-overflow-tooltip />
        <el-table-column v-if="effectiveKind === 'PURCHASE_APPLY'" label="供应商（物料中心）" width="195">
          <template #default="{ row }">
            <el-select
              v-model="row.supplierId"
              filterable
              clearable
              size="small"
              :placeholder="rowSupplierOptions(row).length ? '选择物料中心供应商' : '物料中心未维护供应商'"
              no-data-text="该物料未在物料中心维护供应商报价"
              style="width: 100%;"
              @change="(sid) => onRowSupplierChange(row, sid)"
            >
              <el-option
                v-for="s in rowSupplierOptions(row)"
                :key="s.supplierId"
                :label="s.supplierName"
                :value="s.supplierId"
              >
                <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; width: 100%;">
                  <span>{{ s.supplierName }}</span>
                  <span style="font-size: 11px; color: #71717a;">
                    <span v-if="s.isPreferred" style="color: #18181b; font-weight: 600; margin-right: 4px;">首选</span>
                    <span v-if="s.unitPrice > 0">¥{{ fmtMoney(s.unitPrice) }}</span>
                  </span>
                </div>
              </el-option>
            </el-select>
          </template>
        </el-table-column>
        <el-table-column prop="unit" label="单位" width="60" align="center" />
        <el-table-column label="数量 *" width="100">
          <template #default="{ row }">
            <el-input-number v-model="row.operNumber" :min="1" :precision="0" :controls="false" size="small" style="width: 100%;" @change="recalcRow(row)" @input="(v) => { row.operNumber = Number(v || 0); recalcRow(row) }" />
          </template>
        </el-table-column>
        <el-table-column v-if="!isWarehouseOnlyKind" :label="unitPriceLabel" width="132">
          <template #default="{ row }">
            <el-input-number v-model="row.unitPrice" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" @change="recalcRow(row)" @input="(v) => { row.unitPrice = Number(v || 0); recalcRow(row) }" />
          </template>
        </el-table-column>
        <el-table-column v-if="!isWarehouseOnlyKind" label="金额小计 (¥)" width="130">
          <template #default="{ row }">
            <el-input-number v-model="row.allPrice" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" @change="onAmountChange(row)" />
          </template>
        </el-table-column>
        <el-table-column label="备注" min-width="110">
          <template #default="{ row }"><el-input v-model="row.remark" size="small" placeholder="选填" /></template>
        </el-table-column>
        <el-table-column label="操作" width="58" align="center">
          <template #default="{ $index }">
            <el-button link type="danger" size="small" @click="form.rows.splice($index, 1)">删</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="bill-footer">
        <div style="font-size: 13px; color: #52525b;">
          <template v-if="isWarehouseOnlyKind">
            共 <b>{{ form.rows.length }}</b> 行 · 合计数量 <b class="tabular-nums" style="color: #18181b; font-size: 15px;">{{ totalQty }}</b>
          </template>
          <template v-else>
            共 <b>{{ form.rows.length }}</b> 行 · 合计金额 <b class="tabular-nums" style="color: #18181b; font-size: 15px;">¥{{ fmtMoney(totalAmount) }}</b>
          </template>
        </div>
        <div style="display: flex; gap: 10px;">
          <el-button @click="closeDrawer">取消</el-button>
          <template v-if="isApplyReviewMode">
            <el-button :loading="saving" @click="submitBill('draft')">保存</el-button>
            <el-button type="danger" plain :loading="saving" @click="rejectApply">驳回</el-button>
            <el-button type="primary" :loading="saving" @click="submitBill('approve')">审核并转采购订单</el-button>
          </template>
          <el-button v-else type="primary" :loading="saving" @click="submitBill('draft')">保存</el-button>
        </div>
      </div>
    </div>

    <MaterialPickerDialog
      v-model="pickerVisible"
      :title="`选择商品 / SKU — ${cfg.title}`"
      :default-material-type="isSalesKind ? 'PRODUCT' : 'ALL'"
      :depot-id="needDepot ? form.depotId : undefined"
      :supplier-id="isSupplierScoped ? form.organId : undefined"
      :supplier-only="isSupplierScoped"
      :supplier-name="selectedOrganName"
      :expand-sku="true"
      :price-mode="isSalesKind ? 'sale' : 'cost'"
      :hide-price="isWarehouseOnlyKind"
      :existing-bar-codes="form.rows.map((r) => r.barCode)"
      @confirm="onPickerConfirm"
    />
  </el-drawer>
</template>

<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { apiHttp, erpHttp, fmtMoney, roundDec, sumDec } from '@/api/http'
import MaterialPickerDialog from '@/components/MaterialPickerDialog.vue'
import PartnerSelect from '@/components/PartnerSelect.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: undefined },
  visible: { type: Boolean, default: false },
  billKind: { type: String, default: '' },
  mode: { type: String, default: 'PURCHASE_APPLY' },
  record: { type: Object, default: null },
  editRow: { type: Object, default: null }
})

const emit = defineEmits(['update:modelValue', 'update:visible', 'saved'])

const isOpen = computed(() => (props.modelValue !== undefined ? props.modelValue : props.visible))
const effectiveKind = computed(() => props.billKind || props.mode || 'PURCHASE_APPLY')
const isCopyMode = computed(() => props.billKind && props.mode === 'copy')
const isApplyReviewMode = computed(() => effectiveKind.value === 'PURCHASE_APPLY' && props.mode === 'review')
const sourceRow = computed(() => props.record || props.editRow || null)

function closeDrawer() {
  emit('update:modelValue', false)
  emit('update:visible', false)
}

const MODE_CFG = {
  PURCHASE_APPLY: { title: '请购单', organType: null, needDepot: false, v2Add: '/erp-v2/orders/purchase-apply/add', v2Edit: '/erp-v2/orders/purchase-apply/edit', v2Items: '/erp-v2/orders/purchase-apply/items' },
  PURCHASE_ORDER: { title: '采购订单', organType: null, needDepot: false, v2Add: '/erp-v2/orders/purchase-order/add', v2Edit: '/erp-v2/orders/purchase-order/edit', v2Items: '/erp-v2/orders/purchase-order/items' },
  PURCHASE_BACK: { title: '采购退货单', organType: '供应商', needDepot: true, jshType: '出库', jshSubType: '采购退货', prefix: 'CGTH' },
  SALE_ORDER: { title: '销售订单', organType: '客户', needDepot: false, v2Add: '/erp-v2/orders/sale-order/add', v2Edit: '/erp-v2/orders/sale-order/edit', v2Items: '/erp-v2/orders/sale-order/items' },
  SALE_OUT: { title: '销售出库单', organType: '客户', needDepot: true, jshType: '出库', jshSubType: '销售', prefix: 'XSCK' },
  SALE_BACK: { title: '销售退货单', organType: '客户', needDepot: true, jshType: '入库', jshSubType: '销售退货', prefix: 'XSTH' },
  OTHER_OUT: { title: '其它出库单', organType: null, needDepot: true, jshType: '出库', jshSubType: '其它', prefix: 'QTCK' },
  ALLOCATION: { title: '仓库调拨单', organType: null, needDepot: true, jshType: '其它', jshSubType: '调拨', prefix: 'DBCK' },
  ASSEMBLE: { title: '组装加工单', organType: null, needDepot: true, jshType: '其它', jshSubType: '组装单', prefix: 'ZZD' },
  DISASSEMBLE: { title: '拆卸单', organType: null, needDepot: true, jshType: '其它', jshSubType: '拆卸单', prefix: 'CXD' }
}

const cfg = computed(() => MODE_CFG[effectiveKind.value] || MODE_CFG.PURCHASE_APPLY)
const needOrgan = computed(() => Boolean(cfg.value.organType))
const organLabel = computed(() => cfg.value.organType || '往来单位')
const needDepot = computed(() => Boolean(cfg.value.needDepot))
const needAccount = computed(() => ['SALE_ORDER', 'SALE_OUT', 'SALE_BACK', 'PURCHASE_ORDER', 'PURCHASE_BACK'].includes(effectiveKind.value))
const isAllocation = computed(() => effectiveKind.value === 'ALLOCATION')
const isWarehouseOnlyKind = computed(() => ['OTHER_OUT', 'ALLOCATION', 'ASSEMBLE', 'DISASSEMBLE'].includes(effectiveKind.value))
const isSalesKind = computed(() => ['SALE_ORDER', 'SALE_OUT', 'SALE_BACK'].includes(effectiveKind.value))
const unitPriceLabel = computed(() => {
  if (['PURCHASE_APPLY', 'PURCHASE_ORDER', 'PURCHASE_BACK'].includes(effectiveKind.value)) return '成本价 (¥)'
  if (isSalesKind.value) return '销售价 (¥)'
  return '成本价 (¥)'
})
const isSupplierScoped = computed(() => effectiveKind.value === 'PURCHASE_BACK')
const selectedOrganName = computed(() => {
  const o = organList.value.find((x) => Number(x.id) === Number(form.organId))
  return o?.supplier || ''
})
const pickerVisible = ref(false)
const drawerTitle = computed(() => {
  if (isApplyReviewMode.value) return `审核并转采购订单 — ${sourceRow.value?.number || ''}`
  const action = isCopyMode.value ? '复制新增' : (sourceRow.value?.id && (!props.billKind || props.mode === 'edit') ? '编辑' : '新增')
  return `${action}${cfg.value.title}${sourceRow.value?.number && action === '编辑' ? ` — ${sourceRow.value.number}` : ''}`
})

const loading = ref(false)
const saving = ref(false)
const organList = ref([])
const depotList = ref([])
const accountList = ref([])

function rowSupplierOptions(row) {
  const list = Array.isArray(row.materialQuotes) ? [...row.materialQuotes] : []
  if (row.supplierId && !list.some((x) => Number(x.supplierId) === Number(row.supplierId)) && row.defaultSupplierName) {
    list.push({ supplierId: Number(row.supplierId), supplierName: row.defaultSupplierName, unitPrice: 0, isPreferred: false })
  }
  return list
}

function onRowSupplierChange(row, sid) {
  if (!sid) return
  const q = (row.materialQuotes || []).find((x) => Number(x.supplierId) === Number(sid))
  if (q && Number(q.unitPrice || 0) > 0) {
    row.unitPrice = roundDec(Number(q.unitPrice), 6)
    recalcRow(row)
  }
}

const form = reactive({
  id: null,
  number: '',
  linkNumber: '',
  organId: undefined,
  depotId: undefined,
  anotherDepotId: undefined,
  accountId: undefined,
  settlementType: 'PREPAY',
  deposit: 0,
  remark: '',
  rows: []
})

const totalAmount = computed(() =>
  sumDec(form.rows.map((r) => r.allPrice), 6)
)

const totalQty = computed(() =>
  form.rows.reduce((s, r) => s + Math.max(0, Math.round(Number(r.operNumber || 0))), 0)
)

function recalcRow(row) {
  row.unitPrice = roundDec(Number(row.unitPrice || 0), 6)
  row.allPrice = roundDec(Number(row.operNumber || 0) * row.unitPrice, 6)
}

function onAmountChange(row) {
  row.allPrice = roundDec(Number(row.allPrice || 0), 6)
  const qty = Number(row.operNumber || 0)
  if (qty > 0) {
    row.unitPrice = roundDec(row.allPrice / qty, 6)
  }
}

async function onOrganChange() {
  if (isSupplierScoped.value && !form.id && form.rows.length > 0) {
    form.rows = []
    ElMessage.info('切换供应商后已清空原明细，请重新选择该供应商关联物料')
  }
}

function openMaterialPicker() {
  pickerVisible.value = true
}

async function onPickerConfirm(pickedList) {
  const addedRows = []
  for (const m of pickedList || []) {
    const useSupplierQuote = isSupplierScoped.value && m.supplier_quoted
    let up = 0
    if (isSalesKind.value) {
      up = roundDec(Number(m.wholesale_price || m.sale_price || m.retail_price || 0), 6)
    } else if (useSupplierQuote) {
      up = roundDec(Number(m.supplier_unit_price || 0), 6)
    } else {
      up = roundDec(Number(m.purchase_price || 0), 6)
    }
    const qty = useSupplierQuote && Number(m.supplier_pack_qty || 1) > 1 ? Math.round(Number(m.supplier_pack_qty)) : 1
    const newRow = {
      materialId: m.id,
      barCode: m.bar_code || '',
      name: m.name || '',
      sku: m.sku || '',
      standard: m.standard || '',
      unit: m.unit || 'PCS',
      supplierId: undefined,
      defaultSupplierName: '',
      materialQuotes: [],
      operNumber: qty,
      unitPrice: up,
      allPrice: roundDec(qty * up, 6),
      remark: ''
    }
    form.rows.push(newRow)
    addedRows.push(newRow)
  }
  if (effectiveKind.value === 'PURCHASE_APPLY' && addedRows.length) {
    const mids = addedRows.map((r) => r.materialId).filter(Boolean)
    if (mids.length) {
      try {
        const qr = await apiHttp.get('/erp-v2/materials/supplier-quotes', { params: { material_ids: mids.join(',') } })
        const qmap = qr?.quotes || {}
        for (const r of addedRows) {
          const qs = qmap[String(r.materialId)] || []
          r.materialQuotes = qs
          if (qs.length) {
            r.supplierId = qs[0].supplierId
            r.defaultSupplierName = qs[0].supplierName
            if (Number(qs[0].unitPrice || 0) > 0) {
              r.unitPrice = roundDec(Number(qs[0].unitPrice), 6)
              recalcRow(r)
            }
          }
        }
      } catch {}
    }
  }
}

async function initDrawer() {
  loading.value = true
  try {
    const tasks = []
    if (needOrgan.value) {
      tasks.push(
        erpHttp
          .get('/supplier/list', { params: { currentPage: 1, pageSize: 100, search: JSON.stringify({ type: cfg.value.organType }) } })
          .then((r) => { organList.value = r?.data?.rows || [] })
      )
    }
    if (needDepot.value) {
      tasks.push(
        erpHttp.get('/depot/findDepotByCurrentUser').then((r) => { depotList.value = r?.data || [] })
      )
    }
    if (needAccount.value) {
      tasks.push(
        apiHttp.get('/erp-v2/finance/overview').then((r) => { accountList.value = r?.accounts || [] })
      )
    }
    await Promise.allSettled(tasks)

    const er = sourceRow.value
    const isEdit = Boolean(er?.id && (!props.billKind || props.mode === 'edit' || props.mode === 'review'))
    form.id = isEdit ? er.id : null
    form.number = isEdit ? (er.number || '') : ''
    form.linkNumber = er?.linkNumber || ''
    form.organId = er?.organId || organList.value[0]?.id
    form.depotId = er?.depotId || depotList.value[0]?.id
    form.anotherDepotId = depotList.value[1]?.id || depotList.value[0]?.id
    const defaultAcc = accountList.value.find((a) => a.is_default) || accountList.value[0]
    form.accountId = er?.accountId || defaultAcc?.id
    form.settlementType = er?.settlementType || 'PREPAY'
    form.deposit = Number(er?.changeAmount ?? er?.deposit ?? 0)
    form.remark = er?.remark || ''
    form.rows = []

    if (er?.id) {
      const v2ItemsUrl = er._sourceV2Items || cfg.value.v2Items
      if (v2ItemsUrl) {
        const ir = await apiHttp.get(v2ItemsUrl, { params: { headerId: er.id } })
        form.rows = ((ir?.data || ir)?.rows || []).map((r) => ({
          materialId: r.materialId,
          barCode: r.barCode || '',
          name: r.name || '',
          standard: r.standard || '',
          unit: r.unit || 'PCS',
          supplierId: r.defaultSupplierId ? Number(r.defaultSupplierId) : undefined,
          defaultSupplierName: r.defaultSupplierName || '',
          materialQuotes: Array.isArray(r.materialQuotes) ? r.materialQuotes : [],
          operNumber: Number(r.operNumber || 1),
          unitPrice: roundDec(Number(r.unitPrice || 0), 6),
          allPrice: roundDec(Number(r.allPrice || 0), 6),
          remark: r.remark || ''
        }))
      } else {
        const ir = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: er.id, mpList: '' } })
        const items = (ir?.data || ir)?.rows || []
        if (items[0]?.depotId) form.depotId = items[0].depotId
        if (items[0]?.anotherDepotId) form.anotherDepotId = items[0].anotherDepotId
        form.rows = items.map((r) => ({
          materialId: r.materialId,
          barCode: r.barCode || '',
          name: r.name || '',
          standard: r.standard || '',
          unit: r.unit || 'PCS',
          operNumber: Number(r.operNumber || 1),
          unitPrice: roundDec(Number(r.unitPrice || 0), 6),
          allPrice: roundDec(Number(r.allPrice || 0), 6),
          remark: r.remark || ''
        }))
      }
    }
  } finally {
    loading.value = false
  }
}

async function rejectApply() {
  if (!form.id) return
  try {
    const { value } = await ElMessageBox.prompt('请输入请购单驳回原因', '驳回请购单', {
      confirmButtonText: '确认驳回',
      cancelButtonText: '取消',
      inputValidator: (v) => (String(v || '').trim() ? true : '驳回原因不能为空')
    })
    saving.value = true
    await apiHttp.post('/erp-v2/orders/purchase-apply/audit', {
      ids: String(form.id),
      status: '4',
      auditRemark: String(value || '').trim()
    })
    ElMessage.success('请购单已驳回')
    closeDrawer()
    emit('saved')
  } catch (e) {
    if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '驳回失败')
  } finally {
    saving.value = false
  }
}

async function submitBill(actionMode = 'draft') {
  if (needOrgan.value && !form.organId) return ElMessage.warning(`请选择${organLabel.value}`)
  if (needDepot.value && !form.depotId) return ElMessage.warning('请选择仓库')
  if (isAllocation.value && (!form.anotherDepotId || form.anotherDepotId === form.depotId)) {
    return ElMessage.warning('请选择不同于调出仓的调入仓库')
  }
  if (!form.rows.length) return ElMessage.warning('请至少添加 1 条商品明细')

  saving.value = true
  try {
    if (cfg.value.v2Add) {
      const info = {
        id: form.id || undefined,
        number: form.number || undefined,
        organId: form.organId || undefined,
        accountId: form.accountId || undefined,
        settlementType: (effectiveKind.value === 'PURCHASE_ORDER' || effectiveKind.value === 'PURCHASE_APPLY') ? form.settlementType : undefined,
        totalPrice: roundDec(totalAmount.value, 6),
        deposit: effectiveKind.value === 'SALE_ORDER' ? roundDec(form.deposit || 0, 6) : undefined,
        changeAmount: effectiveKind.value === 'SALE_ORDER' ? roundDec(form.deposit || 0, 6) : undefined,
        remark: form.remark || ''
      }
      const rows = form.rows.map((r) => ({
        materialId: r.materialId,
        barCode: r.barCode,
        unit: r.unit || 'PCS',
        supplierId: r.supplierId || undefined,
        operNumber: Number(r.operNumber || 1),
        unitPrice: roundDec(r.unitPrice || 0, 6),
        allPrice: roundDec(r.allPrice || 0, 6),
        remark: r.remark || ''
      }))
      const payload = { info: JSON.stringify(info), rows: JSON.stringify(rows) }
      const res = form.id
        ? await apiHttp.put(cfg.value.v2Edit, payload)
        : await apiHttp.post(cfg.value.v2Add, payload)
      if (res?.code === 200 || res?.ok) {
        if (isApplyReviewMode.value && actionMode === 'approve' && form.id) {
          const auditRes = await apiHttp.post('/erp-v2/orders/purchase-apply/audit', {
            ids: String(form.id),
            status: '1',
            auditRemark: '',
            settlementType: form.settlementType || 'PREPAY'
          })
          if (auditRes?.code && auditRes.code !== 200) {
            throw new Error(auditRes?.data?.message || auditRes?.message || '审核转单失败')
          }
          ElMessage.success('请购单已审核通过并自动转为采购订单')
        } else {
          ElMessage.success(form.id ? '单据已更新' : '单据已新增')
        }
        closeDrawer()
        emit('saved')
      } else {
        ElMessage.warning(res?.data?.message || res?.message || '保存失败')
      }
    } else {
      // Java jshERP depotHead add/update
      let billNo = form.number
      if (!billNo) {
        const seq = await erpHttp.get('/sequence/buildNumber')
        billNo = `${cfg.value.prefix}${seq?.data?.defaultNumber || Date.now()}`
      }
      const signedTotal = isWarehouseOnlyKind.value ? 0 : (cfg.value.jshType === '入库' ? -Math.abs(totalAmount.value) : Math.abs(totalAmount.value))
      const info = {
        id: form.id || undefined,
        type: cfg.value.jshType,
        subType: cfg.value.jshSubType,
        defaultNumber: billNo,
        number: billNo,
        linkNumber: form.linkNumber || undefined,
        organId: form.organId || undefined,
        accountId: form.accountId || undefined,
        operTime: new Date().toISOString().slice(0, 19).replace('T', ' '),
        totalPrice: roundDec(signedTotal, 6),
        discountLastMoney: isWarehouseOnlyKind.value ? 0 : roundDec(Math.abs(totalAmount.value), 6),
        deposit: effectiveKind.value === 'SALE_OUT' ? roundDec(form.deposit || 0, 6) : 0,
        changeAmount: 0,
        remark: form.remark || '',
        status: '0'
      }
      const rows = form.rows.map((r) => {
        const lineAmt = isWarehouseOnlyKind.value ? 0 : roundDec(r.allPrice || 0, 6)
        const lineUnitPrice = isWarehouseOnlyKind.value ? 0 : roundDec(r.unitPrice || 0, 6)
        return {
          materialId: r.materialId,
          barCode: r.barCode,
          depotId: form.depotId,
          anotherDepotId: isAllocation.value ? form.anotherDepotId : undefined,
          unit: r.unit || 'PCS',
          operNumber: Number(r.operNumber || 1),
          unitPrice: lineUnitPrice,
          allPrice: lineAmt,
          taxMoney: 0,
          taxLastMoney: lineAmt,
          remark: r.remark || ''
        }
      })
      const payload = { info: JSON.stringify(info), rows: JSON.stringify(rows) }
      const res = form.id
        ? await erpHttp.put('/depotHead/updateDepotHeadAndDetail', payload)
        : await erpHttp.post('/depotHead/addDepotHeadAndDetail', payload)
      if (res?.code === 200) {
        ElMessage.success(form.id ? '单据已更新' : `单据 ${billNo} 已新增`)
        closeDrawer()
        emit('saved')
      } else {
        ElMessage.warning(res?.data?.message || res?.message || '保存失败')
      }
    }
  } catch (e) {
    ElMessage.error(e.message || '保存单据失败')
  } finally {
    saving.value = false
  }
}

watch(isOpen, (v) => {
  if (v) initDrawer()
})
</script>

<style scoped>
.bill-head-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  padding: 12px;
  background: #fafafa;
  border: 1px solid #ececee;
  border-radius: 8px;
}

.bill-head-grid .field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.bill-head-grid label {
  font-size: 11px;
  color: #71717a;
}

.bill-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid #f1f1f4;
}
</style>
