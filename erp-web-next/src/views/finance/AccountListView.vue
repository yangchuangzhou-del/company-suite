<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">资金账户与流水</h2>
        <p class="page-subtitle">实时查看企业各银行/收款账户余额与资金明细流水</p>
      </div>
      <el-button @click="loadList">刷新</el-button>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无资金账户">
        <el-table-column prop="name" label="账户名称" min-width="160">
          <template #default="{ row }"><span style="font-weight: 600;">{{ row.name }}</span></template>
        </el-table-column>
        <el-table-column prop="serialNo" label="账号编号" width="160">
          <template #default="{ row }"><span class="mono-code">{{ row.serialNo || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="期初余额" width="130" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.initialAmount, 2) }}</template>
        </el-table-column>
        <el-table-column label="当前余额" width="140" align="right">
          <template #default="{ row }"><b>¥{{ fmtMoney(row.currentAmount, 2) }}</b></template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'info'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100" align="center">
          <template #default="{ row }">
            <el-button link @click="openFlow(row)">查看流水</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="flowVisible" :title="activeAccount ? `账户流水 — ${activeAccount.name}` : '账户流水'" size="65%">
      <el-table :data="flowRows" v-loading="flowLoading" size="small" empty-text="暂无资金流水">
        <el-table-column prop="number" label="单据编号" width="175">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="type" label="业务类型" width="110" />
        <el-table-column prop="supplierName" label="往来单位" min-width="130" show-overflow-tooltip />
        <el-table-column label="变动金额" width="120" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.changeAmount, 2) }}</template>
        </el-table-column>
        <el-table-column label="结余" width="120" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.balance, 2) }}</template>
        </el-table-column>
        <el-table-column prop="operTime" label="发生时间" width="155" />
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney } from '@/api/http'

const loading = ref(false)
const rows = ref([])
const flowVisible = ref(false)
const flowLoading = ref(false)
const activeAccount = ref(null)
const flowRows = ref([])

async function loadList() {
  loading.value = true
  try {
    const res = await erpHttp.get('/account/list', { params: { currentPage: 1, pageSize: 50, search: '{}' } })
    rows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载账户失败')
  } finally {
    loading.value = false
  }
}

async function openFlow(row) {
  activeAccount.value = row
  flowVisible.value = true
  flowLoading.value = true
  try {
    const res = await erpHttp.get('/account/findAccountInOutList', {
      params: { currentPage: 1, pageSize: 50, accountId: row.id, initialAmount: row.initialAmount || 0 }
    })
    flowRows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载流水失败')
  } finally {
    flowLoading.value = false
  }
}

onMounted(loadList)
</script>
