import { createRouter, createWebHashHistory } from 'vue-router'
import { getToken } from '@/api/http'
import AppLayout from '@/layouts/AppLayout.vue'

export const NAV_GROUPS = [
  {
    key: 'dashboard',
    title: '工作台',
    items: [
      { path: '/dashboard', title: '首页概览', icon: 'Odometer' }
    ]
  },
  {
    key: 'production',
    title: '生产管理',
    items: [
      { path: '/production/bom', title: 'BOM 表清单', icon: 'Document' },
      { path: '/production/materials', title: '物料中心', icon: 'Box' },
      { path: '/production/plans', title: '生产计划', icon: 'Calendar' },
      { path: '/production/outsource', title: '委外加工单', icon: 'Operation' },
      { path: '/production/qc', title: '质检管理', icon: 'CircleCheck' }
    ]
  },
  {
    key: 'purchase',
    title: '采购管理',
    items: [
      { path: '/purchase/apply', title: '请购单', icon: 'Tickets' },
      { path: '/purchase/orders', title: '采购订单', icon: 'ShoppingCart' },
      { path: '/purchase/in', title: '采购入库', icon: 'Download' },
      { path: '/purchase/back', title: '采购退货', icon: 'RefreshLeft' },
      { path: '/purchase/suppliers', title: '供应商管理', icon: 'OfficeBuilding' }
    ]
  },
  {
    key: 'warehouse',
    title: '仓库管理',
    items: [
      { path: '/warehouse/depots', title: '仓库列表', icon: 'House' },
      { path: '/warehouse/locations', title: '货架管理', icon: 'Grid' },
      { path: '/warehouse/other-in', title: '入库记录', icon: 'BottomRight' },
      { path: '/warehouse/other-out', title: '出库记录', icon: 'TopRight' },
      { path: '/warehouse/allocation', title: '仓库调拨', icon: 'Sort' },
      { path: '/warehouse/assemble', title: '组装加工单', icon: 'Files' }
    ]
  },
  {
    key: 'sales',
    title: '销售管理',
    items: [
      { path: '/sales/orders', title: '销售订单', icon: 'Notebook' },
      { path: '/sales/out', title: '销售出库', icon: 'Upload' },
      { path: '/sales/back', title: '销售退货', icon: 'Back' },
      { path: '/sales/customers', title: '客户管理', icon: 'User' }
    ]
  },
  {
    key: 'material',
    title: '商品管理',
    items: [
      { path: '/material/list', title: '商品列表', icon: 'Goods' },
      { path: '/material/categories', title: '商品类别', icon: 'FolderOpened' },
      { path: '/material/units', title: '计量单位', icon: 'ScaleToOriginal' },
      { path: '/material/attributes', title: '商品规格属性', icon: 'PriceTag' }
    ]
  },
  {
    key: 'finance',
    title: '财务管理',
    items: [
      { path: '/finance/accounts', title: '资金账户与流水', icon: 'Wallet' },
      { path: '/finance/money-in', title: '应收与客户收款', icon: 'Coin' },
      { path: '/finance/money-out', title: '应付与供应商付款', icon: 'CreditCard' },
      { path: '/finance/item-out', title: '费用与其它收支', icon: 'Memo' }
    ]
  },
  {
    key: 'report',
    title: '报表查询',
    items: [
      { path: '/report/material-stock', title: '实时库存', icon: 'DataLine' },
      { path: '/report/stock-warning', title: '库存预警', icon: 'Warning' },
      { path: '/report/in-out-stock', title: '进销存统计', icon: 'TrendCharts' },
      { path: '/report/buy-in', title: '采购统计', icon: 'Histogram' },
      { path: '/report/sale-out', title: '销售统计', icon: 'DataAnalysis' },
      { path: '/report/vendor-account', title: '供应商对账', icon: 'DocumentChecked' },
      { path: '/report/customer-account', title: '客户对账', icon: 'UserFilled' },
      { path: '/report/account', title: '账户统计', icon: 'PieChart' },
      { path: '/report/in-detail', title: '入库明细', icon: 'List' },
      { path: '/report/out-detail', title: '出库明细', icon: 'Tickets' },
      { path: '/report/allocation-detail', title: '调拨明细', icon: 'Switch' },
      { path: '/report/in-count', title: '入库汇总', icon: 'Collection' },
      { path: '/report/out-count', title: '出库汇总', icon: 'Files' }
    ]
  },
  {
    key: 'system',
    title: '系统管理',
    items: [
      { path: '/system/users', title: '用户管理', icon: 'Avatar' },
      { path: '/system/roles', title: '角色管理', icon: 'Key' },
      { path: '/system/orgs', title: '部门管理', icon: 'Guide' },
      { path: '/system/persons', title: '经手人管理', icon: 'Postcard' },
      { path: '/system/config', title: '系统配置', icon: 'Setting' },
      { path: '/system/platform', title: '平台配置', icon: 'Tools' },
      { path: '/system/dicts', title: '字典管理', icon: 'Reading' },
      { path: '/system/logs', title: '日志管理', icon: 'Clock' }
    ]
  }
]

