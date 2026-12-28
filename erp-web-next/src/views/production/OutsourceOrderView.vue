<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">委外加工单</h2>
        <p class="page-subtitle">支持按物料最小包装（MPQ）整盘/整包发料、分批完工入库与多余原料退库</p>
      </div>
      <div class="filter-right">
        <el-input v-model="filters.q" placeholder="搜委外单号 / BOM / 加工厂" clearable style="width: 210px;" @keyup.enter="loadList" @clear="loadList" />
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 115px;" @change="loadList">
          <el-option label="全部状态" value="" />
          <el-option label="待发料" value="DRAFT" />
          <el-option label="加工中" value="ISSUED" />
          <el-option label="部分完工" value="PARTIAL_DONE" />
          <el-option label="已完工" value="COMPLETED" />
        </el-select>
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openCreateModal">新增委外加工单</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="orderList" v-loading="loading" empty-text="暂无委外加工单">
        <el-table-column prop="wo_no" label="委外单号" width="165">
          <template #default="{ row }"><span class="mono-code">{{ row.wo_no }}</span></template>
        </el-table-column>
        <el-table-column prop="plan_no" label="关联生产计划" width="148" />
        <el-table-column prop="vendor_name" label="委外加工厂" min-width="115" show-overflow-tooltip />
        <el-table-column prop="bom_name" label="关联 BOM" min-width="125" show-overflow-tooltip />
        <el-table-column label="完工 / 计划" width="110" align="right">
          <template #default="{ row }"><b>{{ row.completed_qty || 0 }}</b> / {{ row.plan_qty || 0 }} 套</template>
        </el-table-column>
        <el-table-column label="单套料费" width="105" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.bom_unit_cost, 4) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="95" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="statusDot(row.status)" />
              {{ statusText(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="create_time" label="创建时间" width="152" />
        <el-table-column label="操作" width="135" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row.id)">详情 / 作业</el-button>
            <el-popconfirm v-if="row.status === 'DRAFT'" title="确定将该委外加工单置为失效吗？" @confirm="invalidateOrder(row.id)">
              <template #reference>
                <el-button link type="danger">失效</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 新增委外加工单弹窗 -->
    <el-dialog v-model="createVisible" title="新增委外加工单（SMT / 代工）" width="540px">
      <el-form label-width="105px">
        <el-form-item label="建单来源">
          <el-radio-group v-model="createForm.source_mode" @change="onSourceModeChange">
            <el-radio-button value="PLAN">按生产计划</el-radio-button>
            <el-radio-button value="BOM">直接按 BOM</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="createForm.source_mode === 'PLAN'" label="选择生产计划">
          <el-select v-model="createForm.plan_id" filterable clearable placeholder="请选择生产计划" style="width: 100%;" @change="onSelectPlan">
            <el-option v-for="p in planList" :key="p.id" :label="`${p.plan_no} — ${p.plan_name} (${p.plan_qty}套)`" :value="Number(p.id)" />
          </el-select>
        </el-form-item>
        <el-form-item v-else label="选择 BOM 清单">
          <el-select v-model="createForm.bom_id" filterable placeholder="请选择关联 BOM" style="width: 100%;">
            <el-option v-for="b in bomList" :key="b.id" :label="b.bom_name" :value="Number(b.id)" />
          </el-select>
        </el-form-item>
        <el-form-item label="委外加工厂">
          <el-select v-model="createForm.vendor_id" filterable placeholder="请选择委外加工厂" style="width: 100%;">
            <el-option v-for="s in supplierList" :key="s.id" :label="s.supplier" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="本批加工套数">
          <el-input-number v-model="createForm.plan_qty" :min="1" :precision="0" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="createForm.remark" placeholder="选填：贴片工艺要求 / 交期说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createSaving" @click="submitCreate">创建加工单</el-button>
      </template>
    </el-dialog>

    <!-- 委外加工单详情与发料/完工/退料抽屉 -->
    <el-drawer v-model="detailVisible" :title="detailOrder ? `委外加工单 — ${detailOrder.wo_no}` : '委外详情'" size="78%">
      <div v-loading="detailLoading">
        <template v-if="detailOrder">
          <el-descriptions :column="3" border size="small" style="margin-bottom: 14px;">
            <el-descriptions-item label="加工单号">{{ detailOrder.wo_no }}</el-descriptions-item>
            <el-descriptions-item label="关联生产计划">{{ detailOrder.plan_no || '-' }}</el-descriptions-item>
            <el-descriptions-item label="委外加工厂">{{ detailOrder.vendor_name || '-' }}</el-descriptions-item>
            <el-descriptions-item label="当前状态">
              <span class="status-pill"><span class="status-dot" :class="statusDot(detailOrder.status)" />{{ statusText(detailOrder.status) }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="完工进度">{{ detailOrder.completed_qty || 0 }} / {{ detailOrder.plan_qty || 0 }} 套</el-descriptions-item>
            <el-descriptions-item label="发料出库单">{{ detailOrder.issue_bill_no || '-' }}</el-descriptions-item>
          </el-descriptions>

          <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; flex-wrap: wrap;">
            <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
              <el-button size="small" @click="printIssueList">打印发料 / 备料清单</el-button>
              <el-radio-group v-if="detailOrder.status === 'DRAFT'" v-model="issueMode" size="small" @change="applyIssueMode">
                <el-radio-button value="PACK">按最小包装整包发料</el-radio-button>
                <el-radio-button value="EXACT">按 BOM 理论数量发料</el-radio-button>
              </el-radio-group>
            </div>
            <div style="display: flex; gap: 8px; flex-wrap: wrap;">
              <el-popconfirm
                v-if="detailOrder.status === 'DRAFT'"
                title="将按下方「本次实发」数量生成待审发料草稿（QTCK），确认发起吗？"
                @confirm="doIssue"
              >
                <template #reference>
                  <el-button type="primary" size="small" :loading="actionLoading">通知仓库备料发料 (QTCK草稿)</el-button>
                </template>
              </el-popconfirm>
              <el-button
                v-if="detailOrder.status === 'ISSUED' || detailOrder.status === 'PARTIAL_DONE'"
                type="primary"
                size="small"
                @click="openCompleteModal"
              >分批完工入库</el-button>
              <el-button
                v-if="detailOrder.status === 'ISSUED' || detailOrder.status === 'PARTIAL_DONE' || detailOrder.status === 'COMPLETED'"
                size="small"
                @click="openReturnModal"
              >多余原料退库 (QTRK)</el-button>
            </div>
          </div>

          <el-table :data="detailOrder.materials || []" size="small" max-height="460">
            <el-table-column prop="material_name" label="原料名称" min-width="140" show-overflow-tooltip />
            <el-table-column prop="material_spec" label="规格" min-width="120" show-overflow-tooltip />
            <el-table-column prop="shelf_position" label="货架" width="95" show-overflow-tooltip />
            <el-table-column label="最小包装" width="98" align="center">
              <template #default="{ row }">
                <span v-if="Number(row.pack_qty || 1) > 1" class="mono-tag">{{ Number(row.pack_qty) }}/{{ row.pack_unit || '盘' }}</span>
                <span v-else style="color: #a1a1aa;">1/{{ row.unit || 'PCS' }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="required_qty" label="理论应发" width="82" align="right" />
            <el-table-column label="本次实发(整包)" width="155" align="right">
              <template #default="{ row }">
                <template v-if="detailOrder.status === 'DRAFT'">
                  <div style="display: flex; align-items: center; justify-content: flex-end; gap: 4px;">
                    <el-input-number
                      v-model="row._issue_qty"
                      :min="1"
                      :step="Number(row.pack_qty || 1) > 1 ? Number(row.pack_qty) : 1"
                      :precision="0"
                      :controls="false"
                      size="small"
                      style="width: 78px;"
                    />
                    <span v-if="Number(row.pack_qty || 1) > 1" style="font-size: 11px; color: #71717a;">
                      ({{ fmtPacks(row._issue_qty, row.pack_qty) }}{{ row.pack_unit || '盘' }})
                    </span>
                  </div>
                </template>
                <template v-else>
                  <b>{{ row.issued_qty || 0 }}</b>
                </template>
              </template>
            </el-table-column>
            <el-table-column label="原料仓实时库存" width="110" align="right">
              <template #default="{ row }">
                <span :style="{ color: Number(row.live_stock || 0) < Number(detailOrder.status === 'DRAFT' ? (row._issue_qty || row.required_qty) : row.required_qty) && detailOrder.status === 'DRAFT' ? '#be123c' : '#18181b', fontWeight: 600 }">
                  {{ fmtNum(row.live_stock) }}
                </span>
              </template>
            </el-table-column>
            <el-table-column prop="returned_qty" label="已退料" width="72" align="right" />
          </el-table>
        </template>
      </div>
    </el-drawer>

    <!-- 分批完工入库弹窗 -->
    <el-dialog v-model="completeVisible" title="委外分批完工入库" width="440px">
      <el-form label-width="105px">
        <el-form-item label="剩余待完工">
          <b>{{ remainCompleteQty }} 套</b>
        </el-form-item>
        <el-form-item label="本次完工套数">
          <el-input-number v-model="completeForm.complete_qty" :min="1" :max="Math.max(1, remainCompleteQty)" :precision="0" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="本批加工费(¥)">
          <el-input-number v-model="completeForm.batch_process_fee" :min="0" :precision="2" :controls="false" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="质检流程">
          <el-checkbox v-model="completeForm.need_fqc">先送 FQC 成品检验</el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="completeVisible = false">取消</el-button>
        <el-button type="primary" :loading="actionLoading" @click="submitComplete">确认完工</el-button>
      </template>
    </el-dialog>

    <!-- 多余原料退库弹窗 -->
    <el-dialog v-model="returnVisible" title="委外多余原料退回原材料仓 (QTRK)" width="680px">
      <el-table :data="returnRows" size="small" max-height="340">
        <el-table-column prop="material_name" label="原料名称" min-width="150" show-overflow-tooltip />
        <el-table-column prop="material_spec" label="规格" min-width="130" show-overflow-tooltip />
        <el-table-column prop="issued_qty" label="已发料" width="82" align="right" />
        <el-table-column prop="returned_qty" label="已退料" width="82" align="right" />
        <el-table-column label="本次退料" width="120" align="center">
          <template #default="{ row }">
            <el-input-number v-model="row.return_qty" :min="0" :max="row.max_return" :precision="0" :controls="false" size="small" style="width: 90px;" />
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="returnVisible = false">取消</el-button>
        <el-button type="primary" :loading="actionLoading" @click="submitReturn">确认退库</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney, fmtNum } from '@/api/http'

const loading = ref(false)
const detailLoading = ref(false)
const actionLoading = ref(false)
const orderList = ref([])
const planList = ref([])
const bomList = ref([])
const supplierList = ref([])

const detailVisible = ref(false)
const detailOrder = ref(null)
const issueMode = ref('PACK')

const createVisible = ref(false)
const createSaving = ref(false)
const createForm = reactive({ source_mode: 'PLAN', plan_id: undefined, plan_no: '', bom_id: undefined, vendor_id: undefined, plan_qty: 100, remark: '' })

const completeVisible = ref(false)
const completeForm = reactive({ complete_qty: 1, batch_process_fee: 0, need_fqc: false })

const returnVisible = ref(false)
const returnRows = ref([])

const filters = reactive({ q: '', status: '' })

const remainCompleteQty = computed(() => {
  if (!detailOrder.value) return 0
  return Math.max(0, Math.round(Number(detailOrder.value.plan_qty || 0) - Number(detailOrder.value.completed_qty || 0)))
})

function statusText(s) {
  return { DRAFT: '待发料', ISSUED: '加工中', PARTIAL_DONE: '部分完工', COMPLETED: '已完工' }[s] || s
}

function statusDot(s) {
  if (s === 'COMPLETED') return 'ok'
  if (s === 'DRAFT') return 'warn'
  return 'info'
}

function fmtPacks(qty, pq) {
  const v = Number(qty || 0) / Math.max(1, Number(pq || 1))
  return Math.abs(v - Math.round(v)) < 1e-6 ? String(Math.round(v)) : v.toFixed(1)
}

function applyIssueMode() {
  if (!detailOrder.value?.materials) return
  detailOrder.value.materials.forEach((m) => {
    m._issue_qty =
      issueMode.value === 'PACK'
        ? Math.max(1, Math.round(Number(m.suggested_issue_qty || m.required_qty || 0)))
        : Math.max(1, Math.round(Number(m.required_qty || 0)))
  })
}

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/outsource-orders', { params: { q: filters.q, status: filters.status } })
    orderList.value = res?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载委外加工单失败')
  } finally {
    loading.value = false
  }
}

async function loadRefs() {
  const [p, b, s] = await Promise.allSettled([
    apiHttp.get('/erp-bom/production-plans', { params: { page: 1, page_size: 100 } }),
    apiHttp.get('/erp-bom'),
    apiHttp.get('/erp-bom/suppliers')
  ])
  if (p.status === 'fulfilled') planList.value = p.value?.items || []
  if (b.status === 'fulfilled') bomList.value = b.value?.items || []
  if (s.status === 'fulfilled') supplierList.value = s.value?.items || []
}

function openCreateModal() {
  createForm.source_mode = 'PLAN'
  createForm.plan_id = undefined
  createForm.plan_no = ''
  createForm.bom_id = undefined
  createForm.vendor_id = undefined
  createForm.plan_qty = 100
  createForm.remark = ''
  createVisible.value = true
}

function onSourceModeChange() {
  if (createForm.source_mode === 'BOM') {
    createForm.plan_id = undefined
    createForm.plan_no = ''
  } else {
    createForm.bom_id = undefined
  }
}

function onSelectPlan(pid) {
  const p = planList.value.find((x) => Number(x.id) === Number(pid))
  if (p) {
    createForm.plan_no = p.plan_no || ''
    createForm.bom_id = Number(p.bom_id)
    createForm.plan_qty = Math.max(1, Math.round(Number(p.plan_qty || 100)))
    if (!createForm.remark) createForm.remark = `来自生产计划 ${p.plan_no}`
  }
}

async function submitCreate() {
  if (createForm.source_mode === 'PLAN' && !createForm.plan_id) return ElMessage.warning('请选择关联生产计划')
  if (!createForm.bom_id) return ElMessage.warning('请选择 BOM 清单')
  if (!createForm.vendor_id) return ElMessage.warning('请选择委外加工厂')
  createSaving.value = true
  try {
    const res = await apiHttp.post('/erp-v2/outsource-orders', { ...createForm })
    ElMessage.success(`已创建委外加工单 ${res?.wo_no || ''}`)
    createVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '创建失败')
  } finally {
    createSaving.value = false
  }
}

