<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ cfg.title }}</h2>
        <p class="page-subtitle">{{ cfg.subtitle }}</p>
      </div>
      <div class="filter-right">
        <el-select
          v-if="cfg.useRealStock"
          v-model="materialType"
          placeholder="全部类型"
          clearable
          style="width: 118px;"
          @change="onSearch"
        >
          <el-option label="原材料" value="RAW" />
          <el-option label="成品" value="PRODUCT" />
          <el-option label="半成品" value="SEMI" />
        </el-select>
        <el-date-picker
          v-if="cfg.needDate"
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          style="width: 240px;"
          @change="onSearch"
        />
        <el-input
          v-if="cfg.searchKey"
          v-model="keyword"
          :placeholder="cfg.searchPlaceholder || '关键词搜索'"
          clearable
          style="width: 195px;"
          @keyup.enter="onSearch"
          @clear="onSearch"
        />
        <el-button @click="onSearch">查询</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="当前条件无报表数据">
        <el-table-column
          v-for="col in cfg.columns"
          :key="col.prop"
          :prop="col.prop"
          :label="col.label"
          :width="col.width"
          :min-width="col.minWidth"
          :align="col.align || 'left'"
          show-overflow-tooltip
        >
          <template #default="{ row }">
            <span v-if="col.money" class="mono-code">¥{{ fmtMoney(row[col.prop], col.digits ?? 2) }}</span>
            <span v-else-if="col.num" class="mono-code" :style="col.bold ? 'font-weight: 700;' : ''">{{ fmtNum(row[col.prop], col.digits ?? 0) }}</span>
            <span v-else-if="col.mono" class="mono-code">{{ row[col.prop] || '-' }}</span>
            <span v-else>{{ row[col.prop] ?? '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="cfg.useRealStock" label="操作" width="95" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link size="small" @click="openStockDetail(row)">库存明细</el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        background
        layout="total, prev, pager, next"
        :total="total"
        :page-size="pageSize"
        v-model:current-page="page"
        @current-change="loadData"
      />
    </div>

    <!-- 物料真实库存分布抽屉（各仓库 + 委外加工厂） -->
    <el-drawer
      v-model="stockDetailVisible"
      :title="stockDetailData?.material ? `真实库存分布 — ${stockDetailData.material.name}` : '真实库存分布'"
      size="62%"
    >
      <div v-loading="stockDetailLoading">
        <template v-if="stockDetailData?.material">
          <div
            :style="{
              display: 'grid',
              gridTemplateColumns: cfg.hidePrice ? 'repeat(3, 1fr)' : 'repeat(4, 1fr)',
              gap: '10px',
              marginBottom: '16px',
              padding: '12px 14px',
              border: '1px solid var(--cs-border)',
              borderRadius: '6px'
            }"
          >
            <div>
              <div style="font-size: 12px; color: var(--cs-ink-muted);">在仓库存</div>
              <div class="mono-code" style="font-size: 18px; font-weight: 600; margin-top: 2px;">{{ fmtNum(stockDetailData.material.in_depot_stock, 0) }}</div>
            </div>
            <div>
              <div style="font-size: 12px; color: var(--cs-ink-muted);">委外外发在厂</div>
              <div class="mono-code" style="font-size: 18px; font-weight: 600; margin-top: 2px;">{{ fmtNum(stockDetailData.material.outsource_stock, 0) }}</div>
            </div>
            <div>
              <div style="font-size: 12px; color: var(--cs-ink-muted);">真实总库存（在仓 + 外发）</div>
              <div class="mono-code" style="font-size: 18px; font-weight: 700; margin-top: 2px;">{{ fmtNum(stockDetailData.material.real_total_stock, 0) }}</div>
            </div>
            <div v-if="!cfg.hidePrice">
              <div style="font-size: 12px; color: var(--cs-ink-muted);">真实库存货值</div>
              <div class="mono-code" style="font-size: 15px; font-weight: 600; margin-top: 4px;">¥{{ fmtMoney(stockDetailData.material.real_stock_value, 6) }}</div>
            </div>
          </div>

          <div style="font-size: 13px; font-weight: 600; margin: 12px 0 8px;">各仓库在库明细（按本仓货架精准分布）</div>
          <el-table :data="stockDetailData.by_depot || []" size="small" empty-text="当前各仓库无在库数量">
            <el-table-column prop="depot_name" label="仓库名称" width="120" />
            <el-table-column prop="depot_code" label="仓库编码" width="88">
              <template #default="{ row }"><span class="mono-code">{{ row.depot_code || '-' }}</span></template>
            </el-table-column>
            <el-table-column label="货架分布（货架位 · 数量）" min-width="260">
              <template #default="{ row }">
                <div style="display: flex; flex-wrap: wrap; gap: 6px; padding: 2px 0;">
                  <span
                    v-for="sh in (row.shelves || [])"
                    :key="sh.location_code"
                    class="mono-tag"
                    style="display: inline-flex; align-items: center; gap: 4px; background: #f4f4f5; color: #18181b; border: 1px solid #e4e4e7;"
                  >
                    <span>{{ sh.location_code }}</span>
                    <span style="color: #71717a;">·</span>
                    <b>{{ fmtNum(sh.qty, 0) }}</b>
                  </span>
                  <span
                    v-if="Number(row.unallocated_qty || 0) > 0"
                    class="mono-tag"
                    style="color: #71717a; background: #fafafa; border: 1px dashed #d4d4d8;"
                  >
                    未指定货架 · {{ fmtNum(row.unallocated_qty, 0) }}
                  </span>
                  <span v-if="!(row.shelves || []).length && !(Number(row.unallocated_qty || 0) > 0)" style="color: #a1a1aa;">-</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="本仓合计" width="100" align="right">
              <template #default="{ row }"><span class="mono-code" style="font-weight: 600;">{{ fmtNum(row.current_number, 0) }}</span></template>
            </el-table-column>
          </el-table>

          <div style="font-size: 13px; font-weight: 600; margin: 18px 0 8px;">委外加工厂外发在厂明细</div>
          <el-table :data="stockDetailData.by_outsource || []" size="small" empty-text="当前无委外加工厂外发在厂库存">
            <el-table-column prop="wo_no" label="委外单号" width="165">
              <template #default="{ row }"><span class="mono-code">{{ row.wo_no }}</span></template>
            </el-table-column>
            <el-table-column prop="vendor_name" label="委外加工厂" min-width="120" show-overflow-tooltip />
            <el-table-column prop="bom_name" label="关联 BOM" min-width="120" show-overflow-tooltip />
            <el-table-column label="已发料" width="76" align="right">
              <template #default="{ row }"><span class="mono-code">{{ fmtNum(row.issued_qty, 0) }}</span></template>
            </el-table-column>
            <el-table-column label="已退料" width="76" align="right">
              <template #default="{ row }"><span class="mono-code">{{ fmtNum(row.returned_qty, 0) }}</span></template>
            </el-table-column>
            <el-table-column label="完工已耗" width="84" align="right">
              <template #default="{ row }"><span class="mono-code">{{ fmtNum(row.consumed_qty, 0) }}</span></template>
            </el-table-column>
            <el-table-column label="外发在厂剩余" width="108" align="right">
              <template #default="{ row }"><span class="mono-code" style="font-weight: 700;">{{ fmtNum(row.wip_qty, 0) }}</span></template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, erpHttp, fmtMoney, fmtNum } from '@/api/http'

const props = defineProps({ reportKey: { type: String, required: true } })

function defaultRange() {
  const end = new Date()
  const start = new Date()
  start.setDate(start.getDate() - 90)
  const f = (d) => d.toISOString().slice(0, 10)
  return [f(start), f(end)]
}

const REPORT_CONFIGS = {
  WAREHOUSE_REAL_STOCK: {
    title: '实时库存',
    subtitle: '仓库实物实时数量视图：真实总库存 = 在仓库存 + 委外外发在厂，点击「库存明细」可查各仓货架与加工厂分布',
    useRealStock: true,
    hidePrice: true,
    url: '/erp-v2/reports/real-stock',
    searchKey: 'q',
    searchPlaceholder: '条码 / 名称 / 规格 / 货架',
    columns: [
      { prop: 'bar_code', label: '条码', width: 135, mono: true },
      { prop: 'name', label: '商品 / 物料名称', minWidth: 160 },
      { prop: 'standard', label: '规格', minWidth: 170 },
      { prop: 'position', label: '货架', width: 125, mono: true },
      { prop: 'unit', label: '单位', width: 68, align: 'center' },
      { prop: 'in_depot_stock', label: '在仓库存', width: 100, align: 'right', num: true },
      { prop: 'outsource_stock', label: '委外外发', width: 100, align: 'right', num: true },
      { prop: 'real_total_stock', label: '真实总库存', width: 110, align: 'right', num: true, bold: true }
    ]
  },
  MATERIAL_STOCK: {
    title: '库存货值统计',
    subtitle: '全厂库存资产与货值核算：真实总库存（在仓 + 委外外发）× 成本价 = 真实库存货值',
    useRealStock: true,
    hidePrice: false,
    url: '/erp-v2/reports/real-stock',
    searchKey: 'q',
    searchPlaceholder: '条码 / 名称 / 规格 / 货架',
    columns: [
      { prop: 'bar_code', label: '条码', width: 135, mono: true },
      { prop: 'name', label: '商品 / 物料名称', minWidth: 145 },
      { prop: 'standard', label: '规格', minWidth: 160 },
      { prop: 'position', label: '货架', width: 120, mono: true },
      { prop: 'unit', label: '单位', width: 64, align: 'center' },
      { prop: 'in_depot_stock', label: '在仓库存', width: 92, align: 'right', num: true },
      { prop: 'outsource_stock', label: '委外外发', width: 92, align: 'right', num: true },
      { prop: 'real_total_stock', label: '真实总库存', width: 102, align: 'right', num: true, bold: true },
      { prop: 'unit_price', label: '成本价', width: 112, align: 'right', money: true, digits: 6 },
      { prop: 'real_stock_value', label: '真实库存货值', width: 128, align: 'right', money: true, digits: 6 }
    ]
  },
  STOCK_WARNING: {
    title: '库存预警',
    subtitle: '低于安全库存下限或高于上限的商品预警清单',
    url: '/depotItem/findStockWarningCount',
    searchKey: 'materialParam',
    extraParams: { materialParam: '', mpList: '' },
    columns: [
      { prop: 'barCode', label: '条码', width: 140, mono: true },
      { prop: 'mname', label: '商品名称', minWidth: 160 },
      { prop: 'mstandard', label: '规格', minWidth: 130 },
      { prop: 'depotName', label: '仓库', width: 110 },
      { prop: 'currentNumber', label: '当前库存', width: 95, align: 'right', num: true },
      { prop: 'lowSafeStock', label: '安全下限', width: 95, align: 'right', num: true },
      { prop: 'lowCritical', label: '缺口数量', width: 95, align: 'right', num: true }
    ]
  },
  IN_OUT_STOCK: {
    title: '进销存统计',
    subtitle: '周期内上期结存、本期入库、本期出库与期末结存核算',
    url: '/depotItem/getInOutStock',
    needDate: true,
    searchKey: 'materialParam',
    extraParams: { materialParam: '', mpList: '' },
    columns: [
      { prop: 'barCode', label: '条码', width: 140, mono: true },
      { prop: 'materialName', label: '商品名称', minWidth: 160 },
      { prop: 'materialStandard', label: '规格', minWidth: 130 },
      { prop: 'prevSum', label: '上期结存', width: 95, align: 'right', num: true },
      { prop: 'inSum', label: '本期入库', width: 95, align: 'right', num: true },
      { prop: 'outSum', label: '本期出库', width: 95, align: 'right', num: true },
      { prop: 'thisSum', label: '期末结存', width: 95, align: 'right', num: true },
      { prop: 'thisAllPrice', label: '结存金额', width: 115, align: 'right', money: true }
    ]
  },
  BUY_IN: {
    title: '采购统计',
    subtitle: '按商品汇总采购入库数量与采购金额',
    url: '/depotItem/buyIn',
    needDate: true,
    searchKey: 'materialParam',
    extraParams: { materialParam: '', mpList: '' },
    columns: [
      { prop: 'barCode', label: '条码', width: 140, mono: true },
      { prop: 'materialName', label: '商品名称', minWidth: 160 },
      { prop: 'materialStandard', label: '规格', minWidth: 130 },
      { prop: 'inSum', label: '采购入库数', width: 105, align: 'right', num: true },
      { prop: 'inSumPrice', label: '采购金额', width: 115, align: 'right', money: true },
      { prop: 'outSum', label: '退货数', width: 90, align: 'right', num: true },
      { prop: 'outSumPrice', label: '退货金额', width: 110, align: 'right', money: true }
    ]
  },
  SALE_OUT: {
    title: '销售统计',
    subtitle: '按商品汇总销售出库数量与销售金额',
    url: '/depotItem/saleOut',
    needDate: true,
    searchKey: 'materialParam',
    extraParams: { materialParam: '', mpList: '' },
    columns: [
      { prop: 'barCode', label: '条码', width: 140, mono: true },
      { prop: 'materialName', label: '商品名称', minWidth: 160 },
      { prop: 'materialStandard', label: '规格', minWidth: 130 },
      { prop: 'outSum', label: '销售数量', width: 100, align: 'right', num: true },
      { prop: 'outSumPrice', label: '销售金额', width: 115, align: 'right', money: true },
      { prop: 'inSum', label: '退货数', width: 90, align: 'right', num: true },
      { prop: 'inSumPrice', label: '退货金额', width: 110, align: 'right', money: true }
    ]
  },
  VENDOR_ACCOUNT: {
    title: '供应商对账',
    subtitle: '供应商期初应付、本期应付、已付款与期末应付结余',
    url: '/depotHead/getStatementAccount',
    needDate: true,
    extraParams: { supplierType: '供应商' },
    columns: [
      { prop: 'supplier', label: '供应商名称', minWidth: 170 },
      { prop: 'contacts', label: '联系人', width: 110 },
      { prop: 'preNeed', label: '期初应付', width: 115, align: 'right', money: true },
      { prop: 'debtMoney', label: '本期欠款', width: 115, align: 'right', money: true },
      { prop: 'backMoney', label: '本期已付', width: 115, align: 'right', money: true },
      { prop: 'allNeed', label: '期末应付', width: 115, align: 'right', money: true }
    ]
  },
  CUSTOMER_ACCOUNT: {
    title: '客户对账',
    subtitle: '客户期初应收、本期应收、已收款与期末应收结余',
    url: '/depotHead/getStatementAccount',
    needDate: true,
    extraParams: { supplierType: '客户' },
    columns: [
      { prop: 'supplier', label: '客户名称', minWidth: 170 },
      { prop: 'contacts', label: '联系人', width: 110 },
      { prop: 'preNeed', label: '期初应收', width: 115, align: 'right', money: true },
      { prop: 'debtMoney', label: '本期欠款', width: 115, align: 'right', money: true },
      { prop: 'backMoney', label: '本期已收', width: 115, align: 'right', money: true },
      { prop: 'allNeed', label: '期末应收', width: 115, align: 'right', money: true }
    ]
  },
  ACCOUNT_REPORT: {
    title: '账户统计',
    subtitle: '企业各资金账户期初、本月变动与当前余额统计',
    url: '/account/listWithBalance',
    searchKey: 'name',
    searchPlaceholder: '搜索账户名称',
    extraParams: { name: '', serialNo: '' },
    columns: [
      { prop: 'name', label: '账户名称', minWidth: 160 },
      { prop: 'serialNo', label: '编号', width: 150, mono: true },
      { prop: 'initialAmount', label: '期初金额', width: 120, align: 'right', money: true },
      { prop: 'thisMonthAmount', label: '本月发生额', width: 125, align: 'right', money: true },
      { prop: 'currentAmount', label: '当前余额', width: 125, align: 'right', money: true }
    ]
  }
}

const cfg = computed(() => REPORT_CONFIGS[props.reportKey] || REPORT_CONFIGS.MATERIAL_STOCK)
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const keyword = ref('')
const materialType = ref('')
const dateRange = ref(defaultRange())
const stockDetailVisible = ref(false)
const stockDetailLoading = ref(false)
const stockDetailData = ref(null)

function onSearch() {
  page.value = 1
  loadData()
}

async function openStockDetail(row) {
  stockDetailVisible.value = true
  stockDetailLoading.value = true
  stockDetailData.value = null
  try {
    stockDetailData.value = await apiHttp.get(`/erp-v2/reports/real-stock/${row.id}/detail`, {
      params: { hide_price: Boolean(cfg.value.hidePrice) }
    })
  } catch (e) {
    ElMessage.error(e.message || '加载真实库存明细失败')
  } finally {
    stockDetailLoading.value = false
  }
}

async function loadData() {
  loading.value = true
  rows.value = []
  total.value = 0
  try {
    if (cfg.value.useRealStock) {
      const res = await apiHttp.get(cfg.value.url, {
        params: {
          q: keyword.value.trim(),
          material_type: materialType.value || '',
          page: page.value,
          page_size: pageSize,
          hide_price: Boolean(cfg.value.hidePrice)
        }
      })
      rows.value = res?.items || []
      total.value = Number(res?.total ?? rows.value.length)
      return
    }
    const params = {
      currentPage: page.value,
      pageSize,
      ...(cfg.value.extraParams || {})
    }
    if (cfg.value.needDate && Array.isArray(dateRange.value) && dateRange.value.length === 2) {
      params.beginTime = `${dateRange.value[0]} 00:00:00`
      params.endTime = `${dateRange.value[1]} 23:59:59`
    }
    if (cfg.value.searchKey) {
      params[cfg.value.searchKey] = keyword.value.trim()
    }
    const res = await erpHttp.get(cfg.value.url, { params })
    rows.value = res?.data?.rows || res?.rows || []
    total.value = Number(res?.data?.total ?? res?.total ?? rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载报表数据失败')
  } finally {
    loading.value = false
  }
}

watch(
  () => props.reportKey,
  () => {
    page.value = 1
    keyword.value = ''
    loadData()
  }
)

onMounted(loadData)
</script>
