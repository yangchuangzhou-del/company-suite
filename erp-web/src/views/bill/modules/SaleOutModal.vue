<template>
  <a-modal
    :title="modalTitle"
    :width="1020"
    :visible="visible"
    :maskClosable="false"
    :confirmLoading="confirmLoading"
    @cancel="handleCancel"
    :bodyStyle="{ padding: '16px 20px' }"
  >
    <template slot="footer">
      <a-button @click="handleCancel">取消</a-button>
      <template v-if="isFromOrder">
        <a-button type="primary" icon="check" :loading="confirmLoading" @click="handleSubmit('0')">提交转销售出库（待仓库审核）</a-button>
      </template>
      <template v-else>
        <a-button :loading="confirmLoading" @click="handleSubmit('0')">保存草稿</a-button>
        <a-button type="primary" icon="check" :loading="confirmLoading" @click="handleSubmit('1')">保存并审核出库</a-button>
      </template>
    </template>

    <a-spin :spinning="confirmLoading">
      <!-- 顶部销售出库基本信息（已移除整单出库仓库，支持商品逐行跨仓出库；转出库时由仓库审核选仓） -->
      <a-row :gutter="12" style="margin-bottom: 14px;">
        <a-col :span="isFromOrder ? 10 : 8">
          <div class="field-label">客户 <span class="req">*</span></div>
          <a-select
            v-model="formState.organId"
            placeholder="请选择客户"
            showSearch
            optionFilterProp="children"
            :disabled="Boolean(formState.linkNumber)"
            style="width: 100%;"
          >
            <a-select-option v-for="c in customerList" :key="c.id" :value="c.id">{{ c.supplier }}</a-select-option>
          </a-select>
        </a-col>
        <a-col v-if="!isFromOrder" :span="8">
          <div class="field-label">关联销售订单（选填）</div>
          <a-input-search
            v-model="formState.linkNumber"
            placeholder="点击关联销售订单"
            readOnly
            @search="onSearchLinkOrder"
          />
        </a-col>
        <a-col :span="isFromOrder ? 14 : 8">
          <div class="field-label">发货备注（选填）</div>
          <a-input v-model="formState.remark" placeholder="如：物流单号、收件要求等" :maxLength="200" />
        </a-col>
      </a-row>

      <a-alert
        v-if="isFromOrder"
        type="info"
        show-icon
        style="margin-bottom: 10px;"
        message="提交后将生成待审核的销售出库单（不立即扣减库存），由仓库人员在「销售出库」审核时选择出库仓库并扣减库存。"
      />

      <!-- 快速检索添加成品（独立新建模式） -->
      <div v-if="!formState.linkNumber" class="add-bar">
        <a-select
          v-model="searchSelectedId"
          showSearch
          :filterOption="false"
          :notFoundContent="searching ? '搜索中...' : '未找到匹配商品'"
          placeholder="输入商品名称、规格、条码或货架搜索并添加（本仓有库存优先）..."
          style="flex: 1;"
          @search="onSearchProducts"
          @focus="() => { if (!searchOptions.length) onSearchProducts('') }"
          @select="onSelectAddProduct"
        >
          <a-select-option v-for="m in searchOptions" :key="m.id" :value="m.id">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
              <span style="overflow:hidden; text-overflow:ellipsis;">
                <a-tag color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ m.id }}</a-tag>
                <strong>{{ m.name }}</strong>
                <span v-if="m.standard && m.standard !== m.name" style="color:#64748b; margin-left:6px;">{{ m.standard }}</span>
                <span style="color:#94a3b8; margin-left:6px; font-size:12px;">[{{ m.bar_code }}]</span>
              </span>
              <span style="flex-shrink:0; font-size:12px;">
                <a-tag v-if="m.position" color="blue" style="margin-right:4px;">{{ m.position }}</a-tag>
                <span :style="{ color: Number(m.total_stock || 0) > 0 ? '#16a34a' : '#ef4444', fontWeight: 600 }">
                  总可用: {{ Math.round(Number(m.total_stock || 0)) }} {{ m.unit }}
                </span>
              </span>
            </div>
          </a-select-option>
        </a-select>
        <span class="add-tip">共 <b>{{ items.length }}</b> 项，合计出库 <b>{{ totalQty }}</b> 件</span>
      </div>

      <!-- 销售出库明细表 -->
      <a-table
        :columns="displayColumns"
        :dataSource="items"
        rowKey="rowKey"
        size="small"
        bordered
        :pagination="false"
        :scroll="{ y: 300 }"
        :locale="{ emptyText: '请关联销售订单或在上方搜索添加销售商品' }"
      >
        <span slot="nameSlot" slot-scope="t, r">
          <div style="font-weight:500; color:#1e293b;">
            <a-tag v-if="r.materialId" color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ r.materialId }}</a-tag>{{ r.name }}
          </div>
          <div style="font-size:12px; color:#64748b;">
            <span v-if="r.standard && r.standard !== r.name">{{ r.standard }} · </span>{{ r.barCode }}
          </div>
        </span>
        <span slot="depotSlot" slot-scope="t, r">
          <a-select
            v-model="r.depotId"
            size="small"
            placeholder="请选择仓库"
            showSearch
            optionFilterProp="children"
            :dropdownMatchSelectWidth="false"
            style="width: 100%;"
            @change="val => onItemDepotChange(r, val)"
          >
            <a-select-option v-for="d in depotList" :key="d.id" :value="d.id">
              {{ d.name }}{{ d.depot_code ? (' (' + d.depot_code + ')') : '' }} · 可用 {{ Math.round(getRowDepotStock(r, d.id)) }}
            </a-select-option>
          </a-select>
        </span>
        <span slot="shelfSlot" slot-scope="t">
          <a-tag v-if="t" color="blue" style="font-family: Consolas, monospace; margin: 0;">{{ t }}</a-tag>
          <span v-else style="color:#94a3b8;">-</span>
        </span>
        <span slot="stockSlot" slot-scope="t, r">
          <span :style="{ color: Number(t || 0) < Number(r.operNumber || 0) || Number(t || 0) <= 0 ? '#ef4444' : '#16a34a', fontWeight: 600 }">
            {{ Math.round(Number(t || 0)) }}
          </span>
        </span>
        <span slot="qtySlot" slot-scope="t, r">
          <a-input-number v-model="r.operNumber" :min="1" :precision="0" size="small" style="width: 84px;" @change="syncDefaultReceive" />
          <div v-if="!isFromOrder && Number(r.operNumber || 0) > Number(r.stock || 0)" style="font-size:11px; color:#ef4444; margin-top:2px;">
            超出本仓库存
          </div>
        </span>
        <span slot="priceSlot" slot-scope="t, r">
          <a-input-number v-model="r.unitPrice" :min="0" :precision="2" size="small" style="width: 94px;" @change="syncDefaultReceive" />
        </span>
        <span slot="subSlot" slot-scope="t, r">
          <span style="font-weight:600; color:#0f172a;">¥{{ (Number(r.operNumber || 0) * Number(r.unitPrice || 0)).toFixed(2) }}</span>
        </span>
        <span slot="actSlot" slot-scope="t, r, idx">
          <a style="color:#ff4d4f;" @click="removeItem(idx)">移除</a>
        </span>
      </a-table>

      <a-alert
        v-if="!isFromOrder && hasShortage"
        type="error"
        show-icon
        style="margin-top: 10px;"
        message="存在出库数量大于所选仓库可用库存的商品，禁止负库存出库，请调整数量或切换仓库。"
      />

      <!-- 底部收款结算栏（含其它费用 + 订单预收订金透明算式） -->
      <div class="summary-bar">
        <div class="summary-row">
          <div style="display:flex; align-items:center; gap:14px; flex-wrap:wrap;">
            <div style="display:flex; align-items:center; gap:6px;">
              <span class="field-inline">其它费用(如运费)：</span>
              <a-input-number v-model="formState.otherMoney" :min="0" :precision="2" size="small" style="width: 96px;" @change="onOtherMoneyChange" />
            </div>
            <div v-if="formState.deposit > 0" style="display:flex; align-items:center; gap:4px;">
              <span class="field-inline">订单已预收订金：</span>
              <b style="color:#0284c7;">¥{{ Number(formState.deposit || 0).toFixed(2) }}</b>
            </div>
            <div style="display:flex; align-items:center; gap:6px;">
              <span class="field-inline">收款账户：</span>
              <a-select v-model="formState.accountId" allowClear placeholder="请选择账户" size="small" style="width: 140px;" :disabled="needReceive <= 0">
                <a-select-option v-for="a in accountList" :key="a.id" :value="a.id">{{ a.name }}</a-select-option>
              </a-select>
            </div>
          </div>
          <div class="total-wrap">
            <span>本次应收尾款：<b class="total-money">¥{{ needReceive.toFixed(2) }}</b></span>
            <span v-if="currentDebt > 0" style="margin-left: 12px; color:#dc2626;">挂账应收：<b>¥{{ currentDebt.toFixed(2) }}</b></span>
          </div>
        </div>

        <div class="summary-row settle-row">
          <template v-if="needReceive <= 0 && totalAmount > 0">
            <a-tag color="green" style="font-size:13px; padding: 3px 10px; margin: 0;">
              <a-icon type="check-circle" /> 订单订金已全额结清（¥{{ Number(formState.deposit || 0).toFixed(2) }}），本次出库无需再次收款
            </a-tag>
          </template>
          <template v-else>
            <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
              <span class="field-inline">结算方式：</span>
              <a-radio-group :value="settleMode" button-style="solid" size="small" @change="onSettleModeChange">
                <a-radio-button value="full">当场全额收款</a-radio-button>
                <a-radio-button value="partial">部分收款</a-radio-button>
                <a-radio-button value="credit">暂不收款（挂账）</a-radio-button>
              </a-radio-group>
              <div style="display:flex; align-items:center; gap:6px;">
                <span class="field-inline">本次实收(¥)：</span>
                <a-input-number
                  v-model="formState.changeAmount"
                  :min="0"
                  :max="needReceive"
                  :precision="2"
                  size="small"
                  style="width: 110px;"
                  @change="onManualReceiveChange"
                />
              </div>
            </div>
          </template>
        </div>

        <div class="settle-explain" v-if="totalAmount > 0">
          <span>
            算式：货款 ¥{{ totalAmount.toFixed(2) }}
            <template v-if="Number(formState.otherMoney || 0) > 0"> + 其它费用 ¥{{ Number(formState.otherMoney || 0).toFixed(2) }}</template>
            <template v-if="Number(formState.deposit || 0) > 0"> - 订单已预收订金 ¥{{ Number(formState.deposit || 0).toFixed(2) }}</template>
            = 本次应收尾款 <b>¥{{ needReceive.toFixed(2) }}</b>
          </span>
          <span v-if="needReceive > 0" style="margin-left: 10px;">
            <template v-if="settleMode === 'full'">
              → 审核出库后直接入账「{{ selectedAccountName }}」<b>¥{{ Number(formState.changeAmount || 0).toFixed(2) }}</b>。
            </template>
            <template v-else-if="settleMode === 'credit'">
              → 本次不入账，<b>¥{{ needReceive.toFixed(2) }}</b> 记入「财务管理 → 应收与客户收款」后续分批核销。
            </template>
            <template v-else>
              → 本次入账「{{ selectedAccountName }}」<b>¥{{ Number(formState.changeAmount || 0).toFixed(2) }}</b>，剩余 <b>¥{{ currentDebt.toFixed(2) }}</b> 记入客户应收挂账。
            </template>
          </span>
        </div>
      </div>
    </a-spin>

    <link-bill-list ref="linkBillList" @ok="onLinkOrderOk"></link-bill-list>
  </a-modal>
