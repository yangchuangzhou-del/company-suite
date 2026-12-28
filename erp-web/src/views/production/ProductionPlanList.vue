<template>
  <a-row :gutter="16">
    <a-col :md="24">
      <a-card :bordered="false">
        <!-- 顶部筛选与操作栏 -->
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 14px;">
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
            <a-input-search
              v-model="filters.q"
              placeholder="搜生产单号 / 计划名称 / BOM名称 / 商品"
              style="width: 260px;"
              allowClear
              @search="onSearch"
            />
            <a-select v-model="filters.status" style="width: 120px;" allowClear placeholder="全部状态" @change="onSearch">
              <a-select-option value="">全部状态</a-select-option>
              <a-select-option value="PENDING">待生产</a-select-option>
              <a-select-option value="IN_PROGRESS">生产中</a-select-option>
              <a-select-option value="COMPLETED">已完工</a-select-option>
              <a-select-option value="CANCELLED">已取消</a-select-option>
            </a-select>
            <a-range-picker v-model="dateRange" style="width: 230px;" @change="onSearch" />
            <a-button icon="search" type="primary" ghost @click="onSearch">查询</a-button>
            <a-button icon="reload" @click="resetFilters">重置</a-button>
          </div>
          <div>
            <a-button type="primary" icon="plus" @click="openCreateDrawer">新增生产计划</a-button>
          </div>
        </div>

        <!-- 生产记录列表（默认 20 条/页） -->
        <a-table
          :columns="columns"
          :dataSource="planList"
          :loading="listLoading"
          rowKey="id"
          size="middle"
          bordered
          :scroll="{ x: 1080 }"
          :pagination="pagination"
          @change="onTableChange"
        >
          <span slot="seqSlot" slot-scope="t, r, i">
            {{ (pagination.current - 1) * pagination.pageSize + i + 1 }}
          </span>
          <div slot="bomSlot" slot-scope="t, r">
            <div style="font-weight: 600;">{{ r.bom_name }}</div>
            <div v-if="r.material_bar_code" style="font-size: 12px; color: #64748b;">
              <a-tag color="green" style="font-size: 11px;">{{ r.material_bar_code }}</a-tag>{{ r.material_name }}
            </div>
          </div>
          <span slot="qtySlot" slot-scope="t">
            <b style="color: #1890ff; font-size: 14px;">{{ t }}</b> 套
          </span>
          <div slot="costSlot" slot-scope="t, r">
            <div style="font-weight: 700; color: #15803d;">总计 ¥{{ fmt(r.total_est_cost, 2) }}</div>
            <div style="font-size: 12px; color: #64748b;">单套 ¥{{ fmt(r.unit_bom_cost, 4) }}</div>
          </div>
          <span slot="statusSlot" slot-scope="t">
            <a-tag v-if="t === 'PENDING'" color="blue">待生产</a-tag>
            <a-tag v-else-if="t === 'IN_PROGRESS'" color="orange">生产中</a-tag>
            <a-tag v-else-if="t === 'COMPLETED'" color="green">已完工</a-tag>
            <a-tag v-else-if="t === 'CANCELLED'">已取消</a-tag>
            <a-tag v-else>{{ t }}</a-tag>
          </span>
          <div slot="applySlot" slot-scope="t, r">
            <template v-if="r.apply_bill_no">
              <div>
                <a @click="$router.push({ path: '/bill/purchase_apply', query: { number: r.apply_bill_no } })">{{ r.apply_bill_no }}</a>
              </div>
              <div v-if="r.procurement_chain && (r.procurement_chain.po_bills.length || r.procurement_chain.in_bills.length || r.procurement_chain.back_bills.length)" style="margin-top: 2px; font-size: 11px;">
                <a v-if="r.procurement_chain.po_bills.length" style="margin-right: 6px; color: #1890ff;" @click="$router.push({ path: '/bill/purchase_order', query: { linkApply: r.apply_bill_no } })">采购单({{ r.procurement_chain.po_bills.length }})</a>
                <a v-if="r.procurement_chain.in_bills.length" style="margin-right: 6px; color: #15803d;" @click="$router.push({ path: '/bill/purchase_in', query: r.procurement_chain.in_bills.length === 1 ? { number: r.procurement_chain.in_bills[0].number } : { linkApply: r.apply_bill_no } })">入库({{ r.procurement_chain.in_bills.length }})</a>
                <a v-if="r.procurement_chain.back_bills.length" style="color: #dc2626;" @click="$router.push({ path: '/bill/purchase_back', query: r.procurement_chain.back_bills.length === 1 ? { number: r.procurement_chain.back_bills[0].number } : {} })">退货({{ r.procurement_chain.back_bills.length }})</a>
              </div>
            </template>
            <span v-else style="color: #94a3b8; font-size: 12px;">库存充足/未请购</span>
          </div>
          <span slot="opSlot" slot-scope="t, r">
            <a @click="openDetailDrawer(r.id)">详情</a>
            <a-divider type="vertical" />
            <a style="color: #15803d; font-weight: 500;" @click="goOutsourceFromPlan(r)">转委外发料</a>
            <a-divider type="vertical" />
            <a-dropdown>
              <a>状态 <a-icon type="down" /></a>
              <a-menu slot="overlay" @click="({ key }) => changeStatus(r.id, key)">
                <a-menu-item key="PENDING">待生产</a-menu-item>
                <a-menu-item key="IN_PROGRESS">生产中</a-menu-item>
                <a-menu-item key="COMPLETED">已完工</a-menu-item>
                <a-menu-item key="CANCELLED">已取消</a-menu-item>
              </a-menu>
            </a-dropdown>
            <a-divider type="vertical" />
            <a-popconfirm title="确定将这条生产计划置为失效吗？" @confirm="removePlan(r.id)">
              <a style="color: #ff4d4f;">失效</a>
            </a-popconfirm>
          </span>
        </a-table>
      </a-card>
    </a-col>

    <!-- 新增生产计划抽屉 -->
    <a-drawer
      title="新增生产计划（选择 BOM 清单并快照物料需求与价格）"
      :visible="createVisible"
      width="90%"
      :maskClosable="false"
      @close="createVisible = false"
    >
      <a-row :gutter="12" style="margin-bottom: 12px;">
        <a-col :md="8" :sm="24">
          <div class="lbl">1. 选择 BOM 清单 *</div>
          <a-select
            showSearch
            v-model="createForm.bom_id"
            placeholder="请选择 BOM 清单"
            style="width: 100%;"
            :filterOption="(inp, opt) => opt.componentOptions.children[0].text.toLowerCase().indexOf((inp || '').toLowerCase()) >= 0"
            @change="onBomSelected"
          >
            <a-select-option v-for="b in bomList" :key="b.id" :value="b.id">
              {{ b.bom_name }} {{ b.material_bar_code ? '[' + b.material_bar_code + ']' : '' }}
            </a-select-option>
          </a-select>
        </a-col>
        <a-col :md="4" :sm="12">
          <div class="lbl">2. 计划生产数量 (套) *</div>
          <a-input-number
            v-model="createForm.plan_qty"
            :min="1"
            :step="50"
            :precision="0"
            style="width: 100%;"
          />
        </a-col>
        <a-col :md="6" :sm="12">
          <div class="lbl">生产计划名称（选填，留空自动生成）</div>
          <a-input v-model="createForm.plan_name" placeholder="例如：12月第一批生产" />
        </a-col>
        <a-col :md="6" :sm="24">
          <div class="lbl">备注（选填）</div>
          <a-input v-model="createForm.notes" placeholder="生产批次说明 / 交期要求" />
        </a-col>
      </a-row>

      <!-- 实时汇总条 -->
      <div v-if="selectedBom" class="sum-strip">
        <div class="sum-box">
          <div class="s-t">计划生产数量</div>
          <div class="s-v">{{ Number(createForm.plan_qty || 0) }} 套</div>
        </div>
        <div class="sum-box">
          <div class="s-t">所需物料 / 成本项总数</div>
          <div class="s-v" style="color: #334155;">{{ previewRows.length }} 项</div>
        </div>
        <div class="sum-box">
          <div class="s-t">单套 BOM 成本</div>
          <div class="s-v" style="color: #1890ff;">¥{{ fmt(previewSummary.unitCost, 4) }}</div>
        </div>
        <div class="sum-box" style="background: #f0fdf4; border-color: #bbf7d0;">
          <div class="s-t">本次生产理论料费成本</div>
          <div class="s-v" style="color: #15803d;">¥{{ fmt(previewSummary.totalCost, 2) }}</div>
        </div>
        <div class="sum-box" style="background: #eff6ff; border-color: #bfdbfe;">
          <div class="s-t">本次整包请购预估资金（扣库存）</div>
          <div class="s-v" style="color: #1d4ed8;">¥{{ fmt(previewSummary.netPurchaseCost, 2) }}</div>
        </div>
      </div>

      <!-- 所需物料及价格实时预览表（含最小采购包装 MPQ 整包计算） -->
      <a-spin :spinning="loadingBom">
        <a-table
          v-if="selectedBom"
          :columns="matPreviewCols"
          :dataSource="previewRows"
          :rowKey="(r, i) => r.id || ('p_' + i)"
          size="small"
          bordered
          :scroll="{ x: 1480, y: 400 }"
          :pagination="false"
        >
          <span slot="scopeSlot" slot-scope="t">
            <a-tag :color="t === 'EXCLUSIVE' ? 'orange' : 'blue'">{{ t === 'EXCLUSIVE' ? '专属成本' : '通用物料' }}</a-tag>
          </span>
          <span slot="mpqSlot" slot-scope="t, r">
            <a-tag v-if="Number(r.pack_qty || 1) > 1" color="purple" style="margin: 0;">
              {{ Number(r.pack_qty) }}/{{ r.pack_unit || '盘' }}
            </a-tag>
            <span v-else style="color: #94a3b8;">1/{{ r.unit || 'PCS' }}</span>
          </span>
          <span slot="reqSlot" slot-scope="t"><b style="color: #1890ff;">{{ Math.ceil(Number(t || 0)) }}</b></span>
          <span slot="stockSlot" slot-scope="t, r">
            <b :style="{ color: Number(r.live_stock || 0) >= Number(r.calc_req_qty || 0) ? '#15803d' : '#dc2626' }">
              {{ Math.floor(Number(r.live_stock || 0)) }}
            </b>
          </span>
          <span slot="shortageSlot" slot-scope="t">
            <b :style="{ color: Number(t || 0) > 0 ? '#dc2626' : '#94a3b8' }">{{ Number(t || 0) }}</b>
          </span>
          <span slot="buySlot" slot-scope="t, r">
            <template v-if="Number(r.calc_buy_qty || 0) > 0">
              <b style="color: #1d4ed8;">{{ r.calc_buy_qty }}</b>
              <span v-if="Number(r.pack_qty || 1) > 1" style="font-size: 11px; color: #7c3aed; margin-left: 3px;">
                ({{ r.calc_buy_packs }}{{ r.pack_unit || '盘' }})
              </span>
            </template>
            <span v-else style="color: #94a3b8;">0</span>
          </span>
          <span slot="surplusSlot" slot-scope="t">
            <span v-if="Number(t || 0) > 0" style="color: #0284c7; font-weight: 500;">+{{ t }}</span>
            <span v-else style="color: #cbd5e1;">0</span>
          </span>
          <span slot="priceSlot" slot-scope="t">¥{{ fmt(t, 6) }}</span>
          <span slot="subSlot" slot-scope="t"><b style="color: #15803d;">¥{{ fmt(t, 2) }}</b></span>
        </a-table>
        <a-empty v-else description="请先在上方选择一个 BOM 清单，系统将自动列出所需材料与实时价格" style="padding: 60px 0;" />
      </a-spin>

      <div style="margin-top: 16px; display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap;">
        <a-button @click="createVisible = false">取消</a-button>
        <a-button icon="file-add" :disabled="!selectedBom" :loading="submitting" @click="submitCreatePlan('FULL_REQ')">
          按所需净需求整包生成请购单 (¥{{ fmt(previewSummary.fullBuyCost, 2) }})
        </a-button>
        <a-button type="primary" icon="check" :disabled="!selectedBom" :loading="submitting" @click="submitCreatePlan('NET_SHORTAGE')">
          按净缺口整包生成请购单（扣库存 ¥{{ fmt(previewSummary.netPurchaseCost, 2) }}）
        </a-button>
      </div>
    </a-drawer>

    <!-- 生产计划详情抽屉 -->
    <a-drawer
      :visible="detailVisible"
      width="88%"
      @close="detailVisible = false"
    >
      <a-spin :spinning="loadingDetail">
        <div v-if="detailPlan">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; flex-wrap: wrap; gap: 8px;">
            <div style="font-size: 16px; font-weight: 700; color: #0f172a;">
              {{ detailPlan.plan_no }} — {{ detailPlan.plan_name }}
            </div>
            <div style="display: flex; gap: 8px;">
              <a-button icon="printer" @click="printPickingList">打印备料清单</a-button>
              <a-button type="primary" icon="export" @click="goOutsourceFromPlan(detailPlan)">转委外加工单（发料给贴片厂）</a-button>
            </div>
          </div>
          <div class="sum-strip">
            <div class="sum-box">
              <div class="s-t">关联 BOM 清单</div>
              <div class="s-v" style="font-size: 15px; color: #334155;">{{ detailPlan.bom_name }}</div>
            </div>
            <div class="sum-box">
              <div class="s-t">计划生产数量</div>
              <div class="s-v">{{ detailPlan.plan_qty }} 套</div>
            </div>
            <div class="sum-box">
              <div class="s-t">单套成本</div>
              <div class="s-v" style="color: #1890ff;">¥{{ fmt(detailPlan.unit_bom_cost, 4) }}</div>
            </div>
            <div class="sum-box" style="background: #f0fdf4; border-color: #bbf7d0;">
              <div class="s-t">总成本</div>
              <div class="s-v" style="color: #15803d;">¥{{ fmt(detailPlan.total_est_cost, 2) }}</div>
            </div>
          </div>

          <div v-if="detailPlan.notes" style="margin-bottom: 10px; font-size: 13px; color: #475569;">
            备注：{{ detailPlan.notes }}
          </div>

          <a-table
            :columns="matSnapCols"
            :dataSource="detailPlan.items || []"
            rowKey="id"
            size="small"
            bordered
            :scroll="{ x: 1220, y: 420 }"
            :pagination="false"
          >
            <span slot="scopeSlot" slot-scope="t">
              <a-tag :color="t === 'EXCLUSIVE' ? 'orange' : 'blue'">{{ t === 'EXCLUSIVE' ? '专属成本' : '通用物料' }}</a-tag>
            </span>
            <span slot="reqSlot" slot-scope="t"><b style="color: #1890ff;">{{ Math.ceil(Number(t || 0)) }}</b></span>
            <span slot="priceSlot" slot-scope="t">¥{{ fmt(t, 6) }}</span>
            <span slot="subSlot" slot-scope="t"><b style="color: #15803d;">¥{{ fmt(t, 2) }}</b></span>
          </a-table>
        </div>
      </a-spin>
    </a-drawer>
  </a-row>
