<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">质检管理</h2>
        <p class="page-subtitle">IQC 来料检验与 FQC 成品检验判定、自动入库与不良退货闭环工作台</p>
      </div>
      <div class="filter-right">
        <el-input
          v-model="filters.q"
          placeholder="搜质检单号 / 来源单号 / 物料 / 供应商"
          clearable
          style="width: 240px;"
          @keyup.enter="loadList"
          @clear="loadList"
        />
        <el-select v-model="filters.qc_type" style="width: 128px;" @change="loadList">
          <el-option label="全部检验类型" value="" />
          <el-option label="IQC 来料检验" value="IQC" />
          <el-option label="FQC 成品检验" value="FQC" />
        </el-select>
        <el-select v-model="filters.status" style="width: 128px;" @change="loadList">
          <el-option label="全部状态" value="" />
          <el-option label="待检" value="0" />
          <el-option label="已判定" value="1" />
          <el-option label="已执行出入库" value="2" />
        </el-select>
        <ValiditySelect v-model="filters.is_valid" @change="loadList" />
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openCreateModal">+ 新增质检单</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="list" v-loading="loading" empty-text="暂无质检任务">
        <el-table-column prop="qc_no" label="质检单号" width="165">
          <template #default="{ row }"><span class="mono-code">{{ row.qc_no }}</span></template>
        </el-table-column>
        <el-table-column prop="qc_type" label="类型" width="96" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ row.qc_type === 'IQC' ? 'IQC 来料' : 'FQC 成品' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="source_bill_no" label="来源单号" width="155" show-overflow-tooltip>
          <template #default="{ row }"><span class="mono-code">{{ row.source_bill_no || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="material_name" label="物料 / 商品" min-width="165" show-overflow-tooltip>
          <template #default="{ row }">
            <div>{{ row.material_name }}</div>
            <div v-if="row.material_spec" style="font-size: 11px; color: #71717a;">{{ row.material_spec }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="supplier_name" label="供应商 / 加工厂" width="130" show-overflow-tooltip>
          <template #default="{ row }">{{ row.supplier_name || '-' }}</template>
        </el-table-column>
        <el-table-column label="送检 / 合格 / 不良" width="150" align="center">
          <template #default="{ row }">
            <div class="tabular-nums">送检 <b>{{ row.inspect_qty }}</b></div>
            <div v-if="Number(row.status) > 0" class="tabular-nums" style="font-size: 12px; color: #52525b;">
              合格 {{ row.qualified_qty }} / 不良 {{ row.unqualified_qty }}
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="disposition" label="处置结论" width="105" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ dispositionLabel(row.disposition) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="128" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill">
              <span class="status-dot" :class="Number(row.status) === 2 ? 'ok' : Number(row.status) === 1 ? 'info' : 'warn'" />
              {{ statusLabel(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="关联单据" width="165">
          <template #default="{ row }">
            <div v-if="row.result_in_bill_no" class="mono-code" style="font-size: 12px;">入库: {{ row.result_in_bill_no }}</div>
            <div v-if="row.result_return_bill_no" class="mono-code" style="font-size: 12px; color: #71717a;">退货: {{ row.result_return_bill_no }}</div>
            <span v-if="!row.result_in_bill_no && !row.result_return_bill_no" style="color: #a1a1aa;">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="defect_reason" label="不良原因" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.defect_reason || '-' }}</template>
        </el-table-column>
        <el-table-column prop="create_time" label="创建时间" width="152" />
        <el-table-column label="操作" width="135" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row) && Number(row.status) === 0">
              <el-button link @click="openJudge(row)">质检判定</el-button>
              <el-popconfirm title="确认将该待检单置为失效吗？" @confirm="invalidateQc(row.id)">
                <template #reference>
                  <el-button link type="danger">失效</el-button>
                </template>
              </el-popconfirm>
            </template>
            <span v-else style="color: #a1a1aa; font-size: 12px;">{{ isRowInvalid(row) ? '已失效' : '已结案' }}</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 新增质检单弹窗 -->
    <el-dialog v-model="createVisible" title="新增质检单（IQC / FQC）" width="560px">
      <el-form label-width="115px" @submit.prevent>
        <el-form-item label="检验类型" required>
          <el-radio-group v-model="createForm.qc_type">
            <el-radio-button value="IQC">IQC 来料检验</el-radio-button>
            <el-radio-button value="FQC">FQC 成品检验</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="物料 / 商品" required>
          <el-select
            v-model="createForm.material_id"
            filterable
            remote
            clearable
            :remote-method="searchMaterials"
            placeholder="输入名称 / 规格 / 条码搜索物料或商品"
            style="width: 100%;"
          >
            <el-option
              v-for="m in materialOptions"
              :key="m.material_id || m.id"
              :value="m.material_id || m.id"
              :label="`${m.name}${m.standard ? ' (' + m.standard + ')' : ''} [${m.bar_code || m.barCode || ''}]`"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="来源单号">
          <el-input v-model="createForm.source_bill_no" placeholder="如采购入库单号或委外加工单号（选填）" />
        </el-form-item>
        <el-form-item label="供应商 / 加工厂">
          <el-select v-model="createForm.supplier_id" filterable clearable placeholder="选填" style="width: 100%;">
            <el-option v-for="s in supplierList" :key="s.id" :value="s.id" :label="s.supplier" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标入库仓库">
          <el-select v-model="createForm.depot_id" clearable placeholder="默认按检验类型匹配" style="width: 100%;">
            <el-option v-for="d in depotList" :key="d.id" :value="d.id" :label="d.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="送检数量" required>
          <el-input-number v-model="createForm.inspect_qty" :min="1" :precision="0" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="createForm.remark" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createSaving" @click="submitCreate">创建质检单</el-button>
      </template>
    </el-dialog>

    <!-- 质检判定弹窗 -->
    <el-dialog v-model="judgeVisible" :title="activeRow ? `质检判定 — ${activeRow.qc_no}` : '质检判定'" width="540px">
      <el-form v-if="activeRow" label-width="100px">
        <el-form-item label="检验物料">
          <b>{{ activeRow.material_name }}</b>
          <span v-if="activeRow.material_spec" style="color: #71717a; margin-left: 6px;">({{ activeRow.material_spec }})</span>
        </el-form-item>
        <el-form-item label="送检数量">
          <b class="tabular-nums">{{ activeRow.inspect_qty }}</b>
        </el-form-item>
        <el-form-item label="处置结论" required>
          <el-radio-group v-model="judgeForm.disposition" @change="onDispositionChange">
            <el-radio-button value="ACCEPT">合格入库</el-radio-button>
            <el-radio-button value="REJECT">拒收退货</el-radio-button>
            <el-radio-button value="REWORK">返工</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="合格数量" required>
          <el-input-number
            v-model="judgeForm.qualified_qty"
            :min="0"
            :max="Number(activeRow.inspect_qty || 0)"
            :precision="0"
            :disabled="isFullReturnDisposition"
            style="width: 100%;"
            @change="syncUnqualified"
          />
        </el-form-item>
        <el-form-item label="不合格数量" required>
          <el-input-number
            v-model="judgeForm.unqualified_qty"
            :min="0"
            :max="Number(activeRow.inspect_qty || 0)"
            :precision="0"
            :disabled="isFullReturnDisposition"
            style="width: 100%;"
            @change="syncQualified"
          />
          <div v-if="isFullReturnDisposition" style="font-size: 12px; color: #71717a; margin-top: 4px; line-height: 1.4;">
            拒收退货 / 返工为整单退回全部送检数量（{{ activeRow.inspect_qty }}），合格数量自动锁定为 0
          </div>
        </el-form-item>
        <el-form-item label="不良原因" :required="Number(judgeForm.unqualified_qty || 0) > 0">
          <el-input
            v-model="judgeForm.defect_reason"
            type="textarea"
            :rows="2"
            :placeholder="Number(judgeForm.unqualified_qty || 0) > 0 ? '必填：请说明不合格/退回原因（例如：引脚氧化 / 外观划伤 / 阻值超差）' : '全数合格入库时无需填写不良原因（选填）'"
          />
        </el-form-item>
        <el-form-item label="自动过账">
          <el-checkbox v-model="judgeForm.execute_stock" disabled>
            {{ activeRow.qc_type === 'FQC'
              ? '推送待上架入库单（合格）/ 同步回退委外完工与生产计划进度（拒收或返工）'
              : '放行或推送待上架入库单（合格）/ 不良品自动生成采购退货单' }}
          </el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="judgeVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitJudge">提交判定结果</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'

const loading = ref(false)
const saving = ref(false)
const createSaving = ref(false)
const list = ref([])
const supplierList = ref([])
const depotList = ref([])
const materialOptions = ref([])

const filters = reactive({
  q: '',
  qc_type: '',
  status: '',
  is_valid: '0'
})

const createVisible = ref(false)
const createForm = reactive({
  qc_type: 'IQC',
  material_id: undefined,
  source_bill_no: '',
  supplier_id: undefined,
  depot_id: undefined,
  inspect_qty: 100,
  remark: ''
})

const judgeVisible = ref(false)
const activeRow = ref(null)
const judgeForm = reactive({
  qualified_qty: 0,
  unqualified_qty: 0,
  disposition: 'ACCEPT',
  defect_reason: '',
  execute_stock: true
})

function statusLabel(st) {
  const n = Number(st)
  if (n === 0) return '待检'
  if (n === 1) return '已判定'
  if (n === 2) return '已执行入库/退货'
  return String(st)
}

function dispositionLabel(d) {
  const map = { ACCEPT: '合格入库', CONCESSION: '让步接收', REJECT: '拒收退货', REWORK: '返工', PENDING: '待判定' }
  return map[d] || '待判定'
}

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/quality-inspections', {
      params: {
        q: filters.q || '',
        qc_type: filters.qc_type || '',
        status: filters.status !== '' ? filters.status : '',
        is_valid: filters.is_valid
      }
    })
    list.value = res?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载质检单失败')
  } finally {
    loading.value = false
  }
}

