<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">采购订单</h2>
        <p class="page-subtitle">采购订单审批、收货进度查看与多批次收货跟踪</p>
      </div>
      <div class="filter-right">
        <el-input v-model="q" placeholder="搜索采购单号" clearable style="width: 200px;" @keyup.enter="loadList" @clear="loadList" />
        <el-button @click="loadList">刷新</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="list" v-loading="loading" empty-text="暂无采购订单">
        <el-table-column prop="number" label="采购单号" width="170">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="organName" label="供应商" min-width="125" show-overflow-tooltip />
        <el-table-column prop="materialsList" label="采购物料" min-width="200" show-overflow-tooltip />
        <el-table-column label="订单金额" width="110" align="right">
          <template #default="{ row }">¥{{ fmtMoney(Math.abs(Number(row.totalPrice || 0)), 2) }}</template>
        </el-table-column>
        <el-table-column label="审核状态" width="95" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />
              {{ { '0': '未审核', '1': '已审核', '4': '不通过' }[String(row.status)] || row.status }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="收货进度" width="100" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="String(row.execStatus) === '2' ? 'ok' : String(row.execStatus) === '1' ? 'warn' : 'info'" />
              {{ { '0': '待收货', '1': '部分入库', '2': '全部入库' }[String(row.execStatus ?? '0')] || '待收货' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="operTimeStr" label="创建时间" width="152" />
        <el-table-column label="操作" width="145" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <el-popconfirm v-if="String(row.status) === '0'" title="确认审核通过此采购订单吗？" @confirm="auditRow(row, '1')">
              <template #reference>
                <el-button link>审核通过</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="detailVisible" :title="activeHead ? `采购订单 — ${activeHead.number}` : '采购订单详情'" size="70%">
      <div v-loading="detailLoading">
        <template v-if="activeHead">
          <el-descriptions :column="3" border size="small" style="margin-bottom: 14px;">
            <el-descriptions-item label="采购单号">{{ activeHead.number }}</el-descriptions-item>
            <el-descriptions-item label="供应商">{{ activeHead.organName || '-' }}</el-descriptions-item>
            <el-descriptions-item label="金额">¥{{ fmtMoney(Math.abs(Number(activeHead.totalPrice || 0)), 2) }}</el-descriptions-item>
          </el-descriptions>

          <div style="font-weight: 600; margin-bottom: 8px;">订单明细</div>
          <el-table :data="detailItems" size="small" style="margin-bottom: 16px;">
            <el-table-column prop="barCode" label="条码" width="125">
              <template #default="{ row }"><span class="mono-code">{{ row.barCode || '-' }}</span></template>
            </el-table-column>
            <el-table-column prop="name" label="物料名称" min-width="140" show-overflow-tooltip />
            <el-table-column prop="standard" label="规格" min-width="125" show-overflow-tooltip />
            <el-table-column prop="operNumber" label="下单数量" width="85" align="right" />
            <el-table-column label="单价" width="95" align="right">
              <template #default="{ row }">¥{{ fmtMoney(row.unitPrice, 4) }}</template>
            </el-table-column>
            <el-table-column label="金额" width="100" align="right">
              <template #default="{ row }">¥{{ fmtMoney(row.allPrice, 2) }}</template>
            </el-table-column>
          </el-table>

          <template v-if="receiveBatches.length > 0">
            <div style="font-weight: 600; margin-bottom: 8px;">历史收货批次（{{ receiveBatches.length }} 批）</div>
            <el-table :data="receiveBatches" size="small">
              <el-table-column prop="bill_no" label="入库单号" width="165">
                <template #default="{ row }"><span class="mono-code">{{ row.bill_no }}</span></template>
              </el-table-column>
              <el-table-column prop="depot_name" label="入库仓库" width="110" />
              <el-table-column prop="qty" label="本批数量" width="85" align="right" />
              <el-table-column prop="tracking_no" label="快递单号" width="140" />
              <el-table-column prop="create_time" label="时间" width="150" />
            </el-table>
          </template>
        </template>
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
const receiveBatches = ref([])

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/orders/purchase-order/list', {
      params: { currentPage: 1, pageSize: 50, search: JSON.stringify({ number: q.value || undefined }) }
    })
    list.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载采购订单失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeHead.value = row
  detailVisible.value = true
  detailLoading.value = true
  receiveBatches.value = []
  try {
    const [itemsRes, recvRes] = await Promise.allSettled([
      apiHttp.get('/erp-v2/orders/purchase-order/items', { params: { headerId: row.id } }),
      apiHttp.get(`/erp-v2/purchase-orders/${encodeURIComponent(row.number)}/receiving`)
    ])
    if (itemsRes.status === 'fulfilled') detailItems.value = itemsRes.value?.data?.rows || []
    if (recvRes.status === 'fulfilled') receiveBatches.value = recvRes.value?.batches || []
  } catch (e) {
    ElMessage.error(e.message || '加载详情失败')
  } finally {
    detailLoading.value = false
  }
}

async function auditRow(row, status) {
  try {
    const res = await apiHttp.post('/erp-v2/orders/purchase-order/audit', { ids: String(row.id), status })
    if (res?.code === 200 || res?.ok) {
      ElMessage.success('采购订单已审核通过')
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
