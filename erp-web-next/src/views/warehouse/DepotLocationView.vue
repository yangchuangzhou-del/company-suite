<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">货架管理</h2>
        <p class="page-subtitle">统一维护各仓库库区、货架位、批量生成储位与在架物料明细</p>
      </div>
      <div class="filter-right">
        <el-button @click="openBatchModal">批量生成货架</el-button>
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openModal(null)">+ 新增货架位</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-select v-model="filters.depot_id" placeholder="所属仓库" clearable style="width: 150px;" @change="loadList">
          <el-option v-for="d in depots" :key="d.id" :label="d.name" :value="d.id" />
        </el-select>
        <el-select v-model="filters.zone" placeholder="所属库区（全部）" filterable allow-create default-first-option clearable style="width: 155px;" @change="loadList">
          <el-option v-for="z in zoneOptions" :key="z" :label="z" :value="z" />
        </el-select>
        <el-select v-model="filters.enabled" placeholder="启用状态" clearable style="width: 115px;" @change="loadList">
          <el-option label="全部状态" value="" />
          <el-option label="启用" value="1" />
          <el-option label="停用" value="0" />
        </el-select>
        <el-input v-model="filters.q" placeholder="搜货架编码 / 备注" clearable style="width: 175px;" @keyup.enter="loadList" @clear="loadList" />
        <ValiditySelect v-model="filters.is_valid" @change="loadList" />
        <el-button type="primary" @click="loadList">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="locations" v-loading="loading" empty-text="暂无货架位">
        <el-table-column prop="location_code" label="货架编码" width="155">
          <template #default="{ row }"><span class="mono-code">{{ row.location_code }}</span></template>
        </el-table-column>
        <el-table-column label="所属仓库" width="155" show-overflow-tooltip>
          <template #default="{ row }">
            <span>{{ row.depot_name }}</span>
            <span v-if="row.depot_code" class="mono-tag" style="margin-left: 4px;">{{ row.depot_code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="zone" label="所属库区" width="125" show-overflow-tooltip>
          <template #default="{ row }">{{ row.zone || '-' }}</template>
        </el-table-column>
        <el-table-column label="架 / 层 / 位" width="125" align="center">
          <template #default="{ row }">
            <span class="tabular-nums">{{ row.rack_no || '-' }}架 / {{ row.level_no || '-' }}层 / {{ row.slot_no || '-' }}位</span>
          </template>
        </el-table-column>
        <el-table-column label="用途" width="105" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ usageLabel(row.usage_type) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="存放物料" width="115" align="center">
          <template #default="{ row }">
            <el-button v-if="Number(row.material_count || 0) > 0" link @click="openMaterials(row)">
              {{ row.material_count }} 种（查看）
            </el-button>
            <span v-else style="color: #a1a1aa;">空闲</span>
          </template>
        </el-table-column>
        <el-table-column label="本仓在库总数" width="110" align="right">
          <template #default="{ row }"><span class="tabular-nums">{{ Math.round(Number(row.total_stock || 0)) }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="92" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'warn'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip />
        <el-table-column label="操作" width="190" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openMaterials(row)">在架物料</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-popconfirm title="确认将该货架位置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 新增 / 编辑货架弹窗 -->
    <el-dialog v-model="modalVisible" :title="form.id ? '编辑货架位' : '新增货架位'" width="520px">
      <el-form label-width="95px">
        <el-form-item label="所属仓库" required>
          <el-select v-model="form.depot_id" :disabled="!!form.id" style="width: 100%;" @change="(did) => { if (!form.id) form.zone = defaultZoneForDepot(did) }">
            <el-option v-for="d in depots" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="货架编码" required>
          <el-input v-model="form.location_code" :disabled="!!form.id" placeholder="如：R01-A01-1-01" />
        </el-form-item>
        <el-form-item label="所属库区" required>
          <el-select v-model="form.zone" filterable allow-create default-first-option placeholder="请选择或输入所属库区" style="width: 100%;">
            <el-option v-for="z in zoneOptions" :key="z" :label="z" :value="z" />
          </el-select>
        </el-form-item>
        <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 0 10px;">
          <el-form-item label="架号" label-width="50px"><el-input v-model="form.rack_no" placeholder="A01" /></el-form-item>
          <el-form-item label="层号" label-width="50px"><el-input v-model="form.level_no" placeholder="1" /></el-form-item>
          <el-form-item label="位号" label-width="50px"><el-input v-model="form.slot_no" placeholder="01" /></el-form-item>
        </div>
        <el-form-item label="储位用途">
          <el-radio-group v-model="form.usage_type">
            <el-radio-button value="NORMAL">常规储位</el-radio-button>
            <el-radio-button value="RECEIVING">待检暂存</el-radio-button>
            <el-radio-button value="DEFECTIVE">不良品位</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="启用状态">
          <el-switch v-model="form.enabled" :active-value="1" :inactive-value="0" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="modalVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>

    <!-- 批量生成货架弹窗 -->
    <el-dialog v-model="batchVisible" title="批量生成货架储位" width="520px">
      <el-form label-width="95px">
        <el-form-item label="所属仓库" required>
          <el-select v-model="batchForm.depot_id" style="width: 100%;" @change="(did) => { batchForm.zone = defaultZoneForDepot(did) }">
            <el-option v-for="d in depots" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="所属库区" required>
          <el-select v-model="batchForm.zone" filterable allow-create default-first-option placeholder="请选择或输入所属库区" style="width: 100%;">
            <el-option v-for="z in zoneOptions" :key="z" :label="z" :value="z" />
          </el-select>
        </el-form-item>
        <el-form-item label="架号前缀"><el-input v-model="batchForm.rack_prefix" placeholder="如：A" /></el-form-item>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0 12px;">
          <el-form-item label="起始架号"><el-input-number v-model="batchForm.rack_start" :min="1" style="width: 100%;" /></el-form-item>
          <el-form-item label="结束架号"><el-input-number v-model="batchForm.rack_end" :min="1" style="width: 100%;" /></el-form-item>
          <el-form-item label="每架层数"><el-input-number v-model="batchForm.level_count" :min="1" :max="20" style="width: 100%;" /></el-form-item>
          <el-form-item label="每层位数"><el-input-number v-model="batchForm.slot_count" :min="1" :max="50" style="width: 100%;" /></el-form-item>
        </div>
        <el-form-item label="储位用途">
          <el-radio-group v-model="batchForm.usage_type">
            <el-radio-button value="NORMAL">常规储位</el-radio-button>
            <el-radio-button value="RECEIVING">待检暂存</el-radio-button>
            <el-radio-button value="DEFECTIVE">不良品位</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="batchVisible = false">取消</el-button>
        <el-button type="primary" :loading="batchSaving" @click="submitBatch">确认生成</el-button>
      </template>
    </el-dialog>

    <!-- 在架物料与未知包裹抽屉 -->
    <el-drawer v-model="matDrawerVisible" :title="activeLoc ? `在架物料与包裹 — ${activeLoc.location_code} (${activeLoc.depot_name})` : '在架物料'" size="62%">
      <el-table :data="shelfMaterials" v-loading="matLoading" size="small" empty-text="当前货架暂无存放物料">
        <el-table-column label="商品ID" width="80">
          <template #default="{ row }"><span class="mono-code">#{{ row.id }}</span></template>
        </el-table-column>
        <el-table-column prop="bar_code" label="条码" width="125" />
        <el-table-column prop="name" label="物料 / 商品名称" min-width="150" />
        <el-table-column prop="standard" label="规格" min-width="140" show-overflow-tooltip />
        <el-table-column prop="unit" label="单位" width="65" align="center" />
        <el-table-column label="本仓在架库存" width="110" align="right">
          <template #default="{ row }">
            <span class="mono-code" style="font-weight: 600;">{{ Math.round(Number(row.depot_stock || 0)) }}</span>
          </template>
        </el-table-column>
      </el-table>

      <template v-if="shelfParcels.length">
        <div style="font-size: 13px; font-weight: 600; margin: 18px 0 8px;">在架未知包裹暂存（{{ shelfParcels.length }} 件）</div>
        <el-table :data="shelfParcels" size="small" border>
          <el-table-column prop="parcel_no" label="包裹单号" width="145">
            <template #default="{ row }"><span class="mono-code">{{ row.parcel_no }}</span></template>
          </el-table-column>
          <el-table-column prop="tracking_no" label="快递单号" width="150">
            <template #default="{ row }"><span class="mono-code">{{ row.tracking_no || '-' }}</span></template>
          </el-table-column>
          <el-table-column prop="package_desc" label="包裹描述" min-width="170" show-overflow-tooltip />
          <el-table-column label="件数" width="70" align="right">
            <template #default="{ row }"><span class="mono-code">{{ Math.round(Number(row.package_qty || 1)) }}</span></template>
          </el-table-column>
          <el-table-column prop="create_time" label="上架时间" width="150" />
        </el-table>
      </template>
      <AuditMetaBar :record="activeLoc" />
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const DEFAULT_ZONES = ['电子料区', '贴片料区', '结构包材区', '半成品区', '成品区', '待检区', '不良品区', '通用区']

const loading = ref(false)
const saving = ref(false)
const batchSaving = ref(false)
const depots = ref([])
const locations = ref([])

const zoneOptions = computed(() => {
  const set = new Set(DEFAULT_ZONES)
  locations.value.forEach((l) => { if (l.zone && String(l.zone).trim()) set.add(String(l.zone).trim()) })
  return Array.from(set)
})

function defaultZoneForDepot(depotId) {
  const d = depots.value.find((x) => Number(x.id) === Number(depotId))
  const map = { RAW: '电子料区', SEMI: '半成品区', FINISHED: '成品区', GENERAL: '通用区' }
  return map[String(d?.depot_type || '').toUpperCase()] || '通用区'
}

const filters = reactive({ depot_id: undefined, zone: '', enabled: '', q: '', is_valid: '0' })

const modalVisible = ref(false)
const form = reactive({
  id: null,
  depot_id: undefined,
  location_code: '',
  zone: '',
  rack_no: '',
  level_no: '',
  slot_no: '',
  usage_type: 'NORMAL',
  enabled: 1,
  remark: ''
})

const batchVisible = ref(false)
const batchForm = reactive({
  depot_id: undefined,
  zone: '',
  rack_prefix: 'A',
  rack_start: 1,
  rack_end: 2,
  level_count: 3,
  slot_count: 4,
  usage_type: 'NORMAL'
})

const matDrawerVisible = ref(false)
const matLoading = ref(false)
const activeLoc = ref(null)
const shelfMaterials = ref([])
const shelfParcels = ref([])

function usageLabel(u) {
  return { NORMAL: '常规储位', RECEIVING: '待检暂存', DEFECTIVE: '不良品位' }[u] || '常规储位'
}

function onReset() {
  Object.assign(filters, { depot_id: undefined, zone: '', enabled: '', q: '', is_valid: '0' })
  loadList()
}

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/depot-locations', {
      params: {
        depot_id: filters.depot_id || undefined,
        zone: filters.zone || '',
        enabled: filters.enabled || '',
        q: filters.q || '',
        is_valid: filters.is_valid
      }
    })
    locations.value = res?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载货架位失败')
  } finally {
    loading.value = false
  }
}

