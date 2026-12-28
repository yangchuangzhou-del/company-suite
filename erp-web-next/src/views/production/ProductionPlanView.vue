<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">生产计划</h2>
        <p class="page-subtitle">选择 BOM 与套数，自动按实时库存与供应商最小包装（MPQ）核算净缺口并生成请购单</p>
      </div>
      <div class="filter-right">
        <el-button @click="loadPlans">刷新</el-button>
        <el-button type="primary" @click="openCreateDrawer">新增生产计划</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="plans" v-loading="loading" empty-text="暂无生产计划">
        <el-table-column prop="plan_no" label="计划单号" width="160">
          <template #default="{ row }"><span class="mono-code">{{ row.plan_no }}</span></template>
        </el-table-column>
        <el-table-column prop="plan_name" label="计划名称" min-width="180" show-overflow-tooltip />
        <el-table-column prop="bom_name" label="关联 BOM" min-width="130" show-overflow-tooltip />
        <el-table-column label="计划套数" width="95" align="right">
          <template #default="{ row }">{{ fmtNum(row.plan_qty) }} 套</template>
        </el-table-column>
        <el-table-column label="预估料费" width="120" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.total_cost, 2) }}</template>
        </el-table-column>
        <el-table-column prop="apply_bill_no" label="关联请购单" width="165">
          <template #default="{ row }">
            <span class="mono-code">{{ row.apply_bill_no || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="create_time" label="创建时间" width="160" />
      </el-table>
    </div>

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
          <div class="sum-lbl">净缺口整包请购金额</div>
          <div class="sum-val num">¥{{ fmtMoney(previewSummary.netPurchaseCost, 2) }}</div>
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
        <el-table-column label="建议整包请购" width="135" align="right">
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
        <el-button :disabled="!selectedBom" :loading="submitting" @click="submitPlan('FULL_REQ')">
          按所需总量整包请购 (¥{{ fmtMoney(previewSummary.fullBuyCost, 2) }})
        </el-button>
        <el-button type="primary" :disabled="!selectedBom" :loading="submitting" @click="submitPlan('NET_SHORTAGE')">
          按净缺口整包生成请购单 (¥{{ fmtMoney(previewSummary.netPurchaseCost, 2) }})
        </el-button>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney, fmtNum } from '@/api/http'

const loading = ref(false)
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
      const shortage = Math.max(0, req - stk)
      const isExcl = String(it.item_scope || 'SHARED').toUpperCase() === 'EXCLUSIVE'
      const netMpq = isExcl ? { buy: 0, packs: 0, surplus: 0 } : calcMpq(shortage, it.pack_qty, it.moq)
      const fullMpq = isExcl ? { buy: 0, packs: 0, surplus: 0 } : calcMpq(req, it.pack_qty, it.moq)
      return {
        ...it,
        calc_req_qty: req,
        calc_shortage: isExcl ? 0 : shortage,
        calc_buy_qty: netMpq.buy,
        calc_buy_packs: netMpq.packs,
        calc_surplus: netMpq.surplus,
        calc_full_buy_qty: fullMpq.buy,
        calc_unit_price: up,
        calc_subtotal: req * up
      }
    })
})

const previewSummary = computed(() => {
  const qty = Math.max(1, Number(createForm.plan_qty || 1))
  const totalCost = previewRows.value.reduce((s, r) => s + Number(r.calc_subtotal || 0), 0)
  const netPurchaseCost = previewRows.value.reduce((s, r) => s + r.calc_buy_qty * r.calc_unit_price, 0)
  const fullBuyCost = previewRows.value.reduce((s, r) => s + r.calc_full_buy_qty * r.calc_unit_price, 0)
  return { totalCost, netPurchaseCost, fullBuyCost, unitCost: totalCost / qty }
})

async function loadPlans() {
  loading.value = true
  try {
    const [pRes, bRes] = await Promise.all([
      apiHttp.get('/erp-bom/production-plans', { params: { page: 1, page_size: 50 } }),
      apiHttp.get('/erp-bom')
    ])
    plans.value = pRes?.items || []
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

async function submitPlan(applyMode) {
  if (!createForm.bom_id) return ElMessage.warning('请选择 BOM')
  submitting.value = true
  try {
    const res = await apiHttp.post('/erp-bom/production-plans', {
      bom_id: createForm.bom_id,
      plan_qty: createForm.plan_qty,
      plan_name: createForm.plan_name || undefined,
      remark: createForm.remark || '',
      auto_create_apply: true,
      apply_mode: applyMode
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