async function loadRefs() {
  apiHttp.get('/erp-bom/suppliers').then((r) => { supplierList.value = r?.items || [] }).catch(() => {})
  apiHttp.get('/erp-bom/depots').then((r) => {
    depotList.value = (r?.items || []).filter((d) => d.depot_type !== 'PLATFORM')
  }).catch(() => {})
  searchMaterials('')
}

async function searchMaterials(q) {
  try {
    const r = await apiHttp.get('/erp-v2/warehouse/materials', {
      params: { q: q || '', limit: 40 }
    })
    materialOptions.value = r?.items || []
  } catch {
    materialOptions.value = []
  }
}

function openCreateModal() {
  Object.assign(createForm, {
    qc_type: 'IQC',
    material_id: undefined,
    source_bill_no: '',
    supplier_id: undefined,
    depot_id: undefined,
    inspect_qty: 100,
    remark: ''
  })
  createVisible.value = true
}

async function submitCreate() {
  if (!createForm.material_id) return ElMessage.warning('请选择待检验物料/商品')
  createSaving.value = true
  try {
    const r = await apiHttp.post('/erp-v2/quality-inspections', { ...createForm })
    ElMessage.success(`已创建质检单 ${r?.qc_no || ''}`)
    createVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '创建质检单失败')
  } finally {
    createSaving.value = false
  }
}