function openModal(row) {
  const depId = row?.depot_id || depots.value[0]?.id
  Object.assign(form, {
    id: row?.id || null,
    depot_id: depId,
    location_code: row?.location_code || '',
    zone: row?.zone || defaultZoneForDepot(depId),
    rack_no: row?.rack_no || '',
    level_no: row?.level_no || '',
    slot_no: row?.slot_no || '',
    usage_type: row?.usage_type || 'NORMAL',
    enabled: row ? Number(row.enabled ?? 1) : 1,
    remark: row?.remark || ''
  })
  modalVisible.value = true
}

async function submitForm() {
  if (!form.depot_id || !form.location_code.trim()) return ElMessage.warning('请填写所属仓库与货架编码')
  if (!String(form.zone || '').trim()) return ElMessage.warning('请选择所属库区')
  saving.value = true
  try {
    if (form.id) await apiHttp.put(`/erp-v2/depot-locations/${form.id}`, { ...form })
    else await apiHttp.post('/erp-v2/depot-locations', { ...form })
    ElMessage.success(form.id ? '货架位已更新' : '货架位已新增')
    modalVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

function openBatchModal() {
  const depId = depots.value[0]?.id
  Object.assign(batchForm, {
    depot_id: depId,
    zone: defaultZoneForDepot(depId),
    rack_prefix: 'A',
    rack_start: 1,
    rack_end: 2,
    level_count: 3,
    slot_count: 4,
    usage_type: 'NORMAL'
  })
  batchVisible.value = true
}

async function submitBatch() {
  if (!batchForm.depot_id) return ElMessage.warning('请选择所属仓库')
  if (!String(batchForm.zone || '').trim()) return ElMessage.warning('请选择所属库区')
  batchSaving.value = true
  try {
    const r = await apiHttp.post('/erp-v2/depot-locations/batch-generate', { ...batchForm })
    const cnt = r?.created ?? r?.created_count ?? (Array.isArray(r?.items) ? r.items.length : 0)
    ElMessage.success(`批量生成完成，新增 ${cnt} 个货架位`)
    batchVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '批量生成失败')
  } finally {
    batchSaving.value = false
  }
}

async function openMaterials(loc) {
  activeLoc.value = loc
  matDrawerVisible.value = true
  matLoading.value = true
  try {
    const res = await apiHttp.get(`/erp-v2/depot-locations/${loc.id}/materials`)
    shelfMaterials.value = res?.materials || res?.items || []
    shelfParcels.value = res?.parcels || []
  } catch (e) {
    ElMessage.error(e.message || '加载在架物料失败')
  } finally {
    matLoading.value = false
  }
}

async function invalidateRow(row) {
  try {
    await apiHttp.delete(`/erp-v2/depot-locations/${row.id}`)
    ElMessage.success('货架位已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(() => {
  apiHttp.get('/erp-bom/depots').then((r) => {
    depots.value = (r?.items || []).filter((d) => d.depot_type !== 'PLATFORM')
  }).catch(() => {})
  loadList()
})
</script>
