<template>
  <el-drawer
    :model-value="modelValue"
    :title="drawerTitle"
    size="78%"
    destroy-on-close
    @close="closeDrawer"
  >
    <div v-loading="loading" class="oi-wrap">
      <!-- 顶部核心入库信息（纯仓库域：入库仓库 + 入库原因 + 备注说明） -->
      <div class="oi-head-grid">
        <div class="oi-field">
          <label>入库仓库 <span class="req">*</span></label>
          <el-select v-model="form.depotId" filterable placeholder="请选择入库仓库" style="width: 100%;" @change="onDepotChange">
            <el-option
              v-for="d in depotList"
              :key="d.id"
              :label="`${d.name}${d.depot_code ? ' (' + d.depot_code + ')' : ''}`"
              :value="d.id"
            />
          </el-select>
        </div>

        <div class="oi-field">
          <label>入库原因 <span class="req">*</span></label>
          <el-select v-model="form.reason" placeholder="请选择入库原因" style="width: 100%;">
            <el-option v-for="r in REASON_OPTIONS" :key="r" :label="r" :value="r" />
          </el-select>
        </div>

        <div class="oi-field" style="grid-column: span 2;">
          <label>备注说明（选填）</label>
          <el-input v-model="form.remark" maxlength="200" placeholder="如：盘点补录、样机入库、产线退料等" />
        </div>
      </div>

      <!-- 多 SKU 快捷添加栏 -->
      <div class="oi-add-bar" style="justify-content: space-between;">
        <el-button @click="openPicker">+ 选择商品 / SKU</el-button>
        <span style="font-size: 13px; color: #52525b; white-space: nowrap;">
          共 <b>{{ items.length }}</b> 项 · 合计入库 <b class="tabular-nums" style="color: #18181b;">{{ totalQty }}</b> 件
        </span>
      </div>

      <!-- 纯仓库入库明细表（含多货架位拆行） -->
      <el-table :data="items" size="small" border max-height="380" empty-text="请在上方搜索并添加需要入库的物料或商品">
        <el-table-column type="index" label="#" width="44" align="center" />
        <el-table-column label="物料 / 商品" min-width="220">
          <template #default="{ row }">
            <div style="font-weight: 500; color: #18181b;">
              <span v-if="row.materialId" class="mono-tag" style="margin-right: 4px;">#{{ row.materialId }}</span>
              <span>{{ row.name }}</span>
              <span v-if="row.sku" class="mono-tag" style="margin-left: 6px;">{{ row.sku }}</span>
            </div>
            <div style="font-size: 11px; color: #71717a; margin-top: 2px;">
              <span v-if="row.standard && row.standard !== row.name">{{ row.standard }} · </span>
              <span class="mono-code">{{ row.barCode }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="unit" label="单位" width="64" align="center" />
        <el-table-column label="本仓库存" width="88" align="right">
          <template #default="{ row }"><span class="tabular-nums">{{ Math.round(Number(row.stock || 0)) }}</span></template>
        </el-table-column>
        <el-table-column label="入库数量 *" width="110">
          <template #default="{ row }">
            <el-input-number v-model="row.operNumber" :min="1" :precision="0" :controls="false" size="small" style="width: 100%;" />
          </template>
        </el-table-column>
        <el-table-column label="上架货架位" width="235">
          <template #default="{ row }">
            <el-select v-model="row.shelfPosition" filterable clearable size="small" placeholder="选择上架货架位" style="width: 100%;">
              <el-option v-for="loc in depotLocations" :key="loc.id" :label="formatShelfLabel(loc)" :value="loc.location_code" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="行备注" min-width="115">
          <template #default="{ row }">
            <el-input v-model="row.remark" size="small" placeholder="选填" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="102" align="center" fixed="right">
          <template #default="{ $index }">
            <el-tooltip content="数量多需放多个货架时，点此拆分一行分别选货架" placement="top">
              <el-button link size="small" @click="splitRowForShelf($index)">拆行</el-button>
            </el-tooltip>
            <el-button link type="danger" size="small" @click="items.splice($index, 1)">移除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="oi-footer">
        <el-button link size="small" @click="goLocationManage">去「货架管理」维护货架位 →</el-button>
        <div style="display: flex; gap: 10px;">
          <el-button @click="closeDrawer">取消</el-button>
          <el-button :loading="saving" @click="submitBill('0')">保存草稿</el-button>
          <el-button type="primary" :loading="saving" @click="submitBill('1')">保存并审核入库</el-button>
        </div>
      </div>
    </div>

    <MaterialPickerDialog
      v-model="pickerVisible"
      title="选择入库商品 / SKU"
      default-material-type="ALL"
      :depot-id="form.depotId"
      :expand-sku="true"
      :hide-price="true"
      :existing-bar-codes="items.map((r) => r.barCode)"
      @confirm="onPickerConfirm"
    />
  </el-drawer>
</template>

<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { apiHttp, erpHttp, roundDec } from '@/api/http'
import MaterialPickerDialog from '@/components/MaterialPickerDialog.vue'

const LAST_IN_DEPOT_KEY = 'cs_last_in_depot_id'
const REASON_OPTIONS = ['期初库存录入', '成品完工入库', '生产退料入库', '盘盈入库', '样品/研发入库', '其它入库']

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  mode: { type: String, default: 'add' }, // add | edit | copy
  record: { type: Object, default: null }
})
const emit = defineEmits(['update:modelValue', 'saved'])
const router = useRouter()

