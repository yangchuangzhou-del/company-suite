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
      <a-button :loading="confirmLoading" @click="handleSubmit('1')">保存并直接审核入库</a-button>
      <a-button type="primary" icon="save" :loading="confirmLoading" @click="handleSubmit('0')">保存（待审核）</a-button>
    </template>

    <a-spin :spinning="confirmLoading">
      <!-- 顶部销售退货基本信息 -->
      <a-row :gutter="10" style="margin-bottom: 14px;">
        <a-col :span="5">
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
        <a-col :span="5">
          <div class="field-label">退回入库仓 <span class="req">*</span></div>
          <a-select
            v-model="formState.depotId"
            placeholder="请选择退回入库仓"
            showSearch
            optionFilterProp="children"
            @change="onDepotChange"
            style="width: 100%;"
          >
            <a-select-option v-for="d in depotList" :key="d.id" :value="d.id">
              {{ d.name }}{{ d.depot_code ? (' (' + d.depot_code + ')') : '' }}
            </a-select-option>
          </a-select>
        </a-col>
        <a-col :span="4">
          <div class="field-label">退货原因 <span class="req">*</span></div>
          <a-select v-model="formState.reason" style="width: 100%;">
            <a-select-option v-for="r in reasonOptions" :key="r" :value="r">{{ r }}</a-select-option>
          </a-select>
        </a-col>
        <a-col :span="5">
          <div class="field-label">关联销售出库单</div>
          <a-input-search
            v-model="formState.linkNumber"
            placeholder="选填：关联出库单"
            readOnly
            @search="onSearchLinkOut"
          />
        </a-col>
        <a-col :span="5">
          <div class="field-label">退货说明（选填）</div>
          <a-input v-model="formState.remark" placeholder="如：快递单号、不良描述" :maxLength="200" />
        </a-col>
      </a-row>

      <!-- 快速检索添加退货商品（未关联出库单时可用） -->
      <div v-if="!formState.linkNumber" class="add-bar">
        <a-select
          v-model="searchSelectedId"
          showSearch
          :filterOption="false"
          :notFoundContent="searching ? '搜索中...' : '未找到匹配商品'"
          placeholder="输入商品名称、规格、条码搜索并添加退货商品..."
          style="flex: 1;"
          @search="onSearchProducts"
          @focus="() => { if (!searchOptions.length) onSearchProducts('') }"
          @select="onSelectAddProduct"
        >
          <a-select-option v-for="m in searchOptions" :key="m.id" :value="m.id">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
              <span>
                <a-tag color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ m.id }}</a-tag>
                <strong>{{ m.name }}</strong>
                <span v-if="m.standard && m.standard !== m.name" style="color:#64748b; margin-left:6px;">{{ m.standard }}</span>
                <span style="color:#94a3b8; margin-left:6px; font-size:12px;">[{{ m.bar_code }}]</span>
              </span>
              <span style="font-size:12px; color:#64748b;">参考价: ¥{{ Number(m.sale_price || 0).toFixed(2) }}</span>
            </div>
          </a-select-option>
        </a-select>
        <span class="add-tip">共 <b>{{ items.length }}</b> 项，合计退货 <b>{{ totalQty }}</b> 件</span>
      </div>

      <!-- 销售退货明细表 -->
      <a-table
        :columns="columns"
        :dataSource="items"
        rowKey="rowKey"
        size="small"
        bordered
        :pagination="false"
        :scroll="{ y: 300 }"
        :locale="{ emptyText: '请从销售出库单发起退货，或在上方搜索添加退货商品' }"
      >
        <span slot="nameSlot" slot-scope="t, r">
          <div style="font-weight:500; color:#1e293b;">
            <a-tag v-if="r.materialId" color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ r.materialId }}</a-tag>{{ r.name }}
          </div>
          <div style="font-size:12px; color:#64748b;">
            <span v-if="r.standard && r.standard !== r.name">{{ r.standard }} · </span>{{ r.barCode }}
          </div>
        </span>
        <span slot="qtySlot" slot-scope="t, r">
          <a-input-number v-model="r.operNumber" :min="1" :precision="0" size="small" style="width: 84px;" @change="syncDefaultRefund" />
          <div v-if="r.origQty > 0" style="font-size:11px; color:#64748b; margin-top:2px;">原出库: {{ r.origQty }}</div>
        </span>
        <span slot="shelfSlot" slot-scope="t, r">
          <a-select
            v-model="r.shelfPosition"
            size="small"
            showSearch
            allowClear
            optionFilterProp="children"
            :dropdownMatchSelectWidth="false"
            :dropdownStyle="{ minWidth: '240px' }"
            placeholder="选择退回上架货架"
            style="width: 205px;"
          >
            <div slot="dropdownRender" slot-scope="menu">
              <v-nodes :vnodes="menu" />
              <a-divider style="margin: 4px 0;" />
              <div style="padding: 4px 8px; cursor: pointer; color: #1890ff;" @mousedown="e => e.preventDefault()" @click="goLocationManage">
                <a-icon type="appstore" /> 去货架管理维护
              </div>
            </div>
            <a-select-option v-for="loc in depotLocations" :key="loc.id" :value="loc.location_code">
              {{ loc.location_code }}{{ loc.zone ? (' (' + loc.zone + ')') : '' }}
            </a-select-option>
          </a-select>
        </span>
        <span slot="priceSlot" slot-scope="t, r">
          <a-input-number v-model="r.unitPrice" :min="0" :precision="2" size="small" style="width: 92px;" @change="syncDefaultRefund" />
        </span>
        <span slot="subSlot" slot-scope="t, r">
          <span style="font-weight:600; color:#0f172a;">¥{{ (Number(r.operNumber || 0) * Number(r.unitPrice || 0)).toFixed(2) }}</span>
        </span>
        <span slot="actSlot" slot-scope="t, r, idx">
          <a style="color:#ff4d4f;" @click="removeItem(idx)">移除</a>
        </span>
      </a-table>

      <!-- 底部精简退款栏 -->
      <div class="summary-bar">
        <div style="display:flex; align-items:center; gap:14px; flex-wrap:wrap;">
          <div style="display:flex; align-items:center; gap:6px;">
            <span class="field-inline">退款账户：</span>
            <a-select v-model="formState.accountId" allowClear placeholder="请选择账户" size="small" style="width: 145px;">
              <a-select-option v-for="a in accountList" :key="a.id" :value="a.id">{{ a.name }}</a-select-option>
            </a-select>
          </div>
          <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
            <span class="field-inline">退款方式：</span>
            <a-radio-group :value="refundMode" button-style="solid" size="small" @change="onRefundModeChange">
              <a-radio-button value="full">当场全额退回</a-radio-button>
              <a-radio-button value="partial">部分退款</a-radio-button>
              <a-radio-button value="credit">暂不退款（挂账待结）</a-radio-button>
            </a-radio-group>
            <span class="field-inline">本次实退(¥)：</span>
            <a-input-number v-model="formState.changeAmount" :min="0" :max="Number(totalAmount.toFixed(2))" :precision="2" size="small" style="width: 108px;" @change="onManualRefundChange" />
          </div>
        </div>
        <div class="total-wrap">
          <span>应退：<b class="total-money">¥{{ totalAmount.toFixed(2) }}</b></span>
          <span v-if="currentDebt > 0" style="margin-left: 12px; color:#dc2626;">挂账未退：<b>¥{{ currentDebt.toFixed(2) }}</b></span>
        </div>
      </div>
      <div style="font-size: 12px; color: #64748b; margin-top: 6px;">
        <span v-if="Number(formState.changeAmount || 0) >= Number(totalAmount.toFixed(2)) && totalAmount > 0">
          结算方式：本次退货审核后，将从所选退款账户直接退回 ¥{{ Number(formState.changeAmount || 0).toFixed(2) }}。
        </span>
        <span v-else-if="Number(formState.changeAmount || 0) === 0 && totalAmount > 0">
          结算方式：暂不从账户打款，¥{{ totalAmount.toFixed(2) }} 记为应退挂账（后续可在「财务管理」统一抵扣或结清）。
        </span>
        <span v-else-if="totalAmount > 0">
          结算方式：本次先退回 ¥{{ Number(formState.changeAmount || 0).toFixed(2) }}，剩余 ¥{{ currentDebt.toFixed(2) }} 记为应退挂账。
        </span>
      </div>
    </a-spin>

    <link-bill-list ref="linkBillList" @ok="onLinkOutOk"></link-bill-list>
  </a-modal>
