<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">工作台概览</h2>
        <p class="page-subtitle">实时汇总生产、采购、委外与销售核心运行状态</p>
      </div>
      <el-button :loading="loading" @click="loadAll">刷新数据</el-button>
    </div>

    <!-- KPI Grid (Strict Monochrome Cards) -->
    <div class="kpi-grid">
      <div class="kpi-card" @click="$router.push('/production/materials')">
        <div class="kpi-label">物料主档总数</div>
        <div class="kpi-value num">{{ stats.materialCount }}</div>
        <div class="kpi-hint">点击进入物料中心与供应商 MPQ</div>
      </div>
      <div class="kpi-card" @click="$router.push('/production/bom')">
        <div class="kpi-label">BOM 配方清单</div>
        <div class="kpi-value num">{{ stats.bomCount }}</div>
        <div class="kpi-hint">单套物料清单与版本管理</div>
      </div>
      <div class="kpi-card" @click="$router.push('/production/outsource')">
        <div class="kpi-label">委外加工单</div>
        <div class="kpi-value num">{{ stats.outsourceCount }}</div>
        <div class="kpi-hint">待发料 {{ stats.outsourceDraft }} 单 · 加工中 {{ stats.outsourceIssued }} 单</div>
      </div>
      <div class="kpi-card" @click="$router.push('/purchase/orders')">
        <div class="kpi-label">采购订单</div>
        <div class="kpi-value num">{{ stats.poCount }}</div>
        <div class="kpi-hint">含请购转单与分批收货跟踪</div>
      </div>
      <div class="kpi-card" @click="$router.push('/sales/orders')">
        <div class="kpi-label">销售订单</div>
        <div class="kpi-value num">{{ stats.soCount }}</div>
        <div class="kpi-hint">订单预收定金与出库结转</div>
      </div>
    </div>

    <!-- Two-Column Workspace Overview -->
    <div class="dash-two-col">
      <div class="surface-card">
        <div class="section-head">
          <span class="section-title">最近委外加工单</span>
          <el-button link @click="$router.push('/production/outsource')">查看全部</el-button>
        </div>
        <el-table :data="recentOutsource" size="small" v-loading="loading" empty-text="暂无委外加工单">
          <el-table-column prop="wo_no" label="委外单号" min-width="145">
            <template #default="{ row }"><span class="mono-code">{{ row.wo_no }}</span></template>
          </el-table-column>
          <el-table-column prop="bom_name" label="BOM" min-width="110" show-overflow-tooltip />
          <el-table-column prop="vendor_name" label="加工厂" min-width="90" show-overflow-tooltip />
          <el-table-column label="进度" width="95" align="right">
            <template #default="{ row }">{{ row.completed_qty || 0 }} / {{ row.plan_qty || 0 }}</template>
          </el-table-column>
          <el-table-column label="状态" width="95" align="center">
            <template #default="{ row }">
              <span class="status-pill">
                <span class="status-dot" :class="outsourceDot(row.status)" />
                {{ outsourceLabel(row.status) }}
              </span>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="surface-card">
        <div class="section-head">
          <span class="section-title">快捷业务入口</span>
          <span style="font-size: 12px; color: #a1a1aa;">高频链路直达</span>
        </div>
        <div class="quick-grid">
          <div class="quick-item" @click="$router.push('/production/plans')">
            <div class="quick-name">生产计划与整包请购</div>
            <div class="quick-desc">按 BOM 与供应商 MPQ 计算净缺口并生成请购单</div>
          </div>
          <div class="quick-item" @click="$router.push('/warehouse/other-in')">
            <div class="quick-name">入库审核上架</div>
            <div class="quick-desc">统一处理采购到货、委外完工与手工入库审核上架</div>
          </div>
          <div class="quick-item" @click="$router.push('/warehouse/locations')">
            <div class="quick-name">仓库货架管理</div>
            <div class="quick-desc">统一维护库位货架与上架库存分布（DDD 仓库边界）</div>
          </div>
          <div class="quick-item" @click="$router.push('/production/outsource')">
            <div class="quick-name">委外整包发料</div>
            <div class="quick-desc">按最小包装整盘发料、完工入库与余料退库</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { apiHttp } from '@/api/http'

const loading = ref(false)
const recentOutsource = ref([])
const stats = reactive({
  materialCount: 0,
  bomCount: 0,
  outsourceCount: 0,
  outsourceDraft: 0,
  outsourceIssued: 0,
  poCount: 0,
  soCount: 0
})

function outsourceLabel(s) {
  const map = { DRAFT: '待发料', ISSUED: '加工中', PARTIAL_DONE: '部分完工', COMPLETED: '已完工' }
  return map[s] || s || '-'
}

function outsourceDot(s) {
  if (s === 'COMPLETED') return 'ok'
  if (s === 'DRAFT') return 'warn'
  return 'info'
}

async function loadAll() {
  loading.value = true
  try {
    const [mats, boms, wos, pos, sos] = await Promise.allSettled([
      apiHttp.get('/erp-bom/master-materials'),
      apiHttp.get('/erp-bom'),
      apiHttp.get('/erp-v2/outsource-orders'),
      apiHttp.get('/erp-v2/orders/purchase-order/list', { params: { currentPage: 1, pageSize: 1 } }),
      apiHttp.get('/erp-v2/orders/sale-order/list', { params: { currentPage: 1, pageSize: 1 } })
    ])
    if (mats.status === 'fulfilled') stats.materialCount = (mats.value?.items || []).length
    if (boms.status === 'fulfilled') stats.bomCount = (boms.value?.items || []).length
    if (wos.status === 'fulfilled') {
      const list = wos.value?.items || []
      stats.outsourceCount = list.length
      stats.outsourceDraft = list.filter((x) => x.status === 'DRAFT').length
      stats.outsourceIssued = list.filter((x) => x.status === 'ISSUED' || x.status === 'PARTIAL_DONE').length
      recentOutsource.value = list.slice(0, 6)
    }
    if (pos.status === 'fulfilled') stats.poCount = Number(pos.value?.data?.total ?? 0)
    if (sos.status === 'fulfilled') stats.soCount = Number(sos.value?.data?.total ?? 0)
  } finally {
    loading.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
}

@media (max-width: 1100px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.kpi-card {
  background: #ffffff;
  border: 1px solid #e4e4e7;
  border-radius: 10px;
  padding: 16px 18px;
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.kpi-card:hover {
  border-color: #a1a1aa;
  background: #fcfcfd;
}

.kpi-label {
  font-size: 12px;
  color: #71717a;
  margin-bottom: 8px;
}

.kpi-value {
  font-size: 26px;
  font-weight: 600;
  letter-spacing: -0.03em;
  color: #18181b;
  line-height: 1.1;
}

.kpi-hint {
  margin-top: 8px;
  font-size: 11px;
  color: #a1a1aa;
}

.dash-two-col {
  display: grid;
  grid-template-columns: 1.35fr 1fr;
  gap: 14px;
}

@media (max-width: 1024px) {
  .dash-two-col {
    grid-template-columns: 1fr;
  }
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.section-title {
  font-size: 14px;
  font-weight: 600;
  color: #18181b;
}

.quick-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.quick-item {
  padding: 14px;
  border-radius: 8px;
  border: 1px solid #ececee;
  background: #fafafa;
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.quick-item:hover {
  border-color: #18181b;
  background: #ffffff;
}

.quick-name {
  font-size: 13px;
  font-weight: 600;
  color: #18181b;
  margin-bottom: 4px;
}

.quick-desc {
  font-size: 12px;
  color: #71717a;
  line-height: 1.5;
}
</style>
