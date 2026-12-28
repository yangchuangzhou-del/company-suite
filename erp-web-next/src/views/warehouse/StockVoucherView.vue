<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ meta.title }}</h2>
        <p class="page-subtitle">{{ meta.subtitle }}</p>
      </div>
      <div class="filter-right">
        <el-input v-model="number" placeholder="搜索单号" clearable style="width: 190px;" @keyup.enter="loadList" @clear="loadList" />
        <el-button @click="loadList">刷新</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无单据记录">
        <el-table-column prop="number" label="单据编号" width="180">
          <template #default="{ row }"><span class="mono-code">{{ row.number }}</span></template>
        </el-table-column>
        <el-table-column prop="materialsList" label="物料 / 商品摘要" min-width="230" show-overflow-tooltip />
        <el-table-column label="金额" width="105" align="right">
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
        <el-table-column prop="operTimeStr" label="单据日期" width="152" />
        <el-table-column prop="remark" label="备注" min-width="150" show-overflow-tooltip />
        <el-table-column label="操作" width="145" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
            <el-popconfirm v-if="String(row.status) === '0'" title="确认审核过账并同步扣减/增加库存吗？" @confirm="auditVoucher(row)">
              <template #reference>
                <el-button link>审核过账</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="detailVisible" :title="activeHead ? `${meta.title} — ${activeHead.number}` : '单据明细'" size="62%">
      <div v-loading="detailLoading">
        <el-table :data="detailItems" size="small" empty-text="暂无明细">
          <el-table-column prop="depotName" label="仓库" width="110" />
          <el-table-column prop="name" label="物料名称" min-width="140" show-overflow-tooltip />
          <el-table-column prop="standard" label="规格" min-width="125" show-overflow-tooltip />
          <el-table-column prop="operNumber" label="数量" width="85" align="right" />
          <el-table-column label="金额" width="100" align="right">
            <template #default="{ row }">¥{{ fmtMoney(row.allPrice, 2) }}</template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="160" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney } from '@/api/http'

const props = defineProps({ mode: { type: String, required: true } })

const MODE_MAP = {
  OTHER_IN: { title: '入库记录', subtitle: '其它入库单（含委外完工入库与余料退库）', type: '入库', subType: '其它' },
  OTHER_OUT: { title: '出库记录', subtitle: '其它出库单（含委外整包发料草稿审核过账）', type: '出库', subType: '其它' },
  ALLOCATION: { title: '仓库调拨', subtitle: '本厂仓库与平台托管仓之间的库存调拨单', type: '出库', subType: '调拨' },
  ASSEMBLE: { title: '组装加工单', subtitle: '组合件与半成品组装单据记录', type: '其它', subType: '组装单' }
}

const meta = computed(() => MODE_MAP[props.mode] || MODE_MAP.OTHER_IN)
const loading = ref(false)
const rows = ref([])
const number = ref('')

const detailVisible = ref(false)
const detailLoading = ref(false)
const activeHead = ref(null)
const detailItems = ref([])

async function loadList() {
  loading.value = true
  try {
    const res = await erpHttp.get('/depotHead/list', {
      params: {
        currentPage: 1,
        pageSize: 30,
        search: JSON.stringify({ type: meta.value.type, subType: meta.value.subType, number: number.value || undefined })
      }
    })
    rows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载仓库单据失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row) {
  activeHead.value = row
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: row.id, mpList: '' } })
    detailItems.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

async function auditVoucher(row) {
  try {
    const res = await erpHttp.post('/depotHead/batchSetStatus', { status: '1', ids: String(row.id) })
    if (res?.code === 200) {
      ElMessage.success('单据已审核过账并同步库存')
      await loadList()
    } else {
      ElMessage.warning(res?.data?.message || '审核失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '审核异常')
  }
}

watch(() => props.mode, loadList)
onMounted(loadList)
</script>
