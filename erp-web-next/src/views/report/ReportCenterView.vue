<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ cfg.title }}</h2>
        <p class="page-subtitle">{{ cfg.subtitle }}</p>
      </div>
      <div class="filter-right">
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
            <span v-if="col.money">¥{{ fmtMoney(row[col.prop], col.digits ?? 2) }}</span>
            <span v-else-if="col.num">{{ fmtNum(row[col.prop], col.digits ?? 0) }}</span>
            <span v-else-if="col.mono" class="mono-code">{{ row[col.prop] || '-' }}</span>
            <span v-else>{{ row[col.prop] ?? '-' }}</span>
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
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney, fmtNum } from '@/api/http'

const props = defineProps({ reportKey: { type: String, required: true } })

function defaultRange() {
  const end = new Date()
  const start = new Date()
  start.setDate(start.getDate() - 90)
  const f = (d) => d.toISOString().slice(0, 10)
  return [f(start), f(end)]
}

const REPORT_CONFIGS = {
  MATERIAL_STOCK: {
    title: '实时库存',
    subtitle: '各商品当前全厂库存数量、单价与库存金额汇总',
    url: '/material/getListWithStock',
    searchKey: 'materialParam',
    searchPlaceholder: '条码 / 名称 / 规格',
    extraParams: { materialParam: '', zeroStock: 0 },
    columns: [
      { prop: 'mBarCode', label: '条码', width: 145, mono: true },
      { prop: 'name', label: '商品名称', minWidth: 160 },
      { prop: 'standard', label: '规格', minWidth: 140 },
      { prop: 'unitName', label: '单位', width: 70, align: 'center' },
      { prop: 'currentStock', label: '当前库存', width: 100, align: 'right', num: true },
      { prop: 'purchaseDecimal', label: '采购单价', width: 105, align: 'right', money: true, digits: 4 },
      { prop: 'currentStockPrice', label: '库存金额', width: 120, align: 'right', money: true }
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
  },
  IN_DETAIL: {
    title: '入库明细',
    subtitle: '全仓库采购入库、委外完工入库与其它入库逐笔流水',
    url: '/depotHead/findInOutDetail',
    needDate: true,
    searchKey: 'materialParam',
    extraParams: { type: '入库', number: '', materialParam: '', remark: '' },
    columns: [
      { prop: 'number', label: '单据编号', width: 170, mono: true },
      { prop: 'mname', label: '商品名称', minWidth: 150 },
      { prop: 'standard', label: '规格', minWidth: 120 },
      { prop: 'dname', label: '仓库', width: 105 },
      { prop: 'operNumber', label: '数量', width: 85, align: 'right', num: true },
      { prop: 'unitPrice', label: '单价', width: 95, align: 'right', money: true, digits: 4 },
      { prop: 'allPrice', label: '金额', width: 105, align: 'right', money: true },
      { prop: 'otime', label: '日期', width: 150 }
    ]
  },
  OUT_DETAIL: {
    title: '出库明细',
    subtitle: '全仓库销售出库、委外发料与其它出库逐笔流水',
    url: '/depotHead/findInOutDetail',
    needDate: true,
    searchKey: 'materialParam',
    extraParams: { type: '出库', number: '', materialParam: '', remark: '' },
    columns: [
      { prop: 'number', label: '单据编号', width: 170, mono: true },
      { prop: 'mname', label: '商品名称', minWidth: 150 },
      { prop: 'standard', label: '规格', minWidth: 120 },
      { prop: 'dname', label: '仓库', width: 105 },
      { prop: 'operNumber', label: '数量', width: 85, align: 'right', num: true },
      { prop: 'unitPrice', label: '单价', width: 95, align: 'right', money: true, digits: 4 },
      { prop: 'allPrice', label: '金额', width: 105, align: 'right', money: true },
      { prop: 'otime', label: '日期', width: 150 }
    ]
  },
  ALLOCATION_DETAIL: {
    title: '调拨明细',
    subtitle: '仓库间库存调拨逐笔记录',
    url: '/depotHead/findAllocationDetail',
    needDate: true,
    searchKey: 'materialParam',
    extraParams: { subType: '调拨', number: '', materialParam: '', remark: '' },
    columns: [
      { prop: 'number', label: '调拨单号', width: 170, mono: true },
      { prop: 'mname', label: '商品名称', minWidth: 150 },
      { prop: 'dname', label: '调出仓', width: 110 },
      { prop: 'sname', label: '调入仓', width: 110 },
      { prop: 'operNumber', label: '数量', width: 85, align: 'right', num: true },
      { prop: 'allPrice', label: '金额', width: 105, align: 'right', money: true },
      { prop: 'otime', label: '日期', width: 150 }
    ]
  },
  IN_MATERIAL_COUNT: {
    title: '入库汇总',
    subtitle: '按商品汇总统计周期内入库总量与金额',
    url: '/depotHead/findInOutMaterialCount',
    needDate: true,
    searchKey: 'materialParam',
    extraParams: { type: '入库', materialParam: '' },
    columns: [
      { prop: 'barCode', label: '条码', width: 140, mono: true },
      { prop: 'mName', label: '商品名称', minWidth: 160 },
      { prop: 'standard', label: '规格', minWidth: 130 },
      { prop: 'numSum', label: '入库总数', width: 100, align: 'right', num: true },
      { prop: 'priceSum', label: '入库总额', width: 120, align: 'right', money: true }
    ]
  },
  OUT_MATERIAL_COUNT: {
    title: '出库汇总',
    subtitle: '按商品汇总统计周期内出库总量与金额',
    url: '/depotHead/findInOutMaterialCount',
    needDate: true,
    searchKey: 'materialParam',
    extraParams: { type: '出库', materialParam: '' },
    columns: [
      { prop: 'barCode', label: '条码', width: 140, mono: true },
      { prop: 'mName', label: '商品名称', minWidth: 160 },
      { prop: 'standard', label: '规格', minWidth: 130 },
      { prop: 'numSum', label: '出库总数', width: 100, align: 'right', num: true },
      { prop: 'priceSum', label: '出库总额', width: 120, align: 'right', money: true }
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
const dateRange = ref(defaultRange())

function onSearch() {
  page.value = 1
  loadData()
}

async function loadData() {
  loading.value = true
  rows.value = []
  total.value = 0
  try {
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
