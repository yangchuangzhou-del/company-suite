<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">销售订单</h2>
        <p class="page-subtitle">客户销售订单、预收定金核验与审批跟踪</p>
      </div>
      <div class="filter-right">
        <el-input v-model="q" placeholder="搜索销售单号" clearable style="width: 200px;" @keyup.enter="loadList" @clear="loadList" />
        <el-button @click="loadList">刷新</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无销售订单">
        <el-table-column prop="number" label="销售单号" width="175">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="organName" label="客户" min-width="125" />
        <el-table-column prop="materialsList" label="商品摘要" min-width="200" show-overflow-tooltip />
        <el-table-column label="订单金额" width="110" align="right">
          <template #default="{ row }">¥{{ fmtMoney(Math.abs(Number(row.totalPrice || 0)), 2) }}</template>
        </el-table-column>
        <el-table-column label="预收定金" width="105" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.deposit || 0, 2) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="95" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="String(row.status) === '1' || String(row.status) === '2' ? 'ok' : 'warn'" />
              {{ { '0': '未审核', '1': '已审核', '2': '已完成', '3': '部分出库' }[String(row.status)] || row.status }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="operTimeStr" label="创建时间" width="152" />
        <el-table-column label="操作" width="145" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <el-popconfirm v-if="String(row.status) === '0'" title="确认审核通过该销售订单吗？" @confirm="auditRow(row)">
              <template #reference>
                <el-button link>审核通过</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="detailVisible" :title="activeHead ? `销售订单 — ${activeHead.number}` : '订单明细'" size="62%">
      <div v-loading="detailLoading">
        <el-table :data="detailItems" size="small" empty-text="暂无明细">
          <el-table-column prop="barCode" label="条码" width="135">
            <template #default="{ row }"><span class="mono-code">{{ row.barCode || '-' }}</span></template>
          </el-table-column>
          <el-table-column prop="name" label="商品名称" min-width="140" />
          <el-table-column prop="standard" label="规格" min-width="120" />
          <el-table-column prop="operNumber" label="数量" width="80" align="right" />
          <el-table-column label="单价" width="95" align="right">
            <template #default="{ row }">¥{{ fmtMoney(row.unitPrice, 2) }}</template>
          </el-table-column>
          <el-table-column label="金额" width="100" align="right">
            <template #default="{ row }">¥{{ fmtMoney(row.allPrice, 2) }}</template>
          </el-table-column>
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
const rows = ref([])
const q = ref('')

const detailVisible = ref(false)
const detailLoading = ref(false)
const activeHead = ref(null)
const detailItems = ref([])

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/orders/sale-order/list', {
      params: { currentPage: 1, pageSize: 50, search: JSON.stringify({ number: q.value || undefined }) }
    })
    rows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载销售订单失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeHead.value = row
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/orders/sale-order/items', { params: { headerId: row.id } })
    detailItems.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

async function auditRow(row) {
  try {
    const res = await apiHttp.post('/erp-v2/orders/sale-order/audit', { ids: String(row.id), status: '1' })
    if (res?.code === 200 || res?.ok) {
      ElMessage.success('销售订单已审核通过')
      await loadList()
    } else {
      ElMessage.warning(res?.data?.message || '审核失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '审核异常')
  }
}

onMounted(loadList)
</script>
