<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">资金账户与全量流水</h2>
        <p class="page-subtitle">实时资金总览、账户管理、内部转账与全量资金变动流水追溯</p>
      </div>
      <div class="filter-right">
        <ValiditySelect v-model="validity" @change="loadAll" />
        <el-button @click="openInflowModal">外部转入</el-button>
        <el-button @click="openTransferModal">账户转账</el-button>
        <el-button @click="loadAll">刷新</el-button>
        <el-button type="primary" @click="openModal(null)">+ 新增账户</el-button>
      </div>
    </div>

    <!-- 4 KPI Cards (Monochrome) -->
    <div class="kpi-grid" style="margin-bottom: 14px;">
      <div class="kpi-card">
        <div class="kpi-label">总资金实时余额（启用账户）</div>
        <div class="kpi-value tabular-nums">¥{{ fmtMoney(overview.total_balance || 0, 2) }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">本月资金流入 / 流出</div>
        <div class="kpi-value tabular-nums" style="font-size: 16px;">
          +¥{{ fmtMoney(overview.month_in || 0, 2) }} / -¥{{ fmtMoney(overview.month_out || 0, 2) }}
        </div>
        <div style="font-size: 12px; color: #71717a; margin-top: 4px;">
          净现金流 ¥{{ fmtMoney((overview.month_in || 0) - (overview.month_out || 0), 2) }}
        </div>
      </div>
      <div class="kpi-card" style="cursor: pointer;" @click="$router.push('/finance/money-in')">
        <div class="kpi-label">客户待收应收账款 →</div>
        <div class="kpi-value tabular-nums">¥{{ fmtMoney(overview.total_receivable || 0, 2) }}</div>
      </div>
      <div class="kpi-card" style="cursor: pointer;" @click="$router.push('/finance/money-out')">
        <div class="kpi-label">供应商待付应付账款 →</div>
        <div class="kpi-value tabular-nums">¥{{ fmtMoney(overview.total_payable || 0, 2) }}</div>
      </div>
    </div>

    <!-- 账户列表 -->
    <div class="surface-card" style="margin-bottom: 14px;">
      <el-table :data="accounts" v-loading="loading" empty-text="暂无资金账户">
        <el-table-column prop="name" label="账户名称" min-width="155">
          <template #default="{ row }">
            <span style="font-weight: 600;">{{ row.name }}</span>
            <span v-if="row.is_default || row.isDefault" class="mono-tag" style="margin-left: 6px;">默认</span>
          </template>
        </el-table-column>
        <el-table-column prop="serial_no" label="编号 / 卡号" width="150">
          <template #default="{ row }"><span class="mono-code">{{ row.serial_no || row.serialNo || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="期初金额" width="138" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.initial_amount ?? row.initialAmount ?? 0, 2) }}</span></template>
        </el-table-column>
        <el-table-column label="当前余额" width="125" align="right">
          <template #default="{ row }"><span class="tabular-nums" style="font-weight: 600;">¥{{ fmtMoney(row.current_balance ?? row.current_amount ?? row.currentAmount ?? 0, 2) }}</span></template>
        </el-table-column>
        <el-table-column label="本月流入 / 流出" width="175" align="right">
          <template #default="{ row }">
            <span class="tabular-nums" style="font-size: 12px; color: #52525b;">
              +{{ fmtMoney(row.month_in || 0, 2) }} / -{{ fmtMoney(row.month_out || 0, 2) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill"><span class="status-dot" :class="row.enabled !== false ? 'ok' : 'warn'" />{{ row.enabled !== false ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="235" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="filterByAccount(row.id)">只看流水</el-button>
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-button v-if="!(row.is_default || row.isDefault)" link @click="setDefault(row)">设为默认</el-button>
              <el-popconfirm title="确认将该资金账户置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 全量实时资金流水 -->
    <div class="surface-card">
      <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px;">
        <div style="font-weight: 600; font-size: 14px;">
          全量实时资金流水
          <span style="font-weight: 400; font-size: 12px; color: #71717a; margin-left: 10px;">
            共 {{ ledger.total }} 笔 · 流入 +¥{{ fmtMoney(ledger.total_in || 0, 2) }} · 流出 -¥{{ fmtMoney(ledger.total_out || 0, 2) }}
          </span>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap;">
          <el-select v-model="ledgerQuery.account_id" placeholder="全部账户" clearable style="width: 145px;" @change="loadLedger">
            <el-option v-for="a in accounts" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
          <el-select v-model="ledgerQuery.direction" placeholder="资金方向" clearable style="width: 115px;" @change="loadLedger">
            <el-option label="全部方向" value="" />
            <el-option label="仅流入 (+)" value="IN" />
            <el-option label="仅流出 (-)" value="OUT" />
          </el-select>
          <el-input v-model="ledgerQuery.q" placeholder="搜单号 / 业务类型 / 往来单位 / 备注" clearable style="width: 230px;" @keyup.enter="loadLedger" @clear="loadLedger" />
          <el-button @click="resetLedger">重置</el-button>
        </div>
      </div>

      <el-table :data="ledger.items" v-loading="ledgerLoading" size="small" empty-text="暂无资金流水">
        <el-table-column prop="biz_time" label="发生时间" width="152" />
        <el-table-column prop="account_name" label="资金账户" width="125" />
        <el-table-column prop="biz_type" label="业务类型" width="115">
          <template #default="{ row }"><span class="mono-tag">{{ row.biz_type }}</span></template>
        </el-table-column>
        <el-table-column prop="bill_no" label="关联单号" width="160">
          <template #default="{ row }"><span class="mono-code">{{ row.bill_no || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="partner_name" label="往来单位" width="135" show-overflow-tooltip />
        <el-table-column label="金额变动" width="120" align="right">
          <template #default="{ row }">
            <span class="tabular-nums" :style="{ fontWeight: 600, color: Number(row.amount || 0) >= 0 ? '#18181b' : '#71717a' }">
              {{ Number(row.amount || 0) >= 0 ? '+' : '' }}¥{{ fmtMoney(row.amount || 0, 2) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="160" show-overflow-tooltip />
      </el-table>
    </div>

    <!-- 新增 / 编辑账户 -->
    <el-dialog v-model="modalVisible" :title="form.id ? '编辑账户' : '新增账户'" width="480px">
      <el-form label-width="90px">
        <el-form-item label="账户名称" required><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="编号/卡号"><el-input v-model="form.serialNo" /></el-form-item>
        <el-form-item label="期初金额">
          <div style="width: 100%;">
            <el-input-number
              v-model="form.initialAmount"
              :precision="6"
              :controls="false"
              :disabled="Boolean(form.id && form.initialLocked)"
              style="width: 100%;"
            />
            <div v-if="form.id && form.initialLocked" style="font-size: 11px; color: #71717a; margin-top: 4px; line-height: 1.4;">
              该账户已产生资金流水，期初金额已永久锁定；如需调账请通过「费用与其它收支」录单。
            </div>
          </div>
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="modalVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>

    <!-- 账户内部转账弹窗 -->
    <el-dialog v-model="transferVisible" title="账户内部转账" width="460px">
      <el-form label-width="90px">
        <el-form-item label="转出账户" required>
          <el-select v-model="transferForm.from_account_id" style="width: 100%;">
            <el-option v-for="a in accounts" :key="a.id" :label="`${a.name} (¥${fmtMoney(a.current_balance ?? a.current_amount ?? a.currentAmount ?? 0, 2)})`" :value="a.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="转入账户" required>
          <el-select v-model="transferForm.to_account_id" style="width: 100%;">
            <el-option v-for="a in accounts" :key="a.id" :label="`${a.name} (¥${fmtMoney(a.current_balance ?? a.current_amount ?? a.currentAmount ?? 0, 2)})`" :value="a.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="转账金额" required>
          <el-input-number v-model="transferForm.amount" :min="0.000001" :precision="6" :controls="false" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="转账备注"><el-input v-model="transferForm.remark" placeholder="选填" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="transferVisible = false">取消</el-button>
        <el-button type="primary" :loading="transferSaving" @click="submitTransfer">确认转账</el-button>
      </template>
    </el-dialog>

    <!-- 外部资金转入弹窗 -->
    <el-dialog v-model="inflowVisible" title="外部资金转入账户" width="480px">
      <el-form label-width="102px">
        <el-form-item label="转入账户" required>
          <el-select v-model="inflowForm.account_id" filterable placeholder="请选择收款账户" style="width: 100%;">
            <el-option
              v-for="a in accounts"
              :key="a.id"
              :label="`${a.name} (¥${fmtMoney(a.current_balance ?? a.current_amount ?? a.currentAmount ?? 0, 2)})`"
              :value="a.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="转入类型">
          <el-select v-model="inflowForm.inflow_type" filterable allow-create default-first-option style="width: 100%;">
            <el-option v-for="t in inflowTypes" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="打款方 / 来源">
          <el-input v-model="inflowForm.source_party" placeholder="如：股东注资 / XX公司对公账户 / 银行利息" />
        </el-form-item>
        <el-form-item label="转入金额 (¥)" required>
          <el-input-number v-model="inflowForm.amount" :min="0.000001" :precision="6" :controls="false" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="备注 / 流水号">
          <el-input v-model="inflowForm.remark" type="textarea" :rows="2" placeholder="选填，如银行回单号或用途说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="inflowVisible = false">取消</el-button>
        <el-button type="primary" :loading="inflowSaving" @click="submitInflow">确认转入</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, apiHttp, fmtSmartMoney as fmtMoney } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'

const loading = ref(false)
const ledgerLoading = ref(false)
const saving = ref(false)
const transferSaving = ref(false)
const validity = ref('0')

const overview = reactive({ total_balance: 0, month_in: 0, month_out: 0, total_receivable: 0, total_payable: 0 })
const accounts = ref([])
const ledger = reactive({ items: [], total: 0, total_in: 0, total_out: 0 })
const ledgerQuery = reactive({ account_id: undefined, direction: '', q: '' })

const modalVisible = ref(false)
const form = reactive({ id: null, name: '', serialNo: '', initialAmount: 0, remark: '', initialLocked: false })

const transferVisible = ref(false)
const transferForm = reactive({ from_account_id: undefined, to_account_id: undefined, amount: 0, remark: '' })

const inflowVisible = ref(false)
const inflowSaving = ref(false)
const inflowTypes = ['外部转账', '股东注资', '贷款融资', '退税补贴', '银行利息', '其它转入']
const inflowForm = reactive({ account_id: undefined, inflow_type: '外部转账', source_party: '', amount: 0, remark: '' })

async function loadAccounts() {
  loading.value = true
  try {
    if (validity.value === '0') {
      const ov = await apiHttp.get('/erp-v2/finance/overview')
      const k = ov?.kpis || ov || {}
      overview.total_balance = Number(k.total_balance || 0)
      overview.month_in = Number(k.month_in || 0)
      overview.month_out = Number(k.month_out || 0)
      overview.total_receivable = Number(k.total_receivable || 0)
      overview.total_payable = Number(k.total_payable || 0)
      accounts.value = ov?.accounts || []
    } else {
      const res = await fetchLegacyList('account', { currentPage: 1, pageSize: 100, search: '{}' }, validity.value)
      accounts.value = res?.rows || []
    }
  } catch (e) {
    ElMessage.error(e.message || '加载资金账户失败')
  } finally {
    loading.value = false
  }
}

async function loadLedger() {
  ledgerLoading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/finance/ledger', {
      params: {
        account_id: ledgerQuery.account_id || undefined,
        direction: ledgerQuery.direction || '',
        q: ledgerQuery.q || '',
        limit: 100
      }
    })
    const sum = res?.summary || res || {}
    ledger.items = res?.items || []
    ledger.total = Number(sum.count ?? res?.total ?? ledger.items.length)
    ledger.total_in = Number(sum.total_in || 0)
    ledger.total_out = Number(sum.total_out || 0)
  } catch (e) {
    ElMessage.error(e.message || '加载资金流水失败')
  } finally {
    ledgerLoading.value = false
  }
}

function loadAll() {
  loadAccounts()
  loadLedger()
}

function filterByAccount(id) {
  ledgerQuery.account_id = id
  loadLedger()
}

function resetLedger() {
  Object.assign(ledgerQuery, { account_id: undefined, direction: '', q: '' })
  loadLedger()
}

function openModal(row) {
  Object.assign(form, {
    id: row?.id || null,
    name: row?.name || '',
    serialNo: row?.serial_no || row?.serialNo || '',
    initialAmount: Number(row?.initial_amount ?? row?.initialAmount ?? 0),
    remark: row?.remark || '',
    initialLocked: Boolean(row?.has_transactions)
  })
  modalVisible.value = true
}

async function submitForm() {
  if (!form.name.trim()) return ElMessage.warning('请输入账户名称')
  saving.value = true
  try {
    const payload = {
      name: form.name.trim(),
      serialNo: form.serialNo,
      initialAmount: form.initialAmount,
      remark: form.remark
    }
    if (form.id) await apiHttp.put(`/erp-v2/finance/accounts/${form.id}`, payload)
    else await apiHttp.post('/erp-v2/finance/accounts', payload)
    ElMessage.success(form.id ? '账户已更新' : '账户已新增')
    modalVisible.value = false
    await loadAll()
  } catch (e) {
    ElMessage.error(e.message || '保存账户失败')
  } finally {
    saving.value = false
  }
}

async function setDefault(row) {
  try {
    await erpHttp.post('/account/updateIsDefault', { id: row.id })
    ElMessage.success('已设为默认账户')
    await loadAccounts()
  } catch (e) {
    ElMessage.error(e.message || '设置失败')
  }
}

async function invalidateRow(row) {
  try {
    await erpHttp.delete('/account/delete', { params: { id: row.id } })
    ElMessage.success('账户已置为失效')
    await loadAll()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

function openTransferModal() {
  Object.assign(transferForm, { from_account_id: accounts.value[0]?.id, to_account_id: accounts.value[1]?.id, amount: 0, remark: '' })
  transferVisible.value = true
}

async function submitTransfer() {
  if (!transferForm.from_account_id || !transferForm.to_account_id) return ElMessage.warning('请选择转出与转入账户')
  if (transferForm.from_account_id === transferForm.to_account_id) return ElMessage.warning('转出和转入账户不能相同')
  if (Number(transferForm.amount || 0) <= 0) return ElMessage.warning('转账金额必须大于 0')
  transferSaving.value = true
  try {
    await apiHttp.post('/erp-v2/finance/transfer', { ...transferForm })
    ElMessage.success('内部转账成功')
    transferVisible.value = false
    await loadAll()
  } catch (e) {
    ElMessage.error(e.message || '转账失败')
  } finally {
    transferSaving.value = false
  }
}

function openInflowModal() {
  const defAcc = accounts.value.find((a) => a.is_default || a.isDefault) || accounts.value[0]
  Object.assign(inflowForm, {
    account_id: defAcc?.id,
    inflow_type: '外部转账',
    source_party: '',
    amount: 0,
    remark: ''
  })
  inflowVisible.value = true
}

async function submitInflow() {
  if (!inflowForm.account_id) return ElMessage.warning('请选择转入账户')
  if (Number(inflowForm.amount || 0) <= 0) return ElMessage.warning('转入金额必须大于 0')
  inflowSaving.value = true
  try {
    const res = await apiHttp.post('/erp-v2/finance/external-inflow', { ...inflowForm })
    ElMessage.success(`外部资金已转入（单号 ${res?.bill_no || ''}）`)
    inflowVisible.value = false
    await loadAll()
  } catch (e) {
    ElMessage.error(e.message || '外部转入失败')
  } finally {
    inflowSaving.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.kpi-card {
  background: #ffffff;
  border: 1px solid #e4e4e7;
  border-radius: 10px;
  padding: 14px 16px;
}
.kpi-label {
  font-size: 12px;
  color: #71717a;
  margin-bottom: 6px;
}
.kpi-value {
  font-size: 20px;
  font-weight: 600;
  color: #18181b;
}
@media (max-width: 960px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