</template>

<script>
  import moment from 'moment'
  import { getAction, httpAction } from '@/api/manage'
  import { findBySelectCus, getAccount } from '@/api/api'
  import { bomHttp } from '@/utils/bomHttp'
  import LinkBillList from '../dialog/LinkBillList'

  export default {
    name: 'SaleOutModal',
    components: { LinkBillList },
    data () {
      return {
        title: '新增销售出库单',
        action: 'add',
        transferParam: null,
        defaultDepotId: undefined,
        materialPriceTaxFlag: false,
        visible: false,
        confirmLoading: false,
        prefixNo: 'XSCK',
        model: {},
        customerList: [],
        accountList: [],
        depotList: [],
        stockMatrix: { by_material: {}, by_barcode: {} },
        manualReceiveEdited: false,
        isFromOrder: false,
        settleMode: 'full',
        formState: {
          number: '',
          organId: undefined,
          linkNumber: '',
          accountId: undefined,
          otherMoney: 0,
          deposit: 0,
          changeAmount: 0,
          remark: ''
        },
        items: [],
        searchSelectedId: undefined,
        searchOptions: [],
        searching: false,
        searchTimer: null,
        columns: [
          { title: '出库商品', key: 'name', width: 215, scopedSlots: { customRender: 'nameSlot' } },
          { title: '出库仓库', dataIndex: 'depotId', width: 175, scopedSlots: { customRender: 'depotSlot' } },
          { title: '所在货架', dataIndex: 'position', width: 112, align: 'center', scopedSlots: { customRender: 'shelfSlot' } },
          { title: '单位', dataIndex: 'unit', width: 52, align: 'center' },
          { title: '本仓可用', dataIndex: 'stock', width: 78, align: 'right', scopedSlots: { customRender: 'stockSlot' } },
          { title: '出库数量', key: 'operNumber', width: 98, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
          { title: '销售单价(¥)', key: 'unitPrice', width: 106, align: 'center', scopedSlots: { customRender: 'priceSlot' } },
          { title: '金额小计', key: 'subtotal', width: 96, align: 'right', scopedSlots: { customRender: 'subSlot' } },
          { title: '操作', key: 'act', width: 52, align: 'center', scopedSlots: { customRender: 'actSlot' } }
        ]
      }
    },
    computed: {
      modalTitle () {
        if (this.formState.linkNumber) return `销售出库 — 关联订单 ${this.formState.linkNumber}`
        if (this.action === 'edit' && this.formState.number) return `编辑销售出库单 — ${this.formState.number}`
        if (this.action === 'copyAdd') return '复制新增销售出库单'
        return '新增销售出库单'
      },
      totalQty () {
        return (this.items || []).reduce((s, it) => s + Math.max(0, Math.round(Number(it.operNumber || 0))), 0)
      },
      totalAmount () {
        return (this.items || []).reduce((s, it) => s + (Number(it.operNumber || 0) * Number(it.unitPrice || 0)), 0)
      },
      needReceive () {
        return Math.max(0, Number((this.totalAmount + Number(this.formState.otherMoney || 0) - Number(this.formState.deposit || 0)).toFixed(2)))
      },
      currentDebt () {
        return Math.max(0, Number((this.needReceive - Number(this.formState.changeAmount || 0)).toFixed(2)))
      },
      selectedAccountName () {
        const found = (this.accountList || []).find(a => a.id === this.formState.accountId)
        return (found && found.name) || '所选账户'
      },
      hasShortage () {
        return (this.items || []).some(it => Number(it.operNumber || 0) > Number(it.stock || 0))
      },
      displayColumns () {
        if (this.isFromOrder) {
          return this.columns.filter(c => c.dataIndex !== 'depotId' && c.dataIndex !== 'position' && c.dataIndex !== 'stock')
        }
        return this.columns
      }
    },
    methods: {
      add () {
        this.action = 'add'
        this.edit({})
      },
      async edit (record) {
        this.model = Object.assign({}, record || {})
        this.items = []
        this.manualReceiveEdited = false
        this.isFromOrder = false
        this.searchSelectedId = undefined
        this.searchOptions = []
        this.visible = true
        this.confirmLoading = true
        try {
          await Promise.all([this.loadCustomers(), this.loadAccounts(), this.loadDepots()])

          if (this.action === 'add' || !this.model.id) {
            const numRes = await getAction('/sequence/buildNumber')
            const seq = (numRes && numRes.data && numRes.data.defaultNumber) || String(Date.now())
            this.formState = {
              number: this.prefixNo + seq,
              organId: undefined,
              linkNumber: '',
              accountId: this.defaultAccountId(),
              otherMoney: 0,
              deposit: 0,
              changeAmount: 0,
              remark: ''
            }
            this.settleMode = 'full'
            if (this.transferParam && this.transferParam.number) {
              const tp = this.transferParam
              this.isFromOrder = true
              this.formState.linkNumber = tp.number
              this.formState.organId = tp.organId ? Number(tp.organId) : undefined
              this.formState.accountId = tp.accountId ? Number(tp.accountId) : this.defaultAccountId()
              this.formState.deposit = Math.max(0, Number(tp.deposit || 0))
              this.formState.remark = tp.remark || ''
              this.items = (tp.list || []).filter(r => r && r.barCode).map((r, idx) => {
                const remain = Math.max(1, Math.round(Number(r.operNumber || 0) - Number(r.finishNumber || 0)))
                return {
                  rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
                  materialId: r.materialId,
                  barCode: r.barCode,
                  name: r.name || r.barCode,
                  standard: r.standard || '',
                  unit: r.unit || 'PCS',
                  depotId: undefined,
                  position: '',
                  stock: Number(r.stock || 0),
                  preNumber: Number(r.operNumber || remain),
                  finishNumber: Number(r.finishNumber || 0),
                  operNumber: remain,
                  unitPrice: Number(r.unitPrice || 0),
                  linkId: r.id || ''
                }
              })
              this.transferParam = null
              this.syncDefaultReceive()
            }
          } else {
            let number = this.model.number || ''
            if (this.action === 'copyAdd') {
              const numRes = await getAction('/sequence/buildNumber')
              const seq = (numRes && numRes.data && numRes.data.defaultNumber) || String(Date.now())
              number = this.prefixNo + seq
              this.model.id = ''
            }
            this.formState = {
              number,
              organId: this.model.organId ? Number(this.model.organId) : undefined,
              linkNumber: this.action === 'copyAdd' ? '' : (this.model.linkNumber || ''),
              accountId: this.model.accountId ? Number(this.model.accountId) : this.defaultAccountId(),
              otherMoney: Number(this.model.otherMoney || 0),
              deposit: Number(this.model.deposit || 0),
              changeAmount: Number(this.model.changeAmount || 0),
              remark: this.model.remark || ''
            }
            this.manualReceiveEdited = true
            const detRes = await getAction('/depotItem/getDetailList', {
              headerId: record.id,
              mpList: '',
              linkType: 'basic'
            })
            const rows = (detRes && detRes.code === 200 && detRes.data && detRes.data.rows) || []
            this.items = rows.filter(r => r && r.barCode).map((r, idx) => ({
              rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
              materialId: r.materialId,
              barCode: r.barCode,
              name: r.name || r.barCode,
              standard: r.standard || '',
              unit: r.unit || 'PCS',
              depotId: r.depotId ? Number(r.depotId) : undefined,
              position: r.position || '',
              stock: Number(r.stock || 0),
              operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
              unitPrice: Number(r.unitPrice || 0),
              linkId: r.linkId || ''
            }))
            await this.refreshStockMatrix()
            this.syncSettleModeFromAmount()
          }
          this.onSearchProducts('')
        } finally {
          this.confirmLoading = false
        }
      },
      async loadCustomers () {
        try {
          const res = await findBySelectCus({ limit: 200 })
          this.customerList = Array.isArray(res) ? res : []
        } catch (e) {
          this.customerList = []
        }
      },
      async loadAccounts () {
        try {
          const res = await getAccount({})
          this.accountList = (res && res.code === 200 && res.data && res.data.accountList) || []
        } catch (e) {
          this.accountList = []
        }
      },
      async loadDepots () {
        const res = await bomHttp.get('/api/erp-bom/depots')
        const list = (res && res.data && res.data.items) || []
        this.depotList = list.filter(d => String(d.depot_type || 'GENERAL').toUpperCase() !== 'PLATFORM')
      },
      defaultAccountId () {
        const def = this.accountList.find(a => a.isDefault) || this.accountList[0]
        return def ? def.id : undefined
      },
      async refreshStockMatrix () {
        if (!this.items.length) return
        try {
          const mids = this.items.map(it => it.materialId).filter(Boolean).join(',')
          const bcs = this.items.map(it => it.barCode).filter(Boolean).join(',')
          const r = await bomHttp.get('/api/erp-v2/warehouse/stock-matrix', {
            params: { material_ids: mids, bar_codes: bcs }
          })
          const matrix = (r && r.data) || { depots: [], by_material: {}, by_barcode: {} }
          if (matrix.depots && matrix.depots.length) {
            this.depotList = matrix.depots
          }
          this.stockMatrix = matrix
          this.items.forEach(it => {
            const entry = (it.materialId && matrix.by_material && matrix.by_material[String(it.materialId)])
              || (it.barCode && matrix.by_barcode && matrix.by_barcode[it.barCode])
              || null
            const picked = it.depotId || (entry && entry.best_depot_id) || (this.depotList[0] ? this.depotList[0].id : undefined)
            const dInfo = (entry && entry.depots && picked && entry.depots[String(picked)]) || { stock: 0, position: '' }
            this.$set(it, 'depotId', picked)
            this.$set(it, 'stock', Number(dInfo.stock || 0))
            this.$set(it, 'position', dInfo.position || '')
          })
        } catch (e) {}
      },
      getRowDepotStock (row, depotId) {
        const m = this.stockMatrix || {}
        const entry = (row.materialId && m.by_material && m.by_material[String(row.materialId)])
          || (row.barCode && m.by_barcode && m.by_barcode[row.barCode])
        const info = entry && entry.depots && entry.depots[String(depotId)]
        return info ? Number(info.stock || 0) : 0
      },
      onItemDepotChange (row, depotId) {
        const m = this.stockMatrix || {}
        const entry = (row.materialId && m.by_material && m.by_material[String(row.materialId)])
          || (row.barCode && m.by_barcode && m.by_barcode[row.barCode])
        const info = (entry && entry.depots && depotId && entry.depots[String(depotId)]) || { stock: 0, position: '' }
        this.$set(row, 'depotId', depotId)
        this.$set(row, 'stock', Number(info.stock || 0))
        this.$set(row, 'position', info.position || '')
      },
      onSearchLinkOrder () {
        this.$refs.linkBillList.show('其它', '销售订单', '客户', '1,3')
        this.$refs.linkBillList.title = '请选择已审核的销售订单'
      },
      async onLinkOrderOk (selectBillDetailRows, linkNumber, organId, discount, deposit, remark, defaultDepotId, accountId) {
        this.formState.linkNumber = linkNumber || ''
        this.formState.organId = organId ? Number(organId) : this.formState.organId
        this.formState.deposit = Math.max(0, Number(deposit || 0))
        if (accountId) this.formState.accountId = Number(accountId)
        if (remark) this.formState.remark = remark
        this.items = (selectBillDetailRows || []).filter(r => r && r.barCode).map((r, idx) => {
          const remain = Math.max(1, Math.round(Number(r.operNumber || 0) - Number(r.finishNumber || 0)))
          return {
            rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
            materialId: r.materialId,
            barCode: r.barCode,
            name: r.name || r.barCode,
            standard: r.standard || '',
            unit: r.unit || 'PCS',
            depotId: undefined,
            position: r.position || '',
            stock: Number(r.stock || 0),
            operNumber: remain,
            unitPrice: Number(r.unitPrice || 0),
            linkId: r.id || ''
          }
        })
        await this.refreshStockMatrix()
        this.manualReceiveEdited = false
        this.syncDefaultReceive()
      },
      onSearchProducts (q) {
        if (this.searchTimer) clearTimeout(this.searchTimer)
        this.searchTimer = setTimeout(async () => {
          this.searching = true
          try {
            const r = await bomHttp.get('/api/erp-v2/warehouse/materials', {
              params: { q: q || '', material_type: 'PRODUCT', limit: 60 }
            })
            this.searchOptions = (r && r.data && r.data.items) || []
          } catch (e) {
            this.searchOptions = []
          } finally {
            this.searching = false
          }
        }, 150)
      },
      async onSelectAddProduct (id) {
        const m = this.searchOptions.find(x => x.id === id)
        this.$nextTick(() => { this.searchSelectedId = undefined })
        if (!m) return
        const ex = this.items.find(it => it.barCode === m.bar_code)
        if (ex) {
          ex.operNumber = Math.round(Number(ex.operNumber || 0)) + 1
          this.syncDefaultReceive()
          return
        }
        this.items.push({
          rowKey: `${m.id}_${Date.now()}`,
          materialId: m.id,
          barCode: m.bar_code,
          name: m.name,
          standard: m.standard || '',
          unit: m.unit || 'PCS',
          depotId: undefined,
          position: m.position || '',
          stock: Number(m.total_stock || 0),
          operNumber: 1,
          unitPrice: Number(m.sale_price || 0),
          linkId: ''
        })
        await this.refreshStockMatrix()
        this.syncDefaultReceive()
      },
      removeItem (idx) {
        this.items.splice(idx, 1)
        this.syncDefaultReceive()
      },
      syncDefaultReceive () {
        if (this.needReceive <= 0) {
          this.formState.changeAmount = 0
          this.settleMode = 'full'
          return
        }
        if (!this.manualReceiveEdited || this.settleMode === 'full') {
          this.formState.changeAmount = this.needReceive
          this.settleMode = 'full'
        } else if (this.settleMode === 'credit') {
          this.formState.changeAmount = 0
        } else if (Number(this.formState.changeAmount || 0) > this.needReceive) {
          this.formState.changeAmount = this.needReceive
          this.settleMode = 'full'
        }
      },
      onOtherMoneyChange () {
        this.syncDefaultReceive()
      },
      onSettleModeChange (e) {
        const mode = e && e.target ? e.target.value : e
        this.settleMode = mode
        this.manualReceiveEdited = true
        if (mode === 'full') {
          this.formState.changeAmount = this.needReceive
        } else if (mode === 'credit') {
          this.formState.changeAmount = 0
        } else if (mode === 'partial') {
          const cur = Number(this.formState.changeAmount || 0)
          if (cur <= 0 || cur >= this.needReceive) {
            this.formState.changeAmount = Number((this.needReceive / 2).toFixed(2))
          }
        }
      },
      onManualReceiveChange () {
        this.manualReceiveEdited = true
        this.syncSettleModeFromAmount()
      },
      syncSettleModeFromAmount () {
        const amt = Number(this.formState.changeAmount || 0)
        if (this.needReceive <= 0 || amt >= this.needReceive - 0.005) {
          this.settleMode = 'full'
        } else if (amt <= 0.005) {
          this.settleMode = 'credit'
        } else {
          this.settleMode = 'partial'
        }
      },
      async handleSubmit (status) {
        if (!this.formState.organId) {
          this.$message.warning('请选择客户！')
          return
        }
        if (!this.items.length) {
          this.$message.warning('请至少添加一条销售出库商品！')
          return
        }
        for (const it of this.items) {
          const q = Math.round(Number(it.operNumber || 0))
          if (!q || q <= 0) {
            this.$message.warning(`请填写「${it.name}」大于 0 的出库数量！`)
            return
          }
          if (!this.isFromOrder && !it.depotId) {
            this.$message.warning(`请为商品「${it.name}」选择出库仓库！`)
            return
          }
          if (!this.isFromOrder && status === '1' && q > Number(it.stock || 0)) {
            this.$message.error(`商品「${it.name}」所选仓库可用库存不足（可用 ${Math.round(Number(it.stock || 0))}，出库 ${q}），禁止负库存出库！`)
            return
          }
        }
        const totAmt = Number(this.totalAmount.toFixed(2))
        const rows = this.items.map(it => {
          const qty = Math.round(Number(it.operNumber))
          const up = Number(Number(it.unitPrice || 0).toFixed(2))
          const amt = Number((qty * up).toFixed(2))
          const rowPayload = {
            barCode: it.barCode,
            name: it.name,
            standard: it.standard || '',
            unit: it.unit || 'PCS',
            operNumber: qty,
            unitPrice: up,
            allPrice: amt,
            taxRate: 0,
            taxMoney: 0,
            taxLastMoney: amt,
            linkId: it.linkId || '',
            remark: ''
          }
          if (!this.isFromOrder && it.depotId) {
            rowPayload.depotId = String(it.depotId)
          }
          return rowPayload
        })
        const isEdit = this.action === 'edit' && Boolean(this.model.id)
        const billMain = {
          type: '出库',
          subType: '销售',
          defaultNumber: this.formState.number,
          number: this.formState.number,
          organId: this.formState.organId,
          linkNumber: this.formState.linkNumber || '',
          operTime: moment().format('YYYY-MM-DD HH:mm:ss'),
          totalPrice: totAmt,
          discount: 0,
          discountMoney: 0,
          discountLastMoney: totAmt,
          otherMoney: Number(Number(this.formState.otherMoney || 0).toFixed(2)),
          deposit: Number(Number(this.formState.deposit || 0).toFixed(2)),
          accountId: this.formState.accountId || '',
          changeAmount: Number(Number(this.formState.changeAmount || 0).toFixed(2)),
          salesMan: '',
          remark: (this.formState.remark || '').trim(),
          fileName: '',
          status: status
        }
        if (isEdit) {
          billMain.id = this.model.id
        }

        this.confirmLoading = true
        try {
          const url = isEdit ? '/depotHead/updateDepotHeadAndDetail' : '/depotHead/addDepotHeadAndDetail'
          const method = isEdit ? 'put' : 'post'
          const res = await httpAction(url, { info: JSON.stringify(billMain), rows: JSON.stringify(rows) }, method)
          if (res && res.code === 200) {
            const okMsg = this.isFromOrder
              ? '已生成待审核销售出库单，请由仓库在「销售出库」选仓并审核出库'
              : (status === '1' ? '销售出库单已审核，库存已扣减并同步订单状态' : '销售出库单草稿保存成功')
            this.$message.success(okMsg)
            this.visible = false
            this.$emit('ok')
          } else {
            this.$message.warning((res && res.data && res.data.message) || (res && res.data) || '保存失败')
          }
        } catch (e) {
          this.$message.error('保存销售出库单异常')
        } finally {
          this.confirmLoading = false
        }
      },
      handleCancel () {
        this.visible = false
        this.$emit('close')
      }
    }
  }
</script>

<style scoped>
  .field-label {
    font-size: 12px;
    color: #475569;
    margin-bottom: 4px;
    font-weight: 500;
  }
  .field-inline {
    font-size: 12px;
    color: #475569;
    white-space: nowrap;
  }
  .req {
    color: #ff4d4f;
  }
  .add-bar {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 10px;
    padding: 8px 10px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 4px;
  }
  .add-tip {
    font-size: 12px;
    color: #64748b;
    white-space: nowrap;
  }
  .summary-bar {
    display: flex;
    flex-direction: column;
    gap: 10px;
    margin-top: 12px;
    padding: 12px 14px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
  }
  .summary-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 12px;
  }
  .settle-row {
    padding-top: 8px;
    border-top: 1px dashed #e2e8f0;
  }
  .settle-explain {
    font-size: 12px;
    color: #475569;
    background: #f1f5f9;
    padding: 6px 10px;
    border-radius: 4px;
  }
  .total-wrap {
    font-size: 13px;
    color: #334155;
  }
  .total-money {
    font-size: 16px;
    color: #1890ff;
  }
</style>