</template>

<script>
import Vue from 'vue'
import { bomErrMsg, bomHttp, fmtBomNum } from '@/utils/bomHttp'

export default {
  name: 'ProductionPlanList',
  data () {
    return {
      listLoading: false,
      planList: [],
      filters: { q: '', status: '' },
      dateRange: [],
      pagination: {
        current: 1,
        pageSize: 20,
        total: 0,
        showSizeChanger: true,
        pageSizeOptions: ['20', '50', '100'],
        showTotal: total => `共 ${total} 条生产记录`
      },

      bomList: [],
      createVisible: false,
      loadingBom: false,
      selectedBom: null,
      submitting: false,
      createForm: {
        bom_id: undefined,
        plan_qty: 100,
        plan_name: '',
        notes: ''
      },

      detailVisible: false,
      loadingDetail: false,
      detailPlan: null,

      columns: [
        { title: '序号', key: 'seq', width: 56, align: 'center', scopedSlots: { customRender: 'seqSlot' } },
        { title: '生产单号', dataIndex: 'plan_no', width: 155 },
        { title: '生产计划名称', dataIndex: 'plan_name', width: 185 },
        { title: '关联 BOM / 绑定商品', key: 'bom', width: 210, scopedSlots: { customRender: 'bomSlot' } },
        { title: '计划生产数量', dataIndex: 'plan_qty', width: 115, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
        { title: '预估物料成本', key: 'cost', width: 145, align: 'right', scopedSlots: { customRender: 'costSlot' } },
        { title: '状态', dataIndex: 'status', width: 95, align: 'center', scopedSlots: { customRender: 'statusSlot' } },
        { title: '关联请购 / 采购进度', key: 'apply', width: 205, scopedSlots: { customRender: 'applySlot' } },
        { title: '创建时间', dataIndex: 'create_time', width: 160 },
        { title: '操作', key: 'op', width: 245, align: 'center', fixed: 'right', scopedSlots: { customRender: 'opSlot' } }
      ],
      matPreviewCols: [
        { title: '序号', key: 'seq', width: 50, align: 'center', customRender: (t, r, i) => i + 1 },
        { title: '类型', dataIndex: 'item_scope', width: 84, align: 'center', scopedSlots: { customRender: 'scopeSlot' } },
        { title: '名称', dataIndex: 'part_name', width: 105 },
        { title: '规格', dataIndex: 'spec', width: 160 },
        { title: '最小包装', key: 'mpq', width: 96, align: 'center', scopedSlots: { customRender: 'mpqSlot' } },
        { title: '单套用量', dataIndex: 'unit_qty', width: 76, align: 'right' },
        { title: '损耗%', dataIndex: 'loss_rate', width: 66, align: 'right' },
        { title: '生产净需求', dataIndex: 'calc_req_qty', width: 95, align: 'right', scopedSlots: { customRender: 'reqSlot' } },
        { title: '全厂库存', dataIndex: 'live_stock', width: 88, align: 'right', scopedSlots: { customRender: 'stockSlot' } },
        { title: '净缺口', dataIndex: 'calc_shortage', width: 80, align: 'right', scopedSlots: { customRender: 'shortageSlot' } },
        { title: '建议请购数', dataIndex: 'calc_buy_qty', width: 118, align: 'right', scopedSlots: { customRender: 'buySlot' } },
        { title: '预计结余', dataIndex: 'calc_surplus', width: 84, align: 'right', scopedSlots: { customRender: 'surplusSlot' } },
        { title: '单价(¥)', dataIndex: 'calc_unit_price', width: 100, align: 'right', scopedSlots: { customRender: 'priceSlot' } },
        { title: '理论料费(¥)', dataIndex: 'calc_subtotal', width: 105, align: 'right', scopedSlots: { customRender: 'subSlot' } }
      ],
      matSnapCols: [
        { title: '序号', key: 'seq', width: 50, align: 'center', customRender: (t, r, i) => i + 1 },
        { title: '类型', dataIndex: 'item_scope', width: 88, align: 'center', scopedSlots: { customRender: 'scopeSlot' } },
        { title: '名称', dataIndex: 'part_name', width: 110 },
        { title: '规格', dataIndex: 'spec', width: 170 },
        { title: '位号', dataIndex: 'designator', width: 105 },
        { title: '封装', dataIndex: 'footprint', width: 95 },
        { title: '供应商', dataIndex: 'supplier_name', width: 120 },
        { title: '单套用量', dataIndex: 'unit_qty', width: 82, align: 'right' },
        { title: '损耗%', dataIndex: 'loss_rate', width: 72, align: 'right' },
        { title: '所需总数量', dataIndex: 'req_qty', width: 105, align: 'right', scopedSlots: { customRender: 'reqSlot' } },
        { title: '单价(¥)', dataIndex: 'unit_price', width: 105, align: 'right', scopedSlots: { customRender: 'priceSlot' } },
        { title: '小计金额(¥)', dataIndex: 'subtotal_amount', width: 115, align: 'right', scopedSlots: { customRender: 'subSlot' } }
      ]
    }
  },
  computed: {
    previewRows () {
      if (!this.selectedBom || !this.selectedBom.items) return []
      const qty = Math.max(1, Number(this.createForm.plan_qty || 1))
      const calcMpq = (need, pq, moq) => {
        if (need <= 0) return { buy: 0, packs: 0, surplus: 0 }
        const p = Math.max(1, Number(pq || 1))
        const m = Math.max(0, Number(moq || 0))
        if (p <= 1) {
          const b = Math.ceil(Math.max(need, m))
          return { buy: b, packs: Math.ceil(b / p), surplus: Math.max(0, b - need) }
        }
        const packs = Math.ceil(Math.max(need, m) / p)
        const b = packs * p
        return { buy: b, packs, surplus: Math.max(0, b - need) }
      }
      return this.selectedBom.items
        .filter(it => String(it.supply_status || 'NORMAL').toUpperCase() !== 'DNP')
        .map(it => {
          const uq = Math.max(1, Math.ceil(Number(it.unit_qty || 1)))
          const loss = Math.max(0, Number(it.loss_rate || 0))
          const req = Math.ceil(qty * uq * (1 + loss / 100))
          const up = Number(it.unit_price || 0) > 0 ? Number(it.unit_price) : Number(it.tax_excl_unit_price || 0)
          const stk = Math.max(0, Math.floor(Number(it.live_stock || 0)))
          const shortage = Math.max(0, req - stk)
          const isExclusive = String(it.item_scope || 'SHARED').toUpperCase() === 'EXCLUSIVE'
          const netMpq = isExclusive ? { buy: 0, packs: 0, surplus: 0 } : calcMpq(shortage, it.pack_qty, it.moq)
          const fullMpq = isExclusive ? { buy: 0, packs: 0, surplus: 0 } : calcMpq(req, it.pack_qty, it.moq)
          return {
            ...it,
            calc_req_qty: req,
            calc_shortage: isExclusive ? 0 : shortage,
            calc_buy_qty: netMpq.buy,
            calc_buy_packs: netMpq.packs,
            calc_surplus: netMpq.surplus,
            calc_full_buy_qty: fullMpq.buy,
            calc_unit_price: up,
            calc_subtotal: req * up
          }
        })
    },
    previewSummary () {
      const qty = Math.max(1, Number(this.createForm.plan_qty || 1))
      const totalCost = this.previewRows.reduce((s, r) => s + Number(r.calc_subtotal || 0), 0)
      const netPurchaseCost = this.previewRows.reduce((s, r) => s + Number(r.calc_buy_qty || 0) * Number(r.calc_unit_price || 0), 0)
      const fullBuyCost = this.previewRows.reduce((s, r) => s + Number(r.calc_full_buy_qty || 0) * Number(r.calc_unit_price || 0), 0)
      return { totalCost, netPurchaseCost, fullBuyCost, unitCost: totalCost / qty }
    }
  },
  created () {
    this.loadPlans()
    this.loadBoms()
  },
  methods: {
    fmt (v, d) { return fmtBomNum(v, d) },
    applyStatusText (st) {
      return { '0': '未审核', '1': '已审核', '2': '完成采购', '3': '部分采购', '9': '审核中' }[String(st || '')] || '未审核'
    },
    applyStatusColor (st) {
      return { '0': 'red', '1': 'green', '2': 'cyan', '3': 'blue', '9': 'orange' }[String(st || '')] || 'default'
    },
    loadBoms () {
      bomHttp.get('/api/erp-bom').then(r => {
        this.bomList = (r.data && r.data.items) || []
      }).catch(() => {})
    },
    loadPlans () {
      this.listLoading = true
      const params = {
        q: this.filters.q || '',
        status: this.filters.status || '',
        page: this.pagination.current,
        page_size: this.pagination.pageSize
      }
      if (this.dateRange && this.dateRange.length === 2 && this.dateRange[0] && this.dateRange[1]) {
        params.date_from = this.dateRange[0].format('YYYY-MM-DD')
        params.date_to = this.dateRange[1].format('YYYY-MM-DD')
      }
      bomHttp.get('/api/erp-bom/production-plans', { params })
        .then(r => {
          const d = r.data || {}
          this.planList = d.items || []
          this.pagination = {
            ...this.pagination,
            total: Number(d.total || 0),
            current: Number(d.page || this.pagination.current),
            pageSize: Number(d.page_size || this.pagination.pageSize)
          }
        })
        .catch(e => this.$message.error(bomErrMsg(e, '加载生产记录失败')))
        .finally(() => { this.listLoading = false })
    },
    onSearch () {
      this.pagination.current = 1
      this.loadPlans()
    },
    resetFilters () {
      this.filters = { q: '', status: '' }
      this.dateRange = []
      this.pagination.current = 1
      this.loadPlans()
    },
    onTableChange (pag) {
      this.pagination.current = pag.current
      this.pagination.pageSize = pag.pageSize
      this.loadPlans()
    },
    openCreateDrawer () {
      this.loadBoms()
      this.createForm = { bom_id: undefined, plan_qty: 100, plan_name: '', notes: '' }
      this.selectedBom = null
      this.createVisible = true
    },
    onBomSelected (bomId) {
      if (!bomId) {
        this.selectedBom = null
        return
      }
      this.loadingBom = true
      bomHttp.get('/api/erp-bom/' + bomId)
        .then(r => { this.selectedBom = r.data })
        .catch(e => this.$message.error(bomErrMsg(e, '读取 BOM 清单失败')))
        .finally(() => { this.loadingBom = false })
    },
    submitCreatePlan (applyMode = 'NET_SHORTAGE') {
      if (!this.createForm.bom_id) {
        this.$message.warning('请先选择 BOM 清单')
        return
      }
      if (!this.createForm.plan_qty || Number(this.createForm.plan_qty) < 1) {
        this.$message.warning('请输入大于 0 的生产数量')
        return
      }
      this.submitting = true
      bomHttp.post('/api/erp-bom/production-plans', {
        bom_id: Number(this.createForm.bom_id),
        plan_qty: Math.round(Number(this.createForm.plan_qty)),
        plan_name: (this.createForm.plan_name || '').trim(),
        notes: (this.createForm.notes || '').trim(),
        auto_generate_purchase: true,
        purchase_apply_mode: applyMode
      }).then(r => {
        const d = r.data || {}
        const ap = d.generated_purchase_apply
        if (ap && ap.bill_no) {
          this.$message.success('已生成生产计划 ' + d.plan_no + '，并自动生成原生请购单 ' + ap.bill_no + '（未审核 · 缺料 ' + ap.item_count + ' 项）', 5)
        } else {
          this.$message.success('已生成生产计划 ' + d.plan_no + '，ERP实时库存充足，无需生成请购单', 4)
        }
        this.createVisible = false
        this.pagination.current = 1
        this.loadPlans()
      }).catch(e => this.$message.error(bomErrMsg(e, '新增生产计划失败'))).finally(() => {
        this.submitting = false
      })
    },
    openDetailDrawer (planId) {
      this.detailVisible = true
      this.loadingDetail = true
      bomHttp.get('/api/erp-bom/production-plans/' + planId)
        .then(r => { this.detailPlan = r.data })
        .catch(e => this.$message.error(bomErrMsg(e, '读取生产计划详情失败')))
        .finally(() => { this.loadingDetail = false })
    },
    changeStatus (planId, status) {
      bomHttp.put('/api/erp-bom/production-plans/' + planId + '/status', { status })
        .then(() => {
          this.$message.success('生产状态已更新')
          this.loadPlans()
        })
        .catch(e => this.$message.error(bomErrMsg(e, '更新状态失败')))
    },
    removePlan (planId) {
      bomHttp.delete('/api/erp-bom/production-plans/' + planId)
        .then(() => {
          this.$message.success('已置为失效')
          this.loadPlans()
        })
        .catch(e => this.$message.error(bomErrMsg(e, '失效操作失败')))
    },
    goOutsourceFromPlan (plan) {
      if (!plan || !plan.id) return
      this.detailVisible = false
      this.$router.push({ path: '/production/outsource_order', query: { planId: String(plan.id) } })
    },
    printPickingList () {
      if (!this.detailPlan) return
      const p = this.detailPlan
      const items = (p.items || []).filter(it => it && it.item_scope !== 'EXCLUSIVE')
      const esc = v => String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      let companyName = '广东明燊智能信息技术有限公司'
      try {
        const saved = Vue.ls && Vue.ls.get('cs_erp_po_print_company_v1')
        if (saved && typeof saved === 'object' && saved.name) companyName = saved.name
      } catch (e) {}
      const rowsHtml = items.map((it, idx) => `
        <tr>
          <td style="text-align:center;">${idx + 1}</td>
          <td style="text-align:center;font-weight:700;">${esc(it.shelf_position || '-')}</td>
          <td>${esc(it.part_name || '-')}</td>
          <td>${esc(it.spec || '-')}</td>
          <td>${esc(it.footprint || '-')}</td>
          <td style="word-break:break-all;max-width:150px;">${esc(it.designator || '-')}</td>
          <td style="text-align:right;">${esc(it.unit_qty)}</td>
          <td style="text-align:right;font-weight:700;">${Math.ceil(Number(it.required_qty || 0))}</td>
          <td style="text-align:center;">${esc(it.unit || 'PCS')}</td>
          <td style="text-align:center;">□</td>
        </tr>`).join('')
      const nowStr = new Date().toLocaleString()
      const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><title>生产备料清单 - ${esc(p.plan_no)}</title>
        <style>
          body{font-family:"Microsoft YaHei",Arial,sans-serif;padding:20px;color:#111;font-size:12px;}
          .company-title{text-align:center;font-size:17px;font-weight:700;margin:0 0 4px;letter-spacing:2px;}
          h2{text-align:center;margin:0 0 12px;font-size:16px;letter-spacing:2px;}
          .meta{display:flex;flex-wrap:wrap;gap:14px 28px;margin-bottom:12px;padding:8px 12px;border:1px solid #cbd5e1;background:#f8fafc;}
          table{width:100%;border-collapse:collapse;margin-top:8px;}
          th,td{border:1px solid #334155;padding:5px 6px;font-size:12px;}
          th{background:#f1f5f9;}
          .sign{display:flex;justify-content:space-between;margin-top:26px;font-size:13px;}
          @media print{.no-print{display:none;}}
        </style></head><body>
        <div class="no-print" style="text-align:right;margin-bottom:10px;">
          <button onclick="window.print()" style="padding:6px 16px;font-size:13px;cursor:pointer;">打印 / 另存为 PDF</button>
        </div>
        <div class="company-title">${esc(companyName)}</div>
        <h2>生产备料清单</h2>
        <div class="meta">
          <div><b>生产单号：</b>${esc(p.plan_no)}</div>
          <div><b>计划名称：</b>${esc(p.plan_name)}</div>
          <div><b>关联 BOM：</b>${esc(p.bom_name)}</div>
          <div><b>计划数量：</b>${esc(p.plan_qty)} 套</div>
          <div><b>物料项数：</b>${items.length} 项</div>
          <div><b>打印时间：</b>${esc(nowStr)}</div>
        </div>
        <table>
          <thead><tr>
            <th style="width:36px;">序号</th><th style="width:82px;">仓位货架</th><th>名称</th><th>规格</th><th>封装</th><th>位号</th>
            <th style="width:60px;">单套用量</th><th style="width:72px;">应备总数</th><th style="width:45px;">单位</th><th style="width:52px;">备料复核</th>
          </tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
        <div class="sign">
          <div>仓管备料人：___________________</div>
          <div>复核人：___________________</div>
          <div>领料/接收人：___________________</div>
        </div>
      </body></html>`
      const win = window.open('', '_blank')
      if (!win) {
        this.$message.warning('浏览器拦截了打印窗口，请允许弹窗后重试')
        return
      }
      win.document.open()
      win.document.write(html)
      win.document.close()
    }
  }
}
</script>

<style scoped>
.lbl {
  font-size: 12px;
  color: #475569;
  font-weight: 600;
  margin-bottom: 4px;
}
.sum-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 12px;
}
.sum-box {
  flex: 1;
  min-width: 140px;
  padding: 8px 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}
.s-t {
  font-size: 11px;
  color: #64748b;
}
.s-v {
  font-size: 18px;
  font-weight: 700;
  color: #0f172a;
}
</style>
