<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">生产计划</h2>
        <p class="page-subtitle">选择 BOM 与套数，自动按实时库存与供应商最小包装（MPQ）核算净缺口并生成请购单</p>
      </div>
      <div class="filter-right">
        <el-input v-model="filters.q" placeholder="搜单号 / 计划名称 / BOM / 商品" clearable style="width: 215px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 118px;" @change="onSearch">
          <el-option label="全部状态" value="" />
          <el-option label="待生产" value="PENDING" />
          <el-option label="生产中" value="IN_PROGRESS" />
          <el-option label="已完工" value="COMPLETED" />
          <el-option label="已取消" value="CANCELLED" />
        </el-select>
        <el-date-picker v-model="filters.dateRange" type="daterange" value-format="YYYY-MM-DD" range-separator="~" start-placeholder="开始日期" end-placeholder="结束日期" style="width: 225px;" @change="onSearch" />
        <ValiditySelect v-model="validity" @change="onSearch" />
        <el-button @click="loadPlans">刷新</el-button>
        <el-button type="primary" @click="openCreateDrawer">+ 新增生产计划</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="plans" v-loading="loading" empty-text="暂无生产计划">
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="plan_no" label="计划单号" width="175">
          <template #default="{ row }">
            <span class="mono-code">{{ row.plan_no }}</span>
            <span v-if="isRowInvalid(row)" class="status-pill" style="margin-left: 6px;"><span class="status-dot danger" />已失效</span>
          </template>
        </el-table-column>
        <el-table-column prop="plan_name" label="计划名称" min-width="180" show-overflow-tooltip />
        <el-table-column prop="apply_bill_no" label="关联请购单" width="165">
          <template #default="{ row }">
            <el-button v-if="row.apply_bill_no" link class="mono-code" @click="$router.push('/purchase/apply')">{{ row.apply_bill_no }}</el-button>
            <span v-else style="color: #a1a1aa;">-</span>
          </template>
        </el-table-column>
        <el-table-column label="计划套数" width="95" align="right">
          <template #default="{ row }">{{ fmtNum(row.plan_qty) }} 套</template>
        </el-table-column>
        <el-table-column label="预估料费" width="135" align="right">
          <template #default="{ row }">
            <div class="tabular-nums"><b>¥{{ fmtMoney(row.total_est_cost ?? row.total_cost ?? 0, 2) }}</b></div>
            <div v-if="row.unit_bom_cost" style="font-size: 11px; color: #71717a;">单套 ¥{{ fmtMoney(row.unit_bom_cost, 4) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="计划状态" width="116" align="center">
          <template #header>
            <el-tooltip placement="top" :show-after="120" effect="dark">
              <template #content>
                <div style="line-height: 1.7; max-width: 380px;">
                  <div style="font-weight: 600; margin-bottom: 4px;">生产计划状态流转规则（支持 1 计划 → 多委外单）</div>
                  <div>① <b>待生产</b> → 发起第 1 条委外加工单 → 自动变为 <b>生产中</b></div>
                  <div>② <b>生产中</b> → 支持继续拆出多条委外单（分厂并行 / 半成品→成品多工序）</div>
                  <div>③ <b>已完工</b> → 所有委外单均完工，且目标为最终成品的累计完工数 ≥ 计划套数时自动完工（纯半成品计划可手工确认完工）</div>
                  <div>④ <b>回退 / 取消</b> → FQC 成品拒收导致成品数不足自动回退 <b>生产中</b>；无已发料/已完工委外单时才允许置为 <b>已取消</b></div>
                </div>
              </template>
              <span style="cursor: help; border-bottom: 1px dashed #a1a1aa;">计划状态 ?</span>
            </el-tooltip>
          </template>
          <template #default="{ row }">
            <el-tooltip placement="top" :show-after="180" effect="dark">
              <template #content>
                <div style="line-height: 1.65;">
                  <div>当前状态：<b>{{ { PENDING: '待生产', IN_PROGRESS: '生产中', COMPLETED: '已完工', CANCELLED: '已取消' }[row.status] || row.status || '待生产' }}</b></div>
                  <div v-if="row.outsource_wo_nos?.length">关联委外单 ({{ row.outsource_wo_nos.length }})：{{ row.outsource_wo_nos.join('、') }}</div>
                  <div v-else>尚未发起委外加工单</div>
                  <div style="opacity: 0.85; margin-top: 2px;">支持拆出多条委外单：半成品工序完工保持「生产中」，成品完工达标自动「已完工」</div>
                </div>
              </template>
              <span class="status-pill" style="cursor: help;">
                <span class="status-dot" :class="row.status === 'COMPLETED' ? 'ok' : row.status === 'CANCELLED' ? 'danger' : 'warn'" />
                {{ { PENDING: '待生产', IN_PROGRESS: '生产中', COMPLETED: '已完工', CANCELLED: '已取消' }[row.status] || row.status || '待生产' }}
              </span>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column prop="bom_name" label="关联 BOM" min-width="130" show-overflow-tooltip />
        <el-table-column prop="create_time" label="创建时间" width="155" />
        <el-table-column label="操作" width="235" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetailDrawer(row.id)">详情</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-dropdown trigger="click" @command="(st) => changePlanStatus(row.id, st)" style="margin: 0 8px;">
                <el-button link>状态</el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="PENDING">待生产</el-dropdown-item>
                    <el-dropdown-item command="IN_PROGRESS">生产中</el-dropdown-item>
                    <el-dropdown-item command="COMPLETED">已完工</el-dropdown-item>
                    <el-dropdown-item command="CANCELLED">已取消</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
              <el-button
                v-if="!['COMPLETED', 'CANCELLED'].includes(String(row.status || '').toUpperCase())"
                link
                @click="$router.push({ path: '/production/outsource', query: { planId: row.id } })"
              >发起委外</el-button>
              <el-popconfirm title="确认将该生产计划置为失效吗？" @confirm="invalidatePlan(row.id)">
                <template #reference>
                  <el-button link type="danger">失效</el-button>
                </template>
              </el-popconfirm>
            </template>
            <span v-else style="color: #a1a1aa; font-size: 12px;">已失效</span>
          </template>
        </el-table-column>
      </el-table>

      <div style="display: flex; justify-content: flex-end; margin-top: 14px;">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.size"
          :page-sizes="[20, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadPlans"
          @size-change="onSearch"
        />
      </div>
    </div>

    <!-- 生产计划详情抽屉 -->
    <el-drawer v-model="detailVisible" :title="detailPlan ? `生产计划详情 — ${detailPlan.plan_no}` : '计划详情'" size="76%">
      <div v-loading="detailLoading">
        <template v-if="detailPlan">
          <el-descriptions :column="3" border size="small" style="margin-bottom: 14px;">
            <el-descriptions-item label="计划单号">{{ detailPlan.plan_no }}</el-descriptions-item>
            <el-descriptions-item label="计划名称">{{ detailPlan.plan_name }}</el-descriptions-item>
            <el-descriptions-item label="关联 BOM">{{ detailPlan.bom_name }}</el-descriptions-item>
            <el-descriptions-item label="计划套数">{{ detailPlan.plan_qty }} 套</el-descriptions-item>
            <el-descriptions-item label="预估料费">¥{{ fmtMoney(detailPlan.total_est_cost ?? detailPlan.total_cost ?? 0, 2) }}</el-descriptions-item>
            <el-descriptions-item label="关联请购单">{{ detailPlan.apply_bill_no || '-' }}</el-descriptions-item>
            <el-descriptions-item label="备注" :span="3">{{ detailPlan.notes || '-' }}</el-descriptions-item>
          </el-descriptions>
          <el-table :data="detailItems" size="small">
            <el-table-column prop="part_name" label="物料名称" min-width="130" />
            <el-table-column prop="spec" label="规格" min-width="140" show-overflow-tooltip />
            <el-table-column prop="designator" label="位号" width="95" show-overflow-tooltip />
            <el-table-column prop="supplier_name" label="供应商" width="115" show-overflow-tooltip />
            <el-table-column prop="unit_qty" label="单套" width="65" align="right" />
            <el-table-column prop="req_qty" label="需求总数" width="85" align="right" />
            <el-table-column label="单价" width="95" align="right"><template #default="{ row }">¥{{ fmtMoney(row.unit_price, 6) }}</template></el-table-column>
            <el-table-column label="小计" width="115" align="right"><template #default="{ row }">¥{{ fmtMoney(row.subtotal_amount, 6) }}</template></el-table-column>
          </el-table>
          <AuditMetaBar :record="detailPlan" />
        </template>
      </div>
    </el-drawer>

    <!-- 新增生产计划与整包请购预览抽屉 -->
    <el-drawer v-model="createVisible" title="新增生产计划（实时库存与 MPQ 整包核算）" size="82%">
      <div class="plan-form-bar">
        <div class="field">
          <label>选择 BOM 清单 *</label>
          <el-select v-model="createForm.bom_id" filterable placeholder="请选择 BOM" style="width: 240px;" @change="onSelectBom">
            <el-option v-for="b in bomList" :key="b.id" :label="b.bom_name" :value="Number(b.id)" />
          </el-select>
        </div>
        <div class="field">
          <label>计划生产套数 *</label>
          <el-input-number v-model="createForm.plan_qty" :min="1" :precision="0" style="width: 140px;" />
        </div>
        <div class="field">
          <label>计划名称（选填）</label>
          <el-input v-model="createForm.plan_name" placeholder="留空自动生成" style="width: 200px;" />
        </div>
        <div class="field">
          <label>备注</label>
          <el-input v-model="createForm.remark" placeholder="批次说明 / 交期" style="width: 200px;" />
        </div>
      </div>

      <div v-if="selectedBom" class="summary-strip">
        <div class="sum-box">
          <div class="sum-lbl">计划套数</div>
          <div class="sum-val num">{{ createForm.plan_qty }} 套</div>
        </div>
        <div class="sum-box">
          <div class="sum-lbl">BOM 物料项</div>
          <div class="sum-val num">{{ previewRows.length }} 项</div>
        </div>
        <div class="sum-box">
          <div class="sum-lbl">单套料费</div>
          <div class="sum-val num">¥{{ fmtMoney(previewSummary.unitCost, 4) }}</div>
        </div>
        <div class="sum-box">
          <div class="sum-lbl">最小购买请购金额</div>
          <div class="sum-val num">¥{{ fmtMoney(previewSummary.minPurchaseCost, 2) }}</div>
        </div>
      </div>

      <el-table :data="previewRows" v-loading="bomLoading" size="small" max-height="420" empty-text="请先在上方选择 BOM 清单">
        <el-table-column type="index" label="#" width="44" align="center" />
        <el-table-column prop="spec" label="规格 / 名称" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">{{ row.spec || row.part_name }}</template>
        </el-table-column>
        <el-table-column label="最小包装(MPQ)" width="105" align="center">
          <template #default="{ row }">
            <span v-if="Number(row.pack_qty || 1) > 1" class="mono-tag">{{ Number(row.pack_qty) }}/{{ row.pack_unit || '盘' }}</span>
            <span v-else style="color: #a1a1aa;">1/{{ row.unit || 'PCS' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="unit_qty" label="单套" width="60" align="right" />
        <el-table-column prop="calc_req_qty" label="所需总量" width="85" align="right" />
        <el-table-column label="实时库存" width="85" align="right">
          <template #default="{ row }">{{ fmtNum(row.live_stock) }}</template>
        </el-table-column>
        <el-table-column label="净缺口" width="80" align="right">
          <template #default="{ row }">
            <span :style="{ color: row.calc_shortage > 0 ? '#be123c' : '#a1a1aa', fontWeight: row.calc_shortage > 0 ? 600 : 400 }">
              {{ row.calc_shortage }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="最小购买数量" width="140" align="right">
          <template #default="{ row }">
            <template v-if="row.calc_buy_qty > 0">
              <b>{{ row.calc_buy_qty }}</b>
              <span v-if="Number(row.pack_qty || 1) > 1" style="font-size: 11px; color: #71717a; margin-left: 4px;">
                ({{ row.calc_buy_packs }}{{ row.pack_unit || '盘' }})
              </span>
            </template>
            <span v-else style="color: #a1a1aa;">0</span>
          </template>
        </el-table-column>
        <el-table-column label="预计结余" width="85" align="right">
          <template #default="{ row }">
            <span style="color: #71717a;">{{ row.calc_surplus > 0 ? `+${row.calc_surplus}` : '0' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="单价 (¥)" width="100" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.calc_unit_price, 6) }}</template>
        </el-table-column>
      </el-table>

      <div style="display: flex; justify-content: flex-end; gap: 10px; margin-top: 16px;">
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :disabled="!selectedBom" :loading="submitting" @click="submitPlan">
          按最小购买数量生成请购单 (¥{{ fmtMoney(previewSummary.minPurchaseCost, 2) }})
        </el-button>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney, fmtNum } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const loading = ref(false)
const validity = ref('0')
const pagination = reactive({ page: 1, size: 20, total: 0 })
const filters = reactive({ q: '', status: '', dateRange: [] })
const detailVisible = ref(false)
const detailLoading = ref(false)
const detailPlan = ref(null)
const detailItems = ref([])
const bomLoading = ref(false)
const submitting = ref(false)
const plans = ref([])
const bomList = ref([])
const createVisible = ref(false)
const selectedBom = ref(null)

const createForm = reactive({
  bom_id: undefined,
  plan_qty: 100,
  plan_name: '',
  remark: ''
})

function calcMpq(need, pq, moq) {
  if (need <= 0) return { buy: 0, packs: 0, surplus: 0 }
  const p = Math.max(1, Number(pq || 1))
  const m = Math.max(0, Number(moq || 0))
  if (p <= 1) {
    const b = Math.ceil(Math.max(need, m))
    return { buy: b, packs: b, surplus: Math.max(0, b - need) }
  }
  const packs = Math.ceil(Math.max(need, m) / p)
  const b = packs * p
  return { buy: b, packs, surplus: Math.max(0, b - need) }
}

const FEE_ONLY_EXACT = new Set(['人工', '人工费', '贴片', '贴片费', '加工费', '加工制费', '组装', '组装费', '测试', '测试费', '手工费', '制费'])
function isFeeOnlyItem(it) {
  const p = String(it.part_name || '').trim()
  const s = String(it.spec || '').trim()
  return (FEE_ONLY_EXACT.has(p) && !s) || (FEE_ONLY_EXACT.has(s) && !p) || FEE_ONLY_EXACT.has(`${p}${s}`)
}

const previewRows = computed(() => {
  if (!selectedBom.value?.items) return []
  const qty = Math.max(1, Number(createForm.plan_qty || 1))
  return selectedBom.value.items
    .filter((it) => String(it.supply_status || 'NORMAL').toUpperCase() !== 'DNP')
    .map((it) => {
      const uq = Math.max(1, Math.ceil(Number(it.unit_qty || 1)))
      const loss = Math.max(0, Number(it.loss_rate || 0))
      const req = Math.ceil(qty * uq * (1 + loss / 100))
      const up = Number(it.unit_price || 0) > 0 ? Number(it.unit_price) : Number(it.tax_excl_unit_price || 0)
      const stk = Math.max(0, Math.floor(Number(it.live_stock || 0)))
      const feeOnly = isFeeOnlyItem(it)
      const shortage = feeOnly ? 0 : Math.max(0, req - stk)
      const minBuy = feeOnly ? { buy: 0, packs: 0, surplus: 0 } : calcMpq(shortage, it.pack_qty, it.moq)
      return {
        ...it,
        calc_req_qty: req,
        calc_shortage: shortage,
        calc_buy_qty: minBuy.buy,
        calc_buy_packs: minBuy.packs,
        calc_surplus: minBuy.surplus,
        calc_unit_price: up,
        calc_subtotal: req * up
      }
    })
})

const previewSummary = computed(() => {
  const qty = Math.max(1, Number(createForm.plan_qty || 1))
  const totalCost = previewRows.value.reduce((s, r) => s + Number(r.calc_subtotal || 0), 0)
  const minPurchaseCost = previewRows.value.reduce((s, r) => s + r.calc_buy_qty * r.calc_unit_price, 0)
  return { totalCost, minPurchaseCost, unitCost: totalCost / qty }
})

function onSearch() {
  pagination.page = 1
  loadPlans()
}

async function openDetailDrawer(planId) {
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await apiHttp.get(`/erp-bom/production-plans/${planId}`)
    detailPlan.value = res?.plan || res
    detailItems.value = res?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载计划详情失败')
  } finally {
    detailLoading.value = false
  }
}

async function changePlanStatus(planId, status) {
  try {
    await apiHttp.put(`/erp-bom/production-plans/${planId}/status`, { status })
    ElMessage.success('计划状态已更新')
    await loadPlans()
  } catch (e) {
    ElMessage.error(e.message || '更新状态失败')
  }
}

async function loadPlans() {
  loading.value = true
  try {
    const [pRes, bRes] = await Promise.all([
      apiHttp.get('/erp-bom/production-plans', {
        params: {
          page: pagination.page,
          page_size: pagination.size,
          q: filters.q || '',
          status: filters.status || '',
          date_from: filters.dateRange?.[0] || '',
          date_to: filters.dateRange?.[1] || '',
          is_valid: validity.value
        }
      }),
      apiHttp.get('/erp-bom')
    ])
    plans.value = pRes?.items || []
    pagination.total = Number(pRes?.total || plans.value.length)
    bomList.value = bRes?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载生产计划失败')
  } finally {
    loading.value = false
  }
}

function openCreateDrawer() {
  createForm.bom_id = bomList.value[0]?.id ? Number(bomList.value[0].id) : undefined
  createForm.plan_qty = 100
  createForm.plan_name = ''
  createForm.remark = ''
  createVisible.value = true
  if (createForm.bom_id) onSelectBom(createForm.bom_id)
}

async function onSelectBom(bomId) {
  if (!bomId) {
    selectedBom.value = null
    return
  }
  bomLoading.value = true
  try {
    selectedBom.value = await apiHttp.get(`/erp-bom/${bomId}`)
  } catch (e) {
    ElMessage.error(e.message || '加载 BOM 详情失败')
  } finally {
    bomLoading.value = false
  }
}

async function submitPlan() {
  if (!createForm.bom_id) return ElMessage.warning('请选择 BOM')
  submitting.value = true
  try {
    const res = await apiHttp.post('/erp-bom/production-plans', {
      bom_id: createForm.bom_id,
      plan_qty: createForm.plan_qty,
      plan_name: createForm.plan_name || undefined,
      notes: createForm.remark || '',
      auto_generate_purchase: true
    })
    ElMessage.success(`已创建生产计划 ${res?.plan_no || ''}${res?.apply_bill_no ? `，并生成请购单 ${res.apply_bill_no}` : ''}`)
    createVisible.value = false
    await loadPlans()
  } catch (e) {
    ElMessage.error(e.message || '创建生产计划失败')
  } finally {
    submitting.value = false
  }
}

async function invalidatePlan(id) {
  try {
    await apiHttp.delete(`/erp-bom/production-plans/${id}`)
    ElMessage.success('生产计划已置为失效')
    await loadPlans()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(loadPlans)
</script>

<style scoped>
.plan-form-bar {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.plan-form-bar .field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.plan-form-bar label {
  font-size: 11px;
  color: #71717a;
}

.summary-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}

.sum-box {
  padding: 10px 14px;
  background: #fafafa;
  border: 1px solid #ececee;
  border-radius: 8px;
}

.sum-lbl {
  font-size: 11px;
  color: #71717a;
}

.sum-val {
  font-size: 16px;
  font-weight: 600;
  color: #18181b;
  margin-top: 2px;
}
</style>