const loading = ref(false)
const saving = ref(false)
const depotList = ref([])
const depotLocations = ref([])
const pickerVisible = ref(false)
const items = ref([])

function openPicker() {
  pickerVisible.value = true
}

function onPickerConfirm(pickedList) {
  for (const m of pickedList || []) {
    const existing = items.value.find((it) => it.barCode === m.bar_code && it.shelfPosition === (m.position || ''))
    if (existing) {
      existing.operNumber = Math.round(Number(existing.operNumber || 0)) + 1
    } else {
      items.value.push({
        materialId: m.id,
        barCode: m.bar_code || '',
        name: m.name || '',
        sku: m.sku || '',
        standard: m.standard || '',
        unit: m.unit || 'PCS',
        stock: Number(m.depot_stock ?? m.total_stock ?? 0),
        operNumber: 1,
        unitPrice: 0,
        shelfPosition: m.position || '',
        remark: ''
      })
    }
  }
}

const form = reactive({
  id: null,
  number: '',
  depotId: undefined,
  reason: '期初库存录入',
  remark: ''
})

const drawerTitle = computed(() => {
  if (props.mode === 'edit' && form.number) return `编辑手工入库单 — ${form.number}`
  if (props.mode === 'copy') return '复制新增手工入库单'
  return '新增手工入库单'
})

const totalQty = computed(() =>
  items.value.reduce((s, it) => s + Math.max(0, Math.round(Number(it.operNumber || 0))), 0)
)

function closeDrawer() {
  emit('update:modelValue', false)
}

function formatShelfLabel(loc) {
  const zone = loc.zone ? ` (${loc.zone})` : ''
  const cnt = Number(loc.material_count || 0)
  return `${loc.location_code}${zone} · ${cnt > 0 ? `在库 ${cnt} 种` : '空闲'}`
}

async function loadDepotLocations(depotId) {
  if (!depotId) {
    depotLocations.value = []
    return
  }
  try {
    const r = await apiHttp.get('/erp-v2/depot-locations', { params: { depot_id: depotId, enabled: '1' } })
    depotLocations.value = r?.items || []
  } catch {
    depotLocations.value = []
  }
}

async function onDepotChange(val) {
  if (val) localStorage.setItem(LAST_IN_DEPOT_KEY, String(val))
  await loadDepotLocations(val)
  const validCodes = new Set(depotLocations.value.map((l) => l.location_code))
  for (const it of items.value) {
    if (it.shelfPosition && !validCodes.has(it.shelfPosition)) {
      it.shelfPosition = undefined
    }
  }
}

