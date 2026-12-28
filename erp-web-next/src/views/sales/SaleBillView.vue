<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ isBack ? '销售退货' : '销售出库' }}</h2>
        <p class="page-subtitle">{{ isBack ? '客户退货验收与退款核算（金额统一保留 2 位小数）' : '销售发货出库与实收尾款结转（金额统一保留 2 位小数）' }}</p>
      </div>
      <el-button @click="loadList">刷新</el-button>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无单据">
        <el-table-column prop="number" label="单号" width="180">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="organName" label="客户" min-width="120" />
        <el-table-column prop="materialsList" label="商品信息" min-width="220" show-overflow-tooltip />
        <el-table-column label="单据金额" width="110" align="right">
          <template #default="{ row }">¥{{ fmtMoney(Math.abs(Number(row.totalPrice || 0)), 2) }}</template>
        </el-table-column>
        <el-table-column label="本次收/退款" width="110" align="right">
          <template #default="{ row }">¥{{ fmtMoney(Math.abs(Number(row.changeAmount || 0)), 2) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="95" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="String(row.status) === '1' ? 'ok' : 'warn'" />
              {{ String(row.status) === '1' ? '已审核' : '未审核' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="operTimeStr" label="日期" width="155" />
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney } from '@/api/http'

const props = defineProps({
  mode: { type: String, required: true }
})

const isBack = computed(() => props.mode === 'SALE_BACK')
const loading = ref(false)
const rows = ref([])

async function loadList() {
  loading.value = true
  try {
    const res = await erpHttp.get('/depotHead/list', {
      params: {
        currentPage: 1,
        pageSize: 30,
        search: JSON.stringify(isBack.value ? { type: '入库', subType: '销售退货' } : { type: '出库', subType: '销售' })
      }
    })
    rows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

watch(() => props.mode, loadList)
onMounted(loadList)
</script>
