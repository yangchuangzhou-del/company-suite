<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">请购单</h2>
        <p class="page-subtitle">生产计划整包请购汇总、明细查看与审核自动转采购订单</p>
      </div>
      <div class="filter-right">
        <el-input v-model="q" placeholder="搜索请购单号" clearable style="width: 200px;" @keyup.enter="loadList" @clear="loadList" />
        <el-button @click="loadList">刷新</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="list" v-loading="loading" empty-text="暂无请购单">
        <el-table-column prop="number" label="请购单号" width="175">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="materialsList" label="请购物料摘要" min-width="220" show-overflow-tooltip />
        <el-table-column label="审核状态" width="100" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="String(row.status) === '1' || String(row.status) === '2' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />
              {{ statusText(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="180" show-overflow-tooltip />
        <el-table-column prop="operTimeStr" label="创建时间" width="155" />
        <el-table-column label="操作" width="150" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <el-popconfirm v-if="String(row.status) === '0'" title="审核通过后将自动按物料拆分为独立采购订单，确认审核吗？" @confirm="auditRow(row, '1')">
              <template #reference>
                <el-button link>审核通过</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="detailVisible" :title="activeHead ? `请购单明细 — ${activeHead.number}` : '请购单明细'" size="68%">
      <div v-loading="detailLoading">
        <el-table :data="detailItems" size="small" empty-text="暂无明细">
          <el-table-column prop="barCode" label="条码" width="130">
            <template #default="{ row }"><span class="mono-code">{{ row.barCode || '-' }}</span></template>
          </el-table-column>
          <el-table-column prop="name" label="物料名称" min-width="140" show-overflow-tooltip />
          <el-table-column prop="standard" label="规格" min-width="130" show-overflow-tooltip />
          <el-table-column prop="unit" label="单位" width="60" align="center" />
          <el-table-column prop="operNumber" label="请购数量" width="90" align="right" />
          <el-table-column label="单价" width="95" align="right">
            <template #default="{ row }">¥{{ fmtMoney(row.unitPrice, 4) }}</template>
          </el-table-column>
          <el-table-column prop="remark" label="整包核算备注" min-width="180" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney } from '@/api/http'

const loading = ref(false)
const list = ref([])
const q = ref('')

const detailVisible = ref(false)
const detailLoading = ref(false)
const activeHead = ref(null)
const detailItems = ref([])

function statusText(s) {
  return { '0': '未审核', '1': '已审核', '2': '已转采购', '4': '审核不通过' }[String(s)] || String(s || '-')
}

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/orders/purchase-apply/list', {
      params: { currentPage: 1, pageSize: 50, search: JSON.stringify({ number: q.value || undefined }) }
    })
    list.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载请购单失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeHead.value = row
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/orders/purchase-apply/items', { params: { headerId: row.id } })
    detailItems.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

async function auditRow(row, status) {
  try {
    const res = await apiHttp.post('/erp-v2/orders/purchase-apply/audit', { ids: String(row.id), status })
    if (res?.code === 200 || res?.ok) {
      ElMessage.success('请购单审核完成')
      await loadList()
    } else {
      ElMessage.warning(res?.data?.message || res?.message || '审核失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '审核异常')
  }
}

onMounted(loadList)
</script>
