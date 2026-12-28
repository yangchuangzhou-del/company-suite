<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">采购退货</h2>
        <p class="page-subtitle">已入库采购退回与退款记录</p>
      </div>
      <el-button @click="loadList">刷新</el-button>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无采购退货单">
        <el-table-column prop="number" label="退货单号" width="175">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="organName" label="供应商" min-width="130" />
        <el-table-column prop="materialsList" label="退货商品" min-width="220" show-overflow-tooltip />
        <el-table-column label="退货金额" width="110" align="right">
          <template #default="{ row }">¥{{ fmtMoney(Math.abs(Number(row.totalPrice || 0)), 2) }}</template>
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
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney } from '@/api/http'

const loading = ref(false)
const rows = ref([])

async function loadList() {
  loading.value = true
  try {
    const res = await erpHttp.get('/depotHead/list', {
      params: { currentPage: 1, pageSize: 30, search: JSON.stringify({ type: '出库', subType: '采购退货' }) }
    })
    rows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(loadList)
</script>