async function openDetail(id) {
  detailVisible.value = true
  detailLoading.value = true
  issueMode.value = 'PACK'
  try {
    detailOrder.value = await apiHttp.get(`/erp-v2/outsource-orders/${id}`)
    applyIssueMode()
  } catch (e) {
    ElMessage.error(e.message || '加载委外详情失败')
  } finally {
    detailLoading.value = false
  }
}

async function doIssue() {
  if (!detailOrder.value) return
  actionLoading.value = true
  try {
    const item_quantities = (detailOrder.value.materials || []).map((m) => ({
      id: m.id,
      issue_qty: Math.max(1, Math.round(Number(m._issue_qty || m.suggested_issue_qty || m.required_qty || 0)))
    }))
    detailOrder.value = await apiHttp.post(`/erp-v2/outsource-orders/${detailOrder.value.id}/issue`, {
      auto_approve: false,
      issue_mode: issueMode.value,
      item_quantities
    })
    applyIssueMode()
    ElMessage.success(`已生成待审发料单 ${detailOrder.value.issue_bill_no || ''}`)
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '发起发料失败')
  } finally {
    actionLoading.value = false
  }
}

function openCompleteModal() {
  completeForm.complete_qty = Math.max(1, remainCompleteQty.value)
  completeForm.batch_process_fee = 0
  completeForm.need_fqc = false
  completeVisible.value = true
}

