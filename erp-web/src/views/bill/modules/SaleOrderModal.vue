<template>
  <a-modal
    :title="modalTitle"
    :width="980"
    :visible="visible"
    :maskClosable="false"
    :confirmLoading="confirmLoading"
    @cancel="handleCancel"
    :bodyStyle="{ padding: '16px 20px' }"
  >
    <template slot="footer">
      <a-button @click="handleCancel">取消</a-button>
      <a-button :loading="confirmLoading" @click="handleSubmit('0')">保存草稿</a-button>
      <a-button type="primary" icon="check" :loading="confirmLoading" @click="handleSubmit('1')">保存并审核</a-button>
    </template>

    <a-spin :spinning="confirmLoading">
      <!-- 顶部订单基本信息 -->
      <a-row :gutter="14" style="margin-bottom: 14px;">
        <a-col :span="9">
          <div class="field-label">客户 <span class="req">*</span></div>
          <a-select
            v-model="formState.organId"
            placeholder="请选择或搜索客户"
            showSearch
            optionFilterProp="children"
            style="width: 100%;"
          >
            <div slot="dropdownRender" slot-scope="menu">
              <v-nodes :vnodes="menu" />
              <a-divider style="margin: 4px 0;" />
              <div style="padding: 4px 8px; cursor: pointer; color: #1890ff;" @mousedown="e => e.preventDefault()" @click="openAddCustomer">
                <a-icon type="plus" /> 快速新增客户
              </div>
            </div>
            <a-select-option v-for="c in customerList" :key="c.id" :value="c.id">
              {{ c.supplier }}
            </a-select-option>
          </a-select>
        </a-col>
        <a-col :span="15">
          <div class="field-label">订单备注（选填）</div>
          <a-input v-model="formState.remark" placeholder="如：客户交期要求、包装说明、外部订单号等" :maxLength="300" />
        </a-col>
      </a-row>

      <!-- 快速检索添加成品商品 -->
      <div class="add-bar">
        <a-select
          v-model="searchSelectedId"
          showSearch
          :filterOption="false"
          :notFoundContent="searching ? '搜索中...' : '未找到匹配成品商品'"
          placeholder="输入商品名称、规格、条码搜索并添加（仅成品/半成品，有库存优先）..."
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
                <span style="color:#64748b; margin-right:8px;">参考价: ¥{{ Number(m.sale_price || 0).toFixed(2) }}</span>
                <span :style="{ color: Number(m.total_stock || 0) > 0 ? '#16a34a' : '#ef4444', fontWeight: 600 }">
                  可用库存: {{ Math.round(Number(m.total_stock || 0)) }} {{ m.unit }}
                </span>
              </span>
            </div>
          </a-select-option>
        </a-select>
        <span class="add-tip">共 <b>{{ items.length }}</b> 项，合计 <b>{{ totalQty }}</b> 件</span>
      </div>

      <!-- 销售商品明细表 -->
      <a-table
        :columns="columns"
        :dataSource="items"
        rowKey="rowKey"
        size="small"
        bordered
        :pagination="false"
        :scroll="{ y: 310 }"
        :locale="{ emptyText: '请在上方搜索并添加要销售的商品' }"
      >
        <span slot="nameSlot" slot-scope="t, r">
          <div style="font-weight:500; color:#1e293b;">
            <a-tag v-if="r.materialId" color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ r.materialId }}</a-tag>{{ r.name }}
          </div>
          <div style="font-size:12px; color:#64748b;">
            <span v-if="r.standard && r.standard !== r.name">{{ r.standard }} · </span>{{ r.barCode }}
          </div>
        </span>
        <span slot="stockSlot" slot-scope="t, r">
          <span :style="{ color: Number(t || 0) < Number(r.operNumber || 0) || Number(t || 0) <= 0 ? '#ef4444' : '#16a34a', fontWeight: 600 }">
            {{ Math.round(Number(t || 0)) }}
          </span>
        </span>
        <span slot="qtySlot" slot-scope="t, r">
          <a-input-number v-model="r.operNumber" :min="1" :precision="0" size="small" style="width: 84px;" />
          <div v-if="Number(r.operNumber || 0) > Number(r.stock || 0)" style="font-size:11px; color:#ef4444; margin-top:2px;">
            库存不足
          </div>
        </span>
        <span slot="priceSlot" slot-scope="t, r">
          <a-input-number v-model="r.unitPrice" :min="0" :precision="2" size="small" style="width: 96px;" />
        </span>
        <span slot="subSlot" slot-scope="t, r">
          <span style="font-weight:600; color:#0f172a;">¥{{ (Number(r.operNumber || 0) * Number(r.unitPrice || 0)).toFixed(2) }}</span>
        </span>
        <span slot="remarkSlot" slot-scope="t, r">
          <a-input v-model="r.remark" size="small" placeholder="选填" />
        </span>
        <span slot="actSlot" slot-scope="t, r, idx">
          <a style="color:#ff4d4f;" @click="items.splice(idx, 1)">移除</a>
        </span>
      </a-table>

      <a-alert
        v-if="hasShortage"
        type="error"
        show-icon
        style="margin-top: 10px;"
        message="存在下单数量大于当前可用库存的商品，系统禁止超卖，请调整数量或先完成生产/入库。"
      />

      <!-- 底部精简结算栏 -->
      <div class="summary-bar">
        <div style="display:flex; align-items:center; gap:16px; flex-wrap:wrap;">
          <div style="display:flex; align-items:center; gap:6px;">
            <span class="field-inline">结算账户：</span>
            <a-select v-model="formState.accountId" allowClear placeholder="选填" size="small" style="width: 150px;">
              <a-select-option v-for="a in accountList" :key="a.id" :value="a.id">{{ a.name }}</a-select-option>
            </a-select>
          </div>
          <div style="display:flex; align-items:center; gap:6px;">
            <span class="field-inline">预收订金(¥)：</span>
            <a-input-number v-model="formState.deposit" :min="0" :max="totalAmount" :precision="2" size="small" style="width: 110px;" />
          </div>
        </div>
        <div class="total-wrap">
          <span>合计 <b>{{ totalQty }}</b> 件</span>
          <span style="margin-left: 16px;">订单总额：<b class="total-money">¥{{ totalAmount.toFixed(2) }}</b></span>
        </div>
      </div>
    </a-spin>

    <customer-modal ref="customerModalForm" @ok="onCustomerAdded"></customer-modal>
  </a-modal>
