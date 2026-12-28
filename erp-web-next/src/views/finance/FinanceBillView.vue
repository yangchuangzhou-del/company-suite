<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ meta.title }}</h2>
        <p class="page-subtitle">{{ meta.subtitle }}</p>
      </div>
      <div class="filter-right">
        <el-input v-model="billNo" placeholder="搜索财务单号" clearable style="width: 190px;" @keyup.enter="loadList" @clear="loadList" />
        <el-button @click="loadList">刷新</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无财务单据">
        <el-table-column prop="billNo" label="单据编号" width="180">
          <template #default="{ row }"><span class="mono-code">{{ row.billNo }}</span></template>
        </el-table-column>
        <el-table-column prop="organName" label="往来单位" min-width="140" show-overflow-tooltip />
        <el-table-column prop="accountName" label="结算账户" width="130" />
        <el-table-column label="合计金额" width="120" align="right">
          <template #default="{ row }"><b>¥{{ fmtMoney(row.totalPrice, 2) }}</b></template>
        </el-table-column>
        <el-table-column label="实收/实付" width="120" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.changeAmount, 2) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="95" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="String(row.status) === '1' ? 'ok' : 'warn'" />
              {{ String(row.status) === '1' ? '已审核' : '未审核' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="billTimeStr" label="单据日期" width="155" />
        <el-table-column prop="remark" label="备注" min-width="150" show-overflow-tooltip />
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney } from '@/api/http'

const props = defineProps({ mode: { type: String, required: true } })

const META = {
  MONEY_IN: { title: '应收与客户收款', subtitle: '客户应收核销与收款单据记录', type: '收款' },
  MONEY_OUT: { title: '应付与供应商付款', subtitle: '供应商应付核销与付款单据记录', type: '付款' },
  ITEM_OUT: { title: '费用与其它收支', subtitle: '日常费用支出与非主营业务收支记录', type: '支出' }
}

const meta = computed(() => META[props.mode] || META.MONEY_IN)
const loading = ref(false)
const rows = ref([])
const billNo = ref('')

async function loadList() {
  loading.value = true
  try {
    const res = await erpHttp.get('/accountHead/list', {
      params: {
        currentPage: 1,
        pageSize: 30,
        search: JSON.stringify({ type: meta.value.type, billNo: billNo.value || undefined })
      }
    })
    rows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载财务单据失败')
  } finally {
    loading.value = false
  }
}

watch(() => props.mode, loadList)
onMounted(loadList)
</script>