async function submitComplete() {
  if (!detailOrder.value) return
  actionLoading.value = true
  try {
    const d = await apiHttp.post(`/erp-v2/outsource-orders/${detailOrder.value.id}/complete`, { ...completeForm })
    detailOrder.value = d
    completeVisible.value = false
    ElMessage.success(d.created_qc_no ? `已生成 FQC 检验单 ${d.created_qc_no}` : `完工入库成功 ${d.created_in_bill_no || ''}`)
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '完工提交失败')
  } finally {
    actionLoading.value = false
  }
}

function openReturnModal() {
  returnRows.value = (detailOrder.value?.materials || []).map((m) => ({
    ...m,
    max_return: Math.max(0, Number(m.issued_qty || 0) - Number(m.returned_qty || 0)),
    return_qty: 0
  }))
  returnVisible.value = true
}

async function submitReturn() {
  const items = returnRows.value
    .filter((r) => Number(r.return_qty || 0) > 0)
    .map((r) => ({ material_id: r.material_id, return_qty: Number(r.return_qty) }))
  if (!items.length) return ElMessage.warning('请至少填写一项大于 0 的退料数量')
  actionLoading.value = true
  try {
    const d = await apiHttp.post(`/erp-v2/outsource-orders/${detailOrder.value.id}/return-materials`, { items })
    detailOrder.value = d
    returnVisible.value = false
    ElMessage.success(`退料入库成功 ${d.created_return_bill_no || ''}`)
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '退料提交失败')
  } finally {
    actionLoading.value = false
  }
}