</template>

<script>
  import moment from 'moment'
  import { getAction, httpAction } from '@/api/manage'
  import { findBySelectCus, getAccount } from '@/api/api'
  import { bomHttp } from '@/utils/bomHttp'
  import LinkBillList from '../dialog/LinkBillList'

  export default {
    name: 'SaleBackModal',
    components: {
      LinkBillList,
      VNodes: {
        functional: true,
        render: (h, ctx) => ctx.props.vnodes
      }
    },
    data () {
      return {
        title: '新增销售退货单',
        action: 'add',
        transferParam: null,
        defaultDepotId: undefined,
        materialPriceTaxFlag: false,
        visible: false,
        confirmLoading: false,
        prefixNo: 'XSTH',
        model: {},
        customerList: [],
        accountList: [],
        depotList: [],
        depotLocations: [],
        reasonOptions: ['客户拒收/退换', '质量不良退回', '发错货退回', '其它退货'],
        manualRefundEdited: false,
        refundMode: 'full',
        formState: {
          number: '',
          organId: undefined,
          depotId: undefined,
          reason: '客户拒收/退换',
          linkNumber: '',
          accountId: undefined,
          changeAmount: 0,
          remark: ''
        },
        items: [],
        searchSelectedId: undefined,
        searchOptions: [],
        searching: false,
        searchTimer: null,
        columns: [
          { title: '退货商品', key: 'name', width: 240, scopedSlots: { customRender: 'nameSlot' } },
          { title: '单位', dataIndex: 'unit', width: 56, align: 'center' },
          { title: '退货数量', key: 'operNumber', width: 100, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
          { title: '退回上架货架', key: 'shelfPosition', width: 222, align: 'center', scopedSlots: { customRender: 'shelfSlot' } },
          { title: '退货单价(¥)', key: 'unitPrice', width: 108, align: 'center', scopedSlots: { customRender: 'priceSlot' } },
          { title: '退款小计', key: 'subtotal', width: 102, align: 'right', scopedSlots: { customRender: 'subSlot' } },
          { title: '操作', key: 'act', width: 56, align: 'center', scopedSlots: { customRender: 'actSlot' } }
        ]
      }
    },
    computed: {
      modalTitle () {
        if (this.formState.linkNumber) return `销售退货 — 关联出库单 ${this.formState.linkNumber}`
        if (this.action === 'edit' && this.formState.number) return `编辑销售退货单 — ${this.formState.number}`
        if (this.action === 'copyAdd') return '复制新增销售退货单'
        return '新增销售退货单'
      },
      totalQty () {
        return (this.items || []).reduce((s, it) => s + Math.max(0, Math.round(Number(it.operNumber || 0))), 0)
      },
      totalAmount () {
        return (this.items || []).reduce((s, it) => s + (Number(it.operNumber || 0) * Number(it.unitPrice || 0)), 0)
      },
      currentDebt () {
        return Math.max(0, Number((this.totalAmount - Number(this.formState.changeAmount || 0)).toFixed(2)))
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
        this.manualRefundEdited = false
        this.searchSelectedId = undefined
        this.searchOptions = []
        this.visible = true
        this.confirmLoading = true
        try {
          await Promise.all([this.loadCustomers(), this.loadAccounts(), this.loadDepots()])
          const finDepotId = this.defaultFinishedDepotId()

          if (this.action === 'add' || !this.model.id) {
            const numRes = await getAction('/sequence/buildNumber')
            const seq = (numRes && numRes.data && numRes.data.defaultNumber) || String(Date.now())
            this.formState = {
              number: this.prefixNo + seq,
              organId: undefined,
              depotId: finDepotId,
              reason: '客户拒收/退换',
              linkNumber: '',
              accountId: this.defaultAccountId(),
              changeAmount: 0,
              remark: ''
            }
            if (this.transferParam && this.transferParam.number) {
              const tp = this.transferParam
              this.formState.linkNumber = tp.number
              this.formState.organId = tp.organId ? Number(tp.organId) : undefined
              this.formState.accountId = tp.accountId ? Number(tp.accountId) : this.defaultAccountId()
              this.formState.remark = tp.remark || ''
              const rows = (tp.list || []).filter(r => r && r.barCode)
              if (rows.length > 0 && rows[0].depotId) {
                this.formState.depotId = Number(rows[0].depotId)
              }
              this.items = rows.map((r, idx) => ({
                rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
                materialId: r.materialId,
                barCode: r.barCode,
                name: r.name || r.barCode,
                standard: r.standard || '',
                unit: r.unit || 'PCS',
                origQty: Math.round(Number(r.operNumber || 0)),
                operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
                unitPrice: Number(r.unitPrice || 0),
                shelfPosition: r.position || undefined,
                linkId: r.id || ''
              }))
              this.transferParam = null
              this.syncDefaultRefund()
            }
          } else {
            const rawRemark = String(this.model.remark || '')
            const m = rawRemark.match(/^\[([^\]]+)\]\s*(.*)$/)
            const parsedReason = (m && this.reasonOptions.includes(m[1])) ? m[1] : '其它退货'
            const parsedRemark = (m && this.reasonOptions.includes(m[1])) ? m[2] : rawRemark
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
              depotId: this.model.depotId ? Number(this.model.depotId) : finDepotId,
              reason: parsedReason,
              linkNumber: this.action === 'copyAdd' ? '' : (this.model.linkNumber || ''),
              accountId: this.model.accountId ? Number(this.model.accountId) : this.defaultAccountId(),
              changeAmount: Math.abs(Number(this.model.changeAmount || 0)),
              remark: parsedRemark
            }
            this.manualRefundEdited = true
            const detRes = await getAction('/depotItem/getDetailList', {
              headerId: record.id,
              mpList: '',
              linkType: 'basic'
            })
            const rows = (detRes && detRes.code === 200 && detRes.data && detRes.data.rows) || []
            if (rows.length > 0 && rows[0].depotId) {
              this.formState.depotId = Number(rows[0].depotId)
            }
            this.items = rows.filter(r => r && r.barCode).map((r, idx) => ({
              rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
              materialId: r.materialId,
              barCode: r.barCode,
              name: r.name || r.barCode,
              standard: r.standard || '',
              unit: r.unit || 'PCS',
              origQty: 0,
              operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
              unitPrice: Number(r.unitPrice || 0),
              shelfPosition: r.position || undefined,
              linkId: r.linkId || ''
            }))
          }
          await this.loadDepotLocations(this.formState.depotId)
          this.syncRefundModeFromAmount()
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
      async loadDepotLocations (depotId) {
        if (!depotId) {
          this.depotLocations = []
          return
        }
        try {
          const r = await bomHttp.get('/api/erp-v2/depot-locations', { params: { depot_id: depotId, enabled: '1' } })
          this.depotLocations = (r && r.data && r.data.items) || []
        } catch (e) {
          this.depotLocations = []
        }
      },
      async onDepotChange (depotId) {
        await this.loadDepotLocations(depotId)
        const valid = new Set(this.depotLocations.map(l => l.location_code))
        ;(this.items || []).forEach(it => {
          if (it.shelfPosition && !valid.has(it.shelfPosition)) {
            this.$set(it, 'shelfPosition', undefined)
          }
        })
      },
      defaultFinishedDepotId () {
        const d = this.depotList.find(x => x.depot_type === 'FINISHED') || this.depotList.find(x => x.is_default) || this.depotList[0]
        return d ? d.id : undefined
      },
      defaultAccountId () {
        const def = this.accountList.find(a => a.isDefault) || this.accountList[0]
        return def ? def.id : undefined
      },
      onSearchLinkOut () {
        this.$refs.linkBillList.show('出库', '销售', '客户', '1')
        this.$refs.linkBillList.title = '请选择已审核的销售出库单'
      },
      async onLinkOutOk (selectBillDetailRows, linkNumber, organId, discount, deposit, remark, defaultDepotId, accountId) {
        this.formState.linkNumber = linkNumber || ''
        this.formState.organId = organId ? Number(organId) : this.formState.organId
        if (accountId) this.formState.accountId = Number(accountId)
        const rows = (selectBillDetailRows || []).filter(r => r && r.barCode)
        if (rows.length > 0 && rows[0].depotId) {
          this.formState.depotId = Number(rows[0].depotId)
          await this.loadDepotLocations(this.formState.depotId)
        }
        const valid = new Set(this.depotLocations.map(l => l.location_code))
        this.items = rows.map((r, idx) => ({
          rowKey: `${r.materialId || r.barCode}_${idx}_${Date.now()}`,
          materialId: r.materialId,
          barCode: r.barCode,
          name: r.name || r.barCode,
          standard: r.standard || '',
          unit: r.unit || 'PCS',
          origQty: Math.round(Number(r.operNumber || 0)),
          operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
          unitPrice: Number(r.unitPrice || 0),
          shelfPosition: (r.position && valid.has(r.position)) ? r.position : undefined,
          linkId: r.id || ''
        }))
        this.manualRefundEdited = false
        this.syncDefaultRefund()
      },
      onSearchProducts (q) {
        if (this.searchTimer) clearTimeout(this.searchTimer)
        this.searchTimer = setTimeout(async () => {
          this.searching = true
          try {
            const r = await bomHttp.get('/api/erp-v2/warehouse/materials', {
              params: { depot_id: this.formState.depotId || undefined, q: q || '', material_type: 'PRODUCT', limit: 60 }
            })
            this.searchOptions = (r && r.data && r.data.items) || []
          } catch (e) {
            this.searchOptions = []
          } finally {
            this.searching = false
          }
        }, 150)
      },
      onSelectAddProduct (id) {
        const m = this.searchOptions.find(x => x.id === id)
        this.$nextTick(() => { this.searchSelectedId = undefined })
        if (!m) return
        const ex = this.items.find(it => it.barCode === m.bar_code)
        if (ex) {
          ex.operNumber = Math.round(Number(ex.operNumber || 0)) + 1
          this.syncDefaultRefund()
          return
        }
        const valid = new Set(this.depotLocations.map(l => l.location_code))
        this.items.push({
          rowKey: `${m.id}_${Date.now()}`,
          materialId: m.id,
          barCode: m.bar_code,
          name: m.name,
          standard: m.standard || '',
          unit: m.unit || 'PCS',
          origQty: 0,
          operNumber: 1,
          unitPrice: Number(m.sale_price || 0),
          shelfPosition: (m.position && valid.has(m.position)) ? m.position : undefined,
          linkId: ''
        })
        this.syncDefaultRefund()
      },
      removeItem (idx) {
        this.items.splice(idx, 1)
        this.syncDefaultRefund()
      },
      syncDefaultRefund () {
        const tot = Number(this.totalAmount.toFixed(2))
        if (!this.manualRefundEdited || this.refundMode === 'full') {
          this.formState.changeAmount = tot
          this.refundMode = 'full'
        } else if (this.refundMode === 'credit') {
          this.formState.changeAmount = 0
        } else if (Number(this.formState.changeAmount || 0) > tot) {
          this.formState.changeAmount = tot
          this.refundMode = 'full'
        }
      },
      onRefundModeChange (e) {
        const mode = e && e.target ? e.target.value : e
        this.refundMode = mode
        this.manualRefundEdited = true
        const tot = Number(this.totalAmount.toFixed(2))
        if (mode === 'full') {
          this.formState.changeAmount = tot
        } else if (mode === 'credit') {
          this.formState.changeAmount = 0
        } else if (mode === 'partial') {
          const cur = Number(this.formState.changeAmount || 0)
          if (cur <= 0 || cur >= tot) {
            this.formState.changeAmount = Number((tot / 2).toFixed(2))
          }
        }
      },
      onManualRefundChange () {
        this.manualRefundEdited = true
        this.syncRefundModeFromAmount()
      },
      syncRefundModeFromAmount () {
        const tot = Number(this.totalAmount.toFixed(2))
        const amt = Number(this.formState.changeAmount || 0)
        if (tot <= 0 || amt >= tot - 0.005) {
          this.refundMode = 'full'
        } else if (amt <= 0.005) {
          this.refundMode = 'credit'
        } else {
          this.refundMode = 'partial'
        }
      },
      goLocationManage () {
        this.visible = false
        this.$router.push({ path: '/warehouse/locations' })
      },
      async handleSubmit (status) {
        if (!this.formState.organId) {
          this.$message.warning('请选择客户！')
          return
        }
        if (!this.formState.depotId) {
          this.$message.warning('请选择退回入库仓！')
          return
        }
        if (!this.items.length) {
          this.$message.warning('请至少添加一条退货商品！')
          return
        }
        for (const it of this.items) {
          const q = Math.round(Number(it.operNumber || 0))
          if (!q || q <= 0) {
            this.$message.warning(`请填写「${it.name}」大于 0 的退货数量！`)
            return
          }
        }
        const mergedRemark = `[${this.formState.reason}]${this.formState.remark ? ' ' + this.formState.remark.trim() : ''}`
        const totAmt = Number(this.totalAmount.toFixed(2))
        const rows = this.items.map(it => {
          const qty = Math.round(Number(it.operNumber))
          const up = Number(Number(it.unitPrice || 0).toFixed(2))
          const amt = Number((qty * up).toFixed(2))
          return {
            depotId: String(this.formState.depotId),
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
        })
        const isEdit = this.action === 'edit' && Boolean(this.model.id)
        const billMain = {
          type: '入库',
          subType: '销售退货',
          defaultNumber: this.formState.number,
          number: this.formState.number,
          organId: this.formState.organId,
          linkNumber: this.formState.linkNumber || '',
          operTime: moment().format('YYYY-MM-DD HH:mm:ss'),
          totalPrice: -totAmt,
          discount: 0,
          discountMoney: 0,
          discountLastMoney: totAmt,
          otherMoney: 0,
          accountId: this.formState.accountId || '',
          changeAmount: -Number(Number(this.formState.changeAmount || 0).toFixed(2)),
          salesMan: '',
          remark: mergedRemark,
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
            const shelfTasks = this.items
              .filter(it => it.materialId && (it.shelfPosition || '').trim())
              .map(it => bomHttp.put(`/api/erp-v2/materials/${it.materialId}/position`, {
                shelf_position: it.shelfPosition.trim(),
                depot_id: this.formState.depotId
              }).catch(() => {}))
            if (shelfTasks.length) await Promise.all(shelfTasks)
            this.$message.success(status === '1' ? '销售退货单已审核，商品已重新入库' : '销售退货单草稿保存成功')
            this.visible = false
            this.$emit('ok')
          } else {
            this.$message.warning((res && res.data && res.data.message) || (res && res.data) || '保存失败')
          }
        } catch (e) {
          this.$message.error('保存销售退货单异常')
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
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 12px;
    margin-top: 12px;
    padding: 10px 14px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 4px;
  }
  .total-wrap {
    font-size: 13px;
    color: #334155;
  }
  .total-money {
    font-size: 16px;
    color: #fa8c16;
  }
</style>
