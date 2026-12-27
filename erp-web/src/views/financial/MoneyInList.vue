<template>
  <a-card :bordered="false" class="fin-card" :bodyStyle="{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, padding: '12px 16px' }">
    <!-- 顶部汇总与筛选 -->
    <div class="top-bar">
      <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
        <a-select v-model="filterCustomerId" allowClear placeholder="全部客户" style="width: 170px;" @change="loadData">
          <a-select-option value="">全部客户</a-select-option>
          <a-select-option v-for="c in customerOptions" :key="c.customer_id" :value="c.customer_id">
            {{ c.customer_name }} (¥{{ fmt(c.remain_amount) }})
          </a-select-option>
        </a-select>
        <a-input-search v-model="keyword" placeholder="搜单号 / 客户 / 备注" style="width: 220px;" allowClear @search="loadData" />
        <a-button icon="reload" @click="loadData">刷新</a-button>
      </div>
      <div style="display:flex; align-items:center; gap:14px; font-size:13px;">
        <span>待收应收总额：<b style="color:#ea580c; font-size:16px;">¥{{ fmt(summary.total_pending) }}</b>（{{ summary.pending_count || 0 }} 笔）</span>
        <span>已累计实收：<b style="color:#16a34a;">¥{{ fmt(summary.total_received) }}</b></span>
      </div>
    </div>

    <!-- 按客户快捷应收汇总标签 -->
    <div v-if="byCustomer.length > 0 && activeTab === 'pending'" class="partner-strip">
      <span style="font-size:12px; color:#64748b;">按客户待收汇总：</span>
      <a-tag
        v-for="c in byCustomer"
        :key="c.customer_id"
        :color="filterCustomerId === c.customer_id ? 'blue' : ''"
        style="cursor:pointer;"
        @click="toggleCustomerFilter(c.customer_id)"
      >
        {{ c.customer_name }}：¥{{ fmt(c.remain_amount) }}（{{ c.bill_count }}笔）
      </a-tag>
    </div>

    <a-tabs v-model="activeTab" class="flex-tabs">
      <a-tab-pane key="pending" :tab="`待收款 / 应收账款 (${pendingList.length})`">
        <div style="margin-bottom: 8px; display:flex; align-items:center; justify-content:space-between;">
          <a-button type="primary" icon="dollar" :disabled="selectedRowKeys.length === 0" @click="openSettleModal">
            合并收款核销{{ selectedRowKeys.length ? ` (${selectedRowKeys.length} 笔，共 ¥${fmt(selectedRemainSum)})` : '' }}
          </a-button>
          <span style="font-size:12px; color:#64748b;">提示：勾选同一客户的 1 笔或多笔欠款单据即可一步收款核销</span>
        </div>
        <a-table
          size="small"
          bordered
          rowKey="bill_id"
          :columns="pendingColumns"
          :dataSource="pendingList"
          :loading="loading"
          :rowSelection="{ selectedRowKeys, onChange: onSelectChange }"
          :scroll="{ y: tableScrollY, x: 960 }"
          :pagination="{ pageSize: 20, showTotal: t => `共 ${t} 笔待收款单据` }"
        >
          <span slot="remainSlot" slot-scope="t">
            <b style="color:#ea580c;">¥{{ fmt(t) }}</b>
          </span>
          <span slot="actSlot" slot-scope="t, r">
            <a @click="openSingleSettle(r)">收款核销</a>
          </span>
        </a-table>
      </a-tab-pane>

      <a-tab-pane key="records" :tab="`收款流水记录 (${recordsList.length})`">
        <a-table
          size="small"
          bordered
          rowKey="id"
          :columns="recordColumns"
          :dataSource="recordsList"
          :loading="loading"
          :scroll="{ y: tableScrollY + 34, x: 980 }"
          :pagination="{ pageSize: 20, showTotal: t => `共 ${t} 条收款记录` }"
        >
          <span slot="srcSlot" slot-scope="t">
            <a-tag :color="t === '收款核销单' ? 'blue' : 'green'">{{ t }}</a-tag>
          </span>
          <span slot="amtSlot" slot-scope="t">
            <b style="color:#16a34a;">+¥{{ fmt(t) }}</b>
          </span>
          <span slot="statusSlot" slot-scope="s, r">
            <a-tag v-if="s === '1'" color="green">已审核</a-tag>
            <a-tag v-else-if="s === '0'" color="red">未审核</a-tag>
            <a-tooltip v-else-if="s === '4'" :title="r.audit_remark || '审核不通过'">
              <a-tag color="volcano">审核不通过</a-tag>
            </a-tooltip>
          </span>
          <span slot="recActSlot" slot-scope="t, r" style="white-space: nowrap;">
            <template v-if="r.can_manage && (r.status === '0' || r.status === '4')">
              <a @click="handleAuditVoucher(r)">审核</a>
              <template v-if="r.status === '0'">
                <a-divider type="vertical" />
                <a-popconfirm title="确定失效该收款单吗？" @confirm="() => handleInvalidateVoucher(r)">
                  <a style="color:#ff4d4f;">失效</a>
                </a-popconfirm>
              </template>
            </template>
            <span v-else style="color:#94a3b8;">-</span>
          </span>
        </a-table>
      </a-tab-pane>
    </a-tabs>

    <!-- 收款核销弹窗 -->
    <a-modal
      :title="`客户收款核销 — ${settleCustomerName}`"
      :width="680"
      :visible="settleVisible"
      :confirmLoading="settleSaving"
      @cancel="settleVisible = false"
    >
      <template slot="footer">
        <a-button @click="settleVisible = false">取消</a-button>
        <a-button :loading="settleSaving" @click="submitSettle('0')">保存（待审核）</a-button>
        <a-button type="primary" icon="check" :loading="settleSaving" @click="submitSettle('1')">保存并审核入账</a-button>
      </template>

      <a-row :gutter="12" style="margin-bottom: 12px;">
        <a-col :span="12">
          <div class="field-label">收款账户 <span class="req">*</span></div>
          <a-select v-model="settleForm.account_id" placeholder="请选择收款账户" style="width: 100%;">
            <a-select-option v-for="a in accounts" :key="a.id" :value="a.id">
              {{ a.name }}（余额 ¥{{ fmt(a.current_balance) }}）
            </a-select-option>
          </a-select>
        </a-col>
        <a-col :span="12">
          <div class="field-label">收款备注（选填）</div>
          <a-input v-model="settleForm.remark" placeholder="如：银行转账回单号、微信对账备注" />
        </a-col>
      </a-row>

      <a-table
        size="small"
        bordered
        rowKey="bill_id"
        :columns="settleCols"
        :dataSource="settleForm.items"
        :pagination="false"
        :scroll="{ y: 240 }"
      >
        <span slot="payAmtSlot" slot-scope="t, r">
          <a-input-number v-model="r.amount" :min="0.01" :max="r.remain_amount" :precision="2" size="small" style="width: 110px;" />
        </span>
      </a-table>

      <div style="text-align:right; margin-top:10px; font-size:14px;">
        本次核销合计：<b style="color:#16a34a; font-size:17px;">¥{{ fmt(settleTotal) }}</b>
      </div>
    </a-modal>
  </a-card>