</template>

<script>
  import moment from 'moment'
  import { getAction, httpAction } from '@/api/manage'
  import { findBySelectCus, getAccount } from '@/api/api'
  import { bomHttp } from '@/utils/bomHttp'
  import CustomerModal from '../../system/modules/CustomerModal'

  export default {
    name: 'SaleOrderModal',
    components: {
      CustomerModal,
      VNodes: {
        functional: true,
        render: (h, ctx) => ctx.props.vnodes
      }
    },
    data () {
      return {
        title: '新增销售订单',
        action: 'add',
        visible: false,
        confirmLoading: false,
        prefixNo: 'XSDD',
        model: {},
        customerList: [],
        accountList: [],
        formState: {
          number: '',
          organId: undefined,
          accountId: undefined,
          deposit: 0,
          remark: ''
        },
        items: [],
        searchSelectedId: undefined,
        searchOptions: [],
        searching: false,
        searchTimer: null,
        columns: [
          { title: '销售商品', key: 'name', width: 250, scopedSlots: { customRender: 'nameSlot' } },
          { title: '单位', dataIndex: 'unit', width: 58, align: 'center' },
          { title: '可用库存', dataIndex: 'stock', width: 86, align: 'right', scopedSlots: { customRender: 'stockSlot' } },
          { title: '下单数量', key: 'operNumber', width: 105, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
          { title: '销售单价(¥)', key: 'unitPrice', width: 115, align: 'center', scopedSlots: { customRender: 'priceSlot' } },
          { title: '金额小计', key: 'subtotal', width: 108, align: 'right', scopedSlots: { customRender: 'subSlot' } },
          { title: '行备注', key: 'remark', width: 120, scopedSlots: { customRender: 'remarkSlot' } },
          { title: '操作', key: 'act', width: 56, align: 'center', scopedSlots: { customRender: 'actSlot' } }
        ]
      }
    },
    computed: {
      modalTitle () {
        if (this.action === 'edit' && this.formState.number) return `编辑销售订单 — ${this.formState.number}`
        if (this.action === 'copyAdd') return '复制新增销售订单'
        return '新增销售订单'
      },
      totalQty () {
        return (this.items || []).reduce((s, it) => s + Math.max(0, Math.round(Number(it.operNumber || 0))), 0)
      },
      totalAmount () {
        return (this.items || []).reduce((s, it) => s + (Number(it.operNumber || 0) * Number(it.unitPrice || 0)), 0)
      },
      hasShortage () {
        return (this.items || []).some(it => Number(it.operNumber || 0) > Number(it.stock || 0))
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
        this.searchSelectedId = undefined
        this.searchOptions = []
        this.visible = true
        this.confirmLoading = true
        try {
          await Promise.all([this.loadCustomers(), this.loadAccounts()])
          if (this.action === 'add' || !this.model.id) {
            const numRes = await getAction('/sequence/buildNumber')
            const seq = (numRes && numRes.data && numRes.data.defaultNumber) || String(Date.now())
            this.formState = {
              number: this.prefixNo + seq,
              organId: undefined,
              accountId: this.defaultAccountId(),
              deposit: 0,
              remark: ''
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
              accountId: this.model.accountId ? Number(this.model.accountId) : undefined,
              deposit: Number(this.model.changeAmount || 0),
              remark: this.model.remark || ''
            }
            const detRes = await getAction('/api/erp-v2/orders/sale-order/items', {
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
              stock: Number(r.stock || 0),
              operNumber: Math.max(1, Math.round(Number(r.operNumber || 1))),
              unitPrice: Number(r.unitPrice || 0),
              remark: r.remark || ''
            }))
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
      defaultAccountId () {
        const def = this.accountList.find(a => a.isDefault) || this.accountList[0]
        return def ? def.id : undefined
      },
      openAddCustomer () {
        this.$refs.customerModalForm.add()
        this.$refs.customerModalForm.title = '新增客户'
      },
      onCustomerAdded () {
        this.loadCustomers()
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
      onSelectAddProduct (id) {
        const m = this.searchOptions.find(x => x.id === id)
        this.$nextTick(() => { this.searchSelectedId = undefined })
        if (!m) return
        const exists = this.items.find(it => it.barCode === m.bar_code)
        if (exists) {
          exists.operNumber = Math.round(Number(exists.operNumber || 0)) + 1
          this.$message.info(`「${m.name}」已在明细中，数量已 +1`)
          return
        }
        this.items.push({
          rowKey: `${m.id}_${Date.now()}`,
          materialId: m.id,
          barCode: m.bar_code,
          name: m.name,
          standard: m.standard || '',
          unit: m.unit || 'PCS',
          stock: Number(m.total_stock || 0),
          operNumber: 1,
          unitPrice: Number(m.sale_price || 0),
          remark: ''
        })
      },
      async handleSubmit (status) {
        if (!this.formState.organId) {
          this.$message.warning('请选择客户！')
          return
        }
        if (!this.items.length) {
          this.$message.warning('请至少添加一条销售商品！')
          return
        }
        for (const it of this.items) {
          const q = Math.round(Number(it.operNumber || 0))
          if (!q || q <= 0) {
            this.$message.warning(`请填写「${it.name}」大于 0 的下单数量！`)
            return
          }
          if (q > Number(it.stock || 0)) {
            this.$message.error(`商品「${it.name}」可用库存不足（可用 ${Math.round(Number(it.stock || 0))}，下单 ${q}），禁止超卖！`)
            return
          }
        }
        const totAmt = Number(this.totalAmount.toFixed(2))
        const rows = this.items.map(it => {
          const qty = Math.round(Number(it.operNumber))
          const up = Number(Number(it.unitPrice || 0).toFixed(2))
          const amt = Number((qty * up).toFixed(2))
          return {
            depotId: '',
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
            remark: it.remark || ''
          }
        })
        const isEdit = this.action === 'edit' && Boolean(this.model.id)
        const billMain = {
          type: '其它',
          subType: '销售订单',
          defaultNumber: this.formState.number,
          number: this.formState.number,
          organId: this.formState.organId,
          operTime: moment().format('YYYY-MM-DD HH:mm:ss'),
          totalPrice: totAmt,
          discount: 0,
          discountMoney: 0,
          discountLastMoney: totAmt,
          accountId: this.formState.accountId || '',
          changeAmount: Number(Number(this.formState.deposit || 0).toFixed(2)),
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
          const url = isEdit ? '/api/erp-v2/orders/sale-order/edit' : '/api/erp-v2/orders/sale-order/add'
          const method = isEdit ? 'put' : 'post'
          const res = await httpAction(url, { info: JSON.stringify(billMain), rows: JSON.stringify(rows) }, method)
          if (res && res.code === 200) {
            this.$message.success(status === '1' ? '销售订单已保存并审核通过' : '销售订单草稿保存成功')
            this.visible = false
            this.$emit('ok')
          } else {
            this.$message.warning((res && res.data && res.data.message) || (res && res.data) || '保存失败')
          }
        } catch (e) {
          this.$message.error('保存销售订单异常')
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
    color: #1890ff;
  }
</style>