const routes = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, title: '登录' }
  },
  {
    path: '/',
    component: AppLayout,
    redirect: '/dashboard',
    children: [
      { path: 'dashboard', name: 'Dashboard', component: () => import('@/views/DashboardView.vue'), meta: { title: '首页概览', group: '工作台' } },

      // Production
      { path: 'production/bom', name: 'BomList', component: () => import('@/views/production/BomListView.vue'), meta: { title: 'BOM 表清单', group: '生产管理' } },
      { path: 'production/materials', name: 'MaterialPool', component: () => import('@/views/production/MaterialPoolView.vue'), meta: { title: '物料中心', group: '生产管理' } },
      { path: 'production/plans', name: 'ProductionPlans', component: () => import('@/views/production/ProductionPlanView.vue'), meta: { title: '生产计划', group: '生产管理' } },
      { path: 'production/outsource', name: 'OutsourceOrders', component: () => import('@/views/production/OutsourceOrderView.vue'), meta: { title: '委外加工单', group: '生产管理' } },
      { path: 'production/qc', name: 'QualityInspection', component: () => import('@/views/production/QualityInspectionView.vue'), meta: { title: '质检管理', group: '生产管理' } },

      // Purchase
      { path: 'purchase/apply', name: 'PurchaseApply', component: () => import('@/views/purchase/PurchaseApplyView.vue'), meta: { title: '请购单', group: '采购管理' } },
      { path: 'purchase/orders', name: 'PurchaseOrders', component: () => import('@/views/purchase/PurchaseOrderView.vue'), meta: { title: '采购订单', group: '采购管理' } },
      { path: 'purchase/in', name: 'PurchaseIn', component: () => import('@/views/purchase/PurchaseInView.vue'), meta: { title: '采购入库', group: '采购管理' } },
      { path: 'purchase/back', name: 'PurchaseBack', component: () => import('@/views/purchase/PurchaseBackView.vue'), meta: { title: '采购退货', group: '采购管理' } },
      { path: 'purchase/suppliers', name: 'Suppliers', component: () => import('@/views/purchase/SupplierView.vue'), meta: { title: '供应商管理', group: '采购管理' } },

      // Warehouse
      { path: 'warehouse/depots', name: 'Depots', component: () => import('@/views/warehouse/DepotListView.vue'), meta: { title: '仓库列表', group: '仓库管理' } },
      { path: 'warehouse/locations', name: 'DepotLocations', component: () => import('@/views/warehouse/DepotLocationView.vue'), meta: { title: '货架管理', group: '仓库管理' } },
      { path: 'warehouse/other-in', name: 'OtherIn', component: () => import('@/views/warehouse/StockVoucherView.vue'), props: { mode: 'OTHER_IN' }, meta: { title: '入库记录', group: '仓库管理' } },
      { path: 'warehouse/other-out', name: 'OtherOut', component: () => import('@/views/warehouse/StockVoucherView.vue'), props: { mode: 'OTHER_OUT' }, meta: { title: '出库记录', group: '仓库管理' } },
      { path: 'warehouse/allocation', name: 'Allocation', component: () => import('@/views/warehouse/StockVoucherView.vue'), props: { mode: 'ALLOCATION' }, meta: { title: '仓库调拨', group: '仓库管理' } },
      { path: 'warehouse/assemble', name: 'Assemble', component: () => import('@/views/warehouse/StockVoucherView.vue'), props: { mode: 'ASSEMBLE' }, meta: { title: '组装加工单', group: '仓库管理' } },

      // Sales
      { path: 'sales/orders', name: 'SaleOrders', component: () => import('@/views/sales/SaleOrderView.vue'), meta: { title: '销售订单', group: '销售管理' } },
      { path: 'sales/out', name: 'SaleOut', component: () => import('@/views/sales/SaleBillView.vue'), props: { mode: 'SALE_OUT' }, meta: { title: '销售出库', group: '销售管理' } },
      { path: 'sales/back', name: 'SaleBack', component: () => import('@/views/sales/SaleBillView.vue'), props: { mode: 'SALE_BACK' }, meta: { title: '销售退货', group: '销售管理' } },
      { path: 'sales/customers', name: 'Customers', component: () => import('@/views/sales/CustomerView.vue'), meta: { title: '客户管理', group: '销售管理' } },

      // Goods Management
      { path: 'material/list', name: 'MaterialList', component: () => import('@/views/material/MaterialListView.vue'), meta: { title: '商品列表', group: '商品管理' } },
      { path: 'material/categories', name: 'MaterialCategories', component: () => import('@/views/material/MaterialMetaView.vue'), props: { mode: 'CATEGORY' }, meta: { title: '商品类别', group: '商品管理' } },
      { path: 'material/units', name: 'MaterialUnits', component: () => import('@/views/material/MaterialMetaView.vue'), props: { mode: 'UNIT' }, meta: { title: '计量单位', group: '商品管理' } },
      { path: 'material/attributes', name: 'MaterialAttributes', component: () => import('@/views/material/MaterialMetaView.vue'), props: { mode: 'ATTRIBUTE' }, meta: { title: '商品规格属性', group: '商品管理' } },

      // Finance
      { path: 'finance/accounts', name: 'FinanceAccounts', component: () => import('@/views/finance/AccountListView.vue'), meta: { title: '资金账户与流水', group: '财务管理' } },
      { path: 'finance/money-in', name: 'FinanceMoneyIn', component: () => import('@/views/finance/FinanceBillView.vue'), props: { mode: 'MONEY_IN' }, meta: { title: '应收与客户收款', group: '财务管理' } },
      { path: 'finance/money-out', name: 'FinanceMoneyOut', component: () => import('@/views/finance/FinanceBillView.vue'), props: { mode: 'MONEY_OUT' }, meta: { title: '应付与供应商付款', group: '财务管理' } },
      { path: 'finance/item-out', name: 'FinanceItemOut', component: () => import('@/views/finance/FinanceBillView.vue'), props: { mode: 'ITEM_OUT' }, meta: { title: '费用与其它收支', group: '财务管理' } },

      // Reports (13 reports)
      { path: 'report/material-stock', name: 'RptMaterialStock', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'MATERIAL_STOCK' }, meta: { title: '实时库存', group: '报表查询' } },
      { path: 'report/stock-warning', name: 'RptStockWarning', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'STOCK_WARNING' }, meta: { title: '库存预警', group: '报表查询' } },
      { path: 'report/in-out-stock', name: 'RptInOutStock', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'IN_OUT_STOCK' }, meta: { title: '进销存统计', group: '报表查询' } },
      { path: 'report/buy-in', name: 'RptBuyIn', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'BUY_IN' }, meta: { title: '采购统计', group: '报表查询' } },
      { path: 'report/sale-out', name: 'RptSaleOut', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'SALE_OUT' }, meta: { title: '销售统计', group: '报表查询' } },
      { path: 'report/vendor-account', name: 'RptVendorAccount', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'VENDOR_ACCOUNT' }, meta: { title: '供应商对账', group: '报表查询' } },
      { path: 'report/customer-account', name: 'RptCustomerAccount', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'CUSTOMER_ACCOUNT' }, meta: { title: '客户对账', group: '报表查询' } },
      { path: 'report/account', name: 'RptAccount', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'ACCOUNT_REPORT' }, meta: { title: '账户统计', group: '报表查询' } },
      { path: 'report/in-detail', name: 'RptInDetail', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'IN_DETAIL' }, meta: { title: '入库明细', group: '报表查询' } },
      { path: 'report/out-detail', name: 'RptOutDetail', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'OUT_DETAIL' }, meta: { title: '出库明细', group: '报表查询' } },
      { path: 'report/allocation-detail', name: 'RptAllocationDetail', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'ALLOCATION_DETAIL' }, meta: { title: '调拨明细', group: '报表查询' } },
      { path: 'report/in-count', name: 'RptInCount', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'IN_MATERIAL_COUNT' }, meta: { title: '入库汇总', group: '报表查询' } },
      { path: 'report/out-count', name: 'RptOutCount', component: () => import('@/views/report/ReportCenterView.vue'), props: { reportKey: 'OUT_MATERIAL_COUNT' }, meta: { title: '出库汇总', group: '报表查询' } },

      // System (8 pages)
      { path: 'system/users', name: 'SysUsers', component: () => import('@/views/system/SystemModuleView.vue'), props: { moduleKey: 'USER' }, meta: { title: '用户管理', group: '系统管理' } },
      { path: 'system/roles', name: 'SysRoles', component: () => import('@/views/system/SystemModuleView.vue'), props: { moduleKey: 'ROLE' }, meta: { title: '角色管理', group: '系统管理' } },
      { path: 'system/orgs', name: 'SysOrgs', component: () => import('@/views/system/SystemModuleView.vue'), props: { moduleKey: 'ORG' }, meta: { title: '部门管理', group: '系统管理' } },
      { path: 'system/persons', name: 'SysPersons', component: () => import('@/views/system/SystemModuleView.vue'), props: { moduleKey: 'PERSON' }, meta: { title: '经手人管理', group: '系统管理' } },
      { path: 'system/config', name: 'SysConfig', component: () => import('@/views/system/SystemModuleView.vue'), props: { moduleKey: 'SYS_CONFIG' }, meta: { title: '系统配置', group: '系统管理' } },
      { path: 'system/platform', name: 'SysPlatform', component: () => import('@/views/system/SystemModuleView.vue'), props: { moduleKey: 'PLATFORM_CONFIG' }, meta: { title: '平台配置', group: '系统管理' } },
      { path: 'system/dicts', name: 'SysDicts', component: () => import('@/views/system/SystemModuleView.vue'), props: { moduleKey: 'DICT' }, meta: { title: '字典管理', group: '系统管理' } },
      { path: 'system/logs', name: 'SysLogs', component: () => import('@/views/system/SystemModuleView.vue'), props: { moduleKey: 'LOG' }, meta: { title: '日志管理', group: '系统管理' } }
    ]
  },
  { path: '/:pathMatch(.*)*', redirect: '/dashboard' }
]

const router = createRouter({
  history: createWebHashHistory(),
  routes
})

router.beforeEach((to) => {
  if (to.meta?.public) {
    return true
  }
  if (!getToken()) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  return true
})

export default router