const isFullReturnDisposition = computed(() => judgeForm.disposition === 'REJECT' || judgeForm.disposition === 'REWORK')

function openJudge(row) {
  activeRow.value = row
  judgeForm.disposition = 'ACCEPT'
  judgeForm.qualified_qty = Math.round(Number(row.inspect_qty || 0))
  judgeForm.unqualified_qty = 0
  judgeForm.defect_reason = ''
  judgeForm.execute_stock = true
  judgeVisible.value = true
}

function onDispositionChange(val) {
  const total = Math.round(Number(activeRow.value?.inspect_qty || 0))
  if (val === 'REJECT' || val === 'REWORK') {
    judgeForm.qualified_qty = 0
    judgeForm.unqualified_qty = total
  } else {
    judgeForm.qualified_qty = total
    judgeForm.unqualified_qty = 0
  }
}

function syncUnqualified() {
  const total = Math.round(Number(activeRow.value?.inspect_qty || 0))
  const q = Math.max(0, Math.min(total, Number(judgeForm.qualified_qty || 0)))
  judgeForm.qualified_qty = Math.round(q)
  judgeForm.unqualified_qty = Math.max(0, Math.round(total - q))
}

function syncQualified() {
  const total = Math.round(Number(activeRow.value?.inspect_qty || 0))
  const uq = Math.max(0, Math.min(total, Number(judgeForm.unqualified_qty || 0)))
  judgeForm.unqualified_qty = Math.round(uq)
  judgeForm.qualified_qty = Math.max(0, Math.round(total - uq))
}

async function submitJudge() {
  if (!activeRow.value) return
  if (Number(judgeForm.unqualified_qty || 0) > 0 && !judgeForm.defect_reason.trim()) {
    return ElMessage.warning('存在不合格品时必须填写不良原因')
  }
  saving.value = true
  try {
    const d = await apiHttp.post(`/erp-v2/quality-inspections/${activeRow.value.id}/judge`, {
      qualified_qty: judgeForm.qualified_qty,
      unqualified_qty: judgeForm.unqualified_qty,
      disposition: judgeForm.disposition,
      defect_reason: judgeForm.defect_reason.trim(),
      execute_stock: judgeForm.execute_stock
    })
    let msg = '质检判定完成'
    if (d?.result_in_bill_no) msg += `，已自动入库 ${d.result_in_bill_no}`
    if (d?.result_return_bill_no) msg += `，已生成退货单 ${d.result_return_bill_no}`
    ElMessage.success(msg)
    judgeVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '提交质检判定失败')
  } finally {
    saving.value = false
  }
}

async function invalidateQc(id) {
  try {
    await apiHttp.delete(`/erp-v2/quality-inspections/${id}`)
    ElMessage.success('质检单已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效操作失败')
  }
}

onMounted(() => {
  loadList()
  loadRefs()
})
</script>