async function invalidateOrder(id) {
  try {
    await apiHttp.delete(`/erp-v2/outsource-orders/${id}`)
    ElMessage.success('已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

function printIssueList() {
  if (!detailOrder.value) return
  const wo = detailOrder.value
  const esc = (v) => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const rowsHtml = (wo.materials || [])
    .map((m, idx) => {
      const pq = Math.max(1, Number(m.pack_qty || 1))
      const pu = m.pack_unit || '盘'
      const actualQ = wo.status === 'DRAFT' ? Math.round(Number(m._issue_qty || m.suggested_issue_qty || m.required_qty || 0)) : Math.round(Number(m.issued_qty || 0))
      const packStr = pq > 1 ? ` (${fmtPacks(actualQ, pq)}${pu})` : ''
      return `<tr><td style="text-align:center;">${idx + 1}</td><td>${esc(m.material_name)}</td><td>${esc(m.material_spec)}</td><td style="text-align:center;">${esc(m.shelf_position || '-')}</td><td style="text-align:center;">${pq > 1 ? `${pq}/${esc(pu)}` : `1/${esc(m.unit || 'PCS')}`}</td><td style="text-align:right;">${Math.round(Number(m.required_qty || 0))}</td><td style="text-align:right;font-weight:700;">${actualQ}${esc(packStr)}</td><td style="text-align:center;">□</td></tr>`
    })
    .join('')
  const w = window.open('', '_blank')
  if (!w) return ElMessage.warning('请允许浏览器弹窗后再打印')
  w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>委外发料清单 ${esc(wo.wo_no)}</title><style>body{font-family:Inter,"Microsoft YaHei",sans-serif;padding:24px;color:#18181b;font-size:12px;}h2{text-align:center;margin:0 0 12px;}table{width:100%;border-collapse:collapse;}th,td{border:1px solid #d4d4d8;padding:6px 8px;}th{background:#f4f4f5;}</style></head><body><h2>委外加工发料 / 备料清单 — ${esc(wo.wo_no)}</h2><p>加工厂：${esc(wo.vendor_name)} ｜ BOM：${esc(wo.bom_name)} ｜ 计划套数：${esc(wo.plan_qty)} 套</p><table><thead><tr><th>#</th><th>物料名称</th><th>规格</th><th>货架</th><th>最小包装</th><th>理论应发</th><th>实发(整包)</th><th>签收</th></tr></thead><tbody>${rowsHtml}</tbody></table><script>window.print()<\/script></body></html>`)
  w.document.close()
}

onMounted(() => {
  loadList()
  loadRefs()
})
</script>
