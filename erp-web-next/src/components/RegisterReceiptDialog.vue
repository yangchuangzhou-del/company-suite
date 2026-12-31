<template>
  <el-dialog
    :model-value="modelValue"
    title="登记客户回款（推送财务核账）"
    width="500px"
    append-to-body
    @close="closeDialog"
  >
    <el-form label-width="102px">
      <el-form-item label="关联单号">
        <span class="mono-code" style="font-weight: 600;">{{ targetNo || '-' }}</span>
      </el-form-item>
      <el-form-item label="客户">
        <span>{{ customerName || '-' }}</span>
      </el-form-item>
      <el-form-item label="当前待收欠款">
        <span class="mono-code" style="font-weight: 700;">¥{{ fmtMoney(remainAmount || 0, 6) }}</span>
      </el-form-item>
      <el-form-item label="本次回款 (¥)" required>
        <el-input-number v-model="form.amount" :min="0.000001" :precision="6" :controls="false" style="width: 100%;" />
      </el-form-item>
      <el-form-item label="收款账户" required>
        <el-select v-model="form.account_id" filterable placeholder="请选择收款资金账户" style="width: 100%;">
          <el-option v-for="a in accounts" :key="a.id" :label="a.name" :value="a.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="水单 / 备注">
        <el-input v-model="form.remark" type="textarea" :rows="2" placeholder="如：微信转账尾款 / 对公回单号..." />
      </el-form-item>
      <div style="font-size: 12px; color: #71717a; padding: 8px 10px; background: #fafafa; border: 1px solid #e4e4e7; border-radius: 6px;">
        提交后将生成「待财务核账」收款凭证并推送至「财务管理 → 应收与客户收款」，由财务确认到账并审核入账（财务入账严格内聚在财务管理）。
      </div>
    </el-form>
    <template #footer>
      <el-button @click="closeDialog">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submit">提交待财务核账</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, reactive, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney, roundDec } from '@/api/http'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  billId: { type: [Number, String], default: null },
  saleOrderNo: { type: String, default: '' },
  targetNo: { type: String, default: '' },
  customerId: { type: [Number, String], default: null },
  customerName: { type: String, default: '' },
  remainAmount: { type: Number, default: 0 }
})

const emit = defineEmits(['update:modelValue', 'saved'])
const saving = ref(false)
const accounts = ref([])

const form = reactive({
  amount: 0,
  account_id: undefined,
  remark: ''
})

function closeDialog() {
  emit('update:modelValue', false)
}

async function loadAccounts() {
  if (accounts.value.length) return
  try {
    const r = await apiHttp.get('/erp-v2/finance/overview')
    accounts.value = r?.accounts || []
  } catch {
    accounts.value = []
  }
}

watch(
  () => props.modelValue,
  async (val) => {
    if (val) {
      await loadAccounts()
      const def = accounts.value.find((a) => a.is_default) || accounts.value[0]
      form.amount = roundDec(Math.max(0, Number(props.remainAmount || 0)), 6)
      form.account_id = def?.id
      form.remark = ''
    }
  }
)

async function submit() {
  if (!Number(form.amount) || Number(form.amount) <= 0) return ElMessage.warning('请输入大于 0 的回款金额')
  if (!form.account_id) return ElMessage.warning('请选择收款账户')
  saving.value = true
  try {
    const res = await apiHttp.post('/erp-v2/sales/register-receipt', {
      bill_id: props.billId || undefined,
      sale_order_no: props.saleOrderNo || '',
      customer_id: props.customerId || undefined,
      account_id: form.account_id,
      amount: roundDec(form.amount, 6),
      remark: form.remark.trim()
    })
    ElMessage.success(res?.message || '回款已登记')
    closeDialog()
    emit('saved')
  } catch (e) {
    ElMessage.error(e.message || '登记回款失败')
  } finally {
    saving.value = false
  }
}
</script>