</template>

<script>
  import { bomHttp, bomErrMsg } from '@/utils/bomHttp'

  export default {
    name: 'MoneyInList',
    data () {
      return {
        loading: false,
        activeTab: 'pending',
        filterCustomerId: '',
        keyword: '',
        pendingList: [],
        byCustomer: [],
        recordsList: [],
        summary: {},
        accounts: [],
        selectedRowKeys: [],
        selectedRows: [],
        settleVisible: false,
        settleSaving: false,
        settleCustomerName: '',
        settleForm: {
          customer_id: undefined,
          account_id: undefined,
          remark: '',
          items: []
        },
        tableScrollY: 380,
        pendingColumns: [
          { title: '销售出库单号', dataIndex: 'bill_no', width: 165 },
          { title: '客户', dataIndex: 'customer_name', width: 135, ellipsis: true },
          { title: '关联销售订单', dataIndex: 'link_number', width: 155, customRender: t => t || '-' },
          { title: '出库时间', dataIndex: 'bill_time', width: 150 },
          { title: '应收总额', dataIndex: 'need_amount', width: 100, align: 'right', customRender: t => '¥' + Number(t || 0).toFixed(2) },
          { title: '已收金额', dataIndex: 'paid_amount', width: 100, align: 'right', customRender: t => '¥' + Number(t || 0).toFixed(2) },
          { title: '待收欠款', dataIndex: 'remain_amount', width: 110, align: 'right', scopedSlots: { customRender: 'remainSlot' } },
          { title: '备注', dataIndex: 'remark', ellipsis: true },
          { title: '操作', key: 'act', width: 95, align: 'center', fixed: 'right', scopedSlots: { customRender: 'actSlot' } }
        ],
        recordColumns: [
          { title: '单号', dataIndex: 'bill_no', width: 165 },
          { title: '收款来源', dataIndex: 'source', width: 120, align: 'center', scopedSlots: { customRender: 'srcSlot' } },
          { title: '状态', dataIndex: 'status', width: 85, align: 'center', scopedSlots: { customRender: 'statusSlot' } },
          { title: '客户', dataIndex: 'customer_name', width: 135, ellipsis: true },
          { title: '收款账户', dataIndex: 'account_name', width: 120, ellipsis: true },
          { title: '实收金额', dataIndex: 'amount', width: 115, align: 'right', scopedSlots: { customRender: 'amtSlot' } },
          { title: '核销单据', dataIndex: 'linked_bills', width: 165, ellipsis: true },
          { title: '时间', dataIndex: 'bill_time', width: 150 },
          { title: '备注', dataIndex: 'remark', ellipsis: true },
          { title: '操作', key: 'act', width: 110, align: 'center', fixed: 'right', scopedSlots: { customRender: 'recActSlot' } }
        ],
        settleCols: [
          { title: '欠款单号', dataIndex: 'bill_no', width: 170 },
          { title: '应收总额', dataIndex: 'need_amount', width: 100, align: 'right', customRender: t => '¥' + Number(t || 0).toFixed(2) },
          { title: '剩余待收', dataIndex: 'remain_amount', width: 100, align: 'right', customRender: t => '¥' + Number(t || 0).toFixed(2) },
          { title: '本次实收(¥)', key: 'amount', width: 130, align: 'center', scopedSlots: { customRender: 'payAmtSlot' } }
        ]
      }
    },
    computed: {
      customerOptions () {
        return this.byCustomer || []
      },
      selectedRemainSum () {
        return (this.selectedRows || []).reduce((s, r) => s + Number(r.remain_amount || 0), 0)
      },
      settleTotal () {
        return (this.settleForm.items || []).reduce((s, r) => s + Number(r.amount || 0), 0)
      }
    },
    mounted () {
      this.calcScrollY()
      window.addEventListener('resize', this.calcScrollY)
      this.loadAccounts()
      this.loadData()
    },
    beforeDestroy () {
      window.removeEventListener('resize', this.calcScrollY)
    },
    methods: {
      fmt (v) {
        return Number(v || 0).toFixed(2)
      },
      calcScrollY () {
        this.tableScrollY = Math.max(280, document.documentElement.clientHeight - 335)
      },
      async loadAccounts () {
        try {
          const r = await bomHttp.get('/api/erp-v2/finance/overview')
          this.accounts = ((r && r.data && r.data.accounts) || []).filter(a => a.enabled)
        } catch (e) {}
      },
      async loadData () {
        this.loading = true
        this.selectedRowKeys = []
        this.selectedRows = []
        try {
          const params = { q: (this.keyword || '').trim() }
          if (this.filterCustomerId) params.customer_id = this.filterCustomerId
          const r = await bomHttp.get('/api/erp-v2/finance/receivables', { params })
          const d = (r && r.data) || {}
          this.pendingList = d.pending || []
          this.byCustomer = d.by_customer || []
          this.recordsList = d.records || []
          this.summary = d.summary || {}
        } catch (e) {
          this.$message.error(bomErrMsg(e, '加载应收账款失败'))
        } finally {
          this.loading = false
        }
      },
      toggleCustomerFilter (cid) {
        this.filterCustomerId = this.filterCustomerId === cid ? '' : cid
        this.loadData()
      },
      onSelectChange (keys, rows) {
        this.selectedRowKeys = keys
        this.selectedRows = rows
      },
      openSingleSettle (row) {
        this.openSettleWithRows([row])
      },
      openSettleModal () {
        this.openSettleWithRows(this.selectedRows)
      },
      openSettleWithRows (rows) {
        if (!rows || !rows.length) return
        const cids = Array.from(new Set(rows.map(r => r.customer_id)))
        if (cids.length > 1) {
          this.$message.warning('一次合并收款核销仅支持勾选同一客户的欠款单据！')
          return
        }
        const defAcc = this.accounts.find(a => a.is_default) || this.accounts[0]
        this.settleCustomerName = rows[0].customer_name
        this.settleForm = {
          customer_id: rows[0].customer_id,
          account_id: defAcc ? defAcc.id : undefined,
          remark: '',
          items: rows.map(r => ({
            bill_id: r.bill_id,
            bill_no: r.bill_no,
            need_amount: r.need_amount,
            remain_amount: r.remain_amount,
            amount: r.remain_amount
          }))
        }
        this.settleVisible = true
      },
      async submitSettle (status) {
        if (!this.settleForm.account_id) {
          this.$message.warning('请选择收款账户')
          return
        }
        this.settleSaving = true
        try {
          await bomHttp.post('/api/erp-v2/finance/receivables/settle', { ...this.settleForm, status })
          this.$message.success(status === '1' ? '收款核销已审核入账' : '收款单已保存（待审核）')
          this.settleVisible = false
          this.loadData()
          this.loadAccounts()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '收款核销失败'))
        } finally {
          this.settleSaving = false
        }
      },
      handleAuditVoucher (row) {
        this.$auditDecision({
          title: `收款核销单审核 — ${row.bill_no}`,
          passHint: '审核通过后立即计入收款账户余额并核减客户欠款。',
          onConfirm: ({ status, auditRemark }) => bomHttp.post(`/api/erp-v2/finance/vouchers/${row.id}/audit`, { status, auditRemark }),
          onSuccess: ({ status }) => {
            this.$message.success(status === '4' ? '已标记为审核不通过' : '审核通过，已入账')
            this.loadData()
            this.loadAccounts()
          }
        })
      },
      async handleInvalidateVoucher (row) {
        try {
          await bomHttp.delete(`/api/erp-v2/finance/vouchers/${row.id}`)
          this.$message.success('收款单已失效')
          this.loadData()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '失效失败'))
        }
      }
    }
  }
</script>

<style scoped>
  .fin-card {
    height: calc(100vh - 96px);
    display: flex;
    flex-direction: column;
  }
  .top-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    margin-bottom: 8px;
  }
  .partner-strip {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 8px;
    padding: 6px 10px;
    background: #f8fafc;
    border-radius: 4px;
    border: 1px solid #e2e8f0;
  }
  .field-label {
    font-size: 12px;
    color: #475569;
    margin-bottom: 4px;
    font-weight: 500;
  }
  .req {
    color: #ff4d4f;
  }
</style>