function splitRowForShelf(idx) {
  const src = items.value[idx]
  if (!src) return
  const origQty = Math.max(1, Math.round(Number(src.operNumber || 1)))
  let halfA = origQty
  let halfB = 1
  if (origQty >= 2) {
    halfA = Math.ceil(origQty / 2)
    halfB = origQty - halfA
    src.operNumber = halfA
  }
  items.value.splice(idx + 1, 0, {
    ...src,
    rowKey: `${src.materialId}_${src.barCode}_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
    operNumber: halfB,
    shelfPosition: undefined
  })
  ElMessage.info('已拆出一行，请为新行选择另一货架位并核对数量')
}

function goLocationManage() {
  closeDrawer()
  router.push('/warehouse/locations')
}

function pickDefaultDepotId() {
  const saved = Number(localStorage.getItem(LAST_IN_DEPOT_KEY) || 0)
  if (saved && depotList.value.some((d) => Number(d.id) === saved)) return saved
  const def = depotList.value.find((d) => d.is_default) || depotList.value.find((d) => d.depot_type === 'FINISHED') || depotList.value[0]
  return def?.id
}

async function initDrawer() {
  loading.value = true
  items.value = []
  try {
    const depRes = await apiHttp.get('/erp-bom/depots').catch(() => null)
    depotList.value = (depRes?.items || []).filter((d) => String(d.depot_type || 'GENERAL').toUpperCase() !== 'PLATFORM')

    const rec = props.record || null
    const isEdit = props.mode === 'edit' && Boolean(rec?.id)
    const isCopy = props.mode === 'copy' && Boolean(rec?.id)

    if (!isEdit && !isCopy) {
      const seq = await erpHttp.get('/sequence/buildNumber').catch(() => null)
      form.id = null
      form.number = `QTRK${seq?.data?.defaultNumber || Date.now()}`
      form.depotId = pickDefaultDepotId()
      form.reason = '期初库存录入'
      form.remark = ''
    } else {
      const rawRemark = String(rec.remark || '')
      const m = rawRemark.match(/^\[([^\]]+)\]\s*(.*)$/)
      const parsedReason = m && REASON_OPTIONS.includes(m[1]) ? m[1] : '其它入库'
      const parsedRemark = m && REASON_OPTIONS.includes(m[1]) ? m[2] : rawRemark
      let number = rec.number || ''
      if (isCopy) {
        const seq = await erpHttp.get('/sequence/buildNumber').catch(() => null)
        number = `QTRK${seq?.data?.defaultNumber || Date.now()}`
      }
      form.id = isEdit ? rec.id : null
      form.number = number
      form.depotId = rec.depotId ? Number(rec.depotId) : pickDefaultDepotId()
      form.reason = parsedReason
      form.remark = parsedRemark

      const detRes = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: rec.id, mpList: '', linkType: 'basic' } }).catch(() => null)
      const rows = detRes?.data?.rows || []
      if (rows[0]?.depotId) form.depotId = Number(rows[0].depotId)
      items.value = rows.filter((r) => r && r.barCode).map((r, idx) => ({
        rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
        materialId: r.materialId,
        materialExtendId: r.materialExtendId || 0,
        barCode: r.barCode,
        sku: r.sku || '',
        name: r.name || r.barCode,
        standard: r.standard || '',
        unit: r.unit || 'PCS',
        stock: Number(r.stock || 0),
        operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
        unitPrice: Number(r.unitPrice || 0),
        shelfPosition: r.position || undefined,
        remark: r.remark || ''
      }))
    }
    await loadDepotLocations(form.depotId)
  } finally {
    loading.value = false
  }
}

async function submitBill(status) {
  if (!form.depotId) return ElMessage.warning('请选择入库仓库')
  if (!form.reason) return ElMessage.warning('请选择入库原因')
  if (!items.value.length) return ElMessage.warning('请至少添加一条入库物料或商品')
  for (const it of items.value) {
    if (!Math.round(Number(it.operNumber || 0))) {
      return ElMessage.warning(`请填写「${it.name}」大于 0 的入库数量`)
    }
  }
  localStorage.setItem(LAST_IN_DEPOT_KEY, String(form.depotId))
  const mergedRemark = `[${form.reason}]${form.remark ? ' ' + form.remark.trim() : ''}`
  let totalPrice = 0
  const rows = items.value.map((it) => {
    const qty = Math.round(Number(it.operNumber))
    const up = roundDec(Number(it.unitPrice || 0), 6)
    const allPrice = roundDec(qty * up, 6)
    totalPrice = roundDec(totalPrice + allPrice, 6)
    return {
      depotId: String(form.depotId),
      barCode: it.barCode,
      sku: it.sku || '',
      name: it.name,
      standard: it.standard || '',
      unit: it.unit || 'PCS',
      operNumber: qty,
      unitPrice: up,
      allPrice,
      remark: it.shelfPosition ? `[货架:${it.shelfPosition}]${it.remark ? ' ' + it.remark : ''}` : (it.remark || '')
    }
  })
  const billMain = {
    id: form.id || undefined,
    type: '入库',
    subType: '其它',
    defaultNumber: form.number,
    number: form.number,
    operTime: new Date().toISOString().slice(0, 19).replace('T', ' '),
    totalPrice: roundDec(-totalPrice, 6),
    remark: mergedRemark,
    fileName: '',
    status
  }
  saving.value = true
  try {
    const res = form.id
      ? await erpHttp.put('/depotHead/updateDepotHeadAndDetail', { info: JSON.stringify(billMain), rows: JSON.stringify(rows) })
      : await erpHttp.post('/depotHead/addDepotHeadAndDetail', { info: JSON.stringify(billMain), rows: JSON.stringify(rows) })
    if (res?.code === 200) {
      const allocations = items.value
        .filter((it) => it.materialId && String(it.shelfPosition || '').trim())
        .map((it) => ({
          material_id: it.materialId,
          material_extend_id: it.materialExtendId || 0,
          bar_code: it.barCode,
          location_code: String(it.shelfPosition).trim(),
          qty: Math.round(Number(it.operNumber || 0))
        }))
      if (allocations.length) {
        await apiHttp.post('/erp-v2/materials/shelf-putaway', { depot_id: form.depotId, allocations }).catch(() => {})
      }
      ElMessage.success(status === '1' ? '入库单已审核并同步库存与货架位分布' : '入库单草稿保存成功')
      closeDrawer()
      emit('saved')
    } else {
      ElMessage.warning(res?.data?.message || res?.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '提交入库单失败')
  } finally {
    saving.value = false
  }
}

watch(() => props.modelValue, (v) => {
  if (v) initDrawer()
})
</script>

<style scoped>
.oi-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.oi-head-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  padding: 12px;
  background: #fafafa;
  border: 1px solid #ececee;
  border-radius: 8px;
}

.oi-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.oi-field label {
  font-size: 12px;
  color: #52525b;
  font-weight: 500;
}

.req {
  color: #be123c;
}

.oi-add-bar {
  display: flex;
  align-items: center;
  gap: 12px;
}

.oi-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 8px;
  padding-top: 12px;
  border-top: 1px solid #ececee;
}
</style>
