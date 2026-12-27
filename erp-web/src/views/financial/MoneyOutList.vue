<template>
  <a-card :bordered="false" class="fin-card" :bodyStyle="{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, padding: '12px 16px' }">
    <!-- 顶部汇总与筛选 -->
    <div class="top-bar">
      <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
        <a-select v-model="filterSupplierId" allowClear placeholder="全部供应商" style="width: 185px;" @change="loadData">
          <a-select-option value="">全部供应商</a-select-option>
          <a-select-option v-for="s in bySupplier" :key="s.supplier_id" :value="s.supplier_id">
            {{ s.supplier_name }} (¥{{ fmt(s.remain_amount) }})
          </a-select-option>
        </a-select>
        <a-input-search v-model="keyword" placeholder="搜入库单号 / 采购单号 / 供应商 / 物料" style="width: 250px;" allowClear @search="loadData" />
        <a-button icon="reload" @click="loadData">刷新</a-button>
      </div>
      <div style="display:flex; align-items:center; gap:14px; font-size:13px;">
        <span>采购待付总额：<b style="color:#ea580c; font-size:16px;">¥{{ fmt(summary.total_pending) }}</b>（{{ summary.pending_count || 0 }} 笔）</span>
        <span>已累计实付：<b style="color:#1890ff;">¥{{ fmt(summary.total_paid) }}</b></span>
      </div>
    </div>

    <!-- 按供应商快捷应付汇总标签（点击一键筛选该供应商） -->
    <div v-if="bySupplier.length > 0 && activeTab === 'pending'" class="partner-strip">
      <span style="font-size:12px; color:#64748b;">按供应商待付汇总（点击筛选）：</span>
      <a-tag
        v-for="s in bySupplier"
        :key="s.supplier_id"
        :color="filterSupplierId === s.supplier_id ? 'orange' : ''"
        style="cursor:pointer;"
        @click="toggleSupplierFilter(s.supplier_id)"
      >
        {{ s.supplier_name }}：¥{{ fmt(s.remain_amount) }}（{{ s.bill_count }}笔）
      </a-tag>
    </div>

    <a-tabs v-model="activeTab" class="flex-tabs">
      <a-tab-pane key="pending" :tab="`采购待付款 / 应付账款 (${pendingList.length})`">
        <div style="margin-bottom: 8px; display:flex; align-items:center; justify-content:space-between;">
          <a-button type="primary" icon="pay-circle" :disabled="selectedRowKeys.length === 0" @click="openSettleModal">
            合并付款核销{{ selectedRowKeys.length ? ` (${selectedRowKeys.length} 笔，共 ¥${fmt(selectedRemainSum)})` : '' }}
          </a-button>
          <span style="font-size:12px; color:#64748b;">提示：点击上方供应商标签筛选同一供应商后，勾选多笔采购入库单即可一键合并付款</span>
        </div>
        <a-table
          size="small"
          bordered
          rowKey="bill_id"
          :columns="pendingColumns"
          :dataSource="pendingList"
          :loading="loading"
          :rowSelection="{ selectedRowKeys, onChange: onSelectChange }"
          :scroll="{ y: tableScrollY, x: 1050 }"
          :pagination="{ pageSize: 20, showSizeChanger: true, pageSizeOptions: ['20', '50', '100'], showTotal: t => `共 ${t} 笔待付入库单` }"
        >
          <span slot="remainSlot" slot-scope="t">
            <b style="color:#ea580c;">¥{{ fmt(t) }}</b>
          </span>
          <span slot="actSlot" slot-scope="t, r">
            <a @click="openSingleSettle(r)">付款核销</a>
          </span>
        </a-table>
      </a-tab-pane>

      <a-tab-pane key="outsource" :tab="`委外贴片加工费结算 (${outsourceList.length})`">
        <a-table
          size="small"
          bordered
          rowKey="id"
          :columns="outsourceColumns"
          :dataSource="outsourceList"
          :loading="loading"
          :scroll="{ y: tableScrollY + 34, x: 900 }"
          :pagination="{ pageSize: 20, showTotal: t => `共 ${t} 张委外加工单` }"
        >
          <span slot="woStatusSlot" slot-scope="s">
            <a-tag v-if="s === 'COMPLETED'" color="green">已完工</a-tag>
            <a-tag v-else-if="s === 'PARTIAL_COMPLETED'" color="blue">部分完工</a-tag>
            <a-tag v-else color="orange">已发料加工中</a-tag>
          </span>
          <span slot="woFeeSlot" slot-scope="t">
            <b style="color:#1890ff;">¥{{ fmt(t) }}</b>
          </span>
          <span slot="woActSlot" slot-scope="t, r">
            <a @click="openOutsourceFeeModal(r)">登记加工费付款</a>
          </span>
        </a-table>
      </a-tab-pane>

      <a-tab-pane key="records" :tab="`付款流水记录 (${recordsList.length})`">
        <a-table
          size="small"
          bordered
          rowKey="id"
          :columns="recordColumns"
          :dataSource="recordsList"
          :loading="loading"
          :scroll="{ y: tableScrollY + 34, x: 980 }"
          :pagination="{ pageSize: 20, showTotal: t => `共 ${t} 条付款记录` }"
        >
          <span slot="amtSlot" slot-scope="t">
            <b style="color:#ef4444;">-¥{{ fmt(t) }}</b>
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
                <a-popconfirm title="确定失效该付款单吗？" @confirm="() => handleInvalidateVoucher(r)">
                  <a style="color:#ff4d4f;">失效</a>
                </a-popconfirm>
              </template>
            </template>
            <span v-else style="color:#94a3b8;">-</span>
          </span>
        </a-table>
      </a-tab-pane>
    </a-tabs>

    <!-- 采购应付合并付款弹窗 -->
    <a-modal
      :title="`供应商付款核销 — ${settleSupplierName}`"
      :width="720"
      :visible="settleVisible"
      :confirmLoading="settleSaving"
      @cancel="settleVisible = false"
    >
      <template slot="footer">
        <a-button @click="settleVisible = false">取消</a-button>
        <a-button :loading="settleSaving" @click="submitSettle('0')">保存（待审核）</a-button>
        <a-button type="primary" icon="check" :loading="settleSaving" @click="submitSettle('1')">保存并审核付款</a-button>
      </template>

      <a-row :gutter="12" style="margin-bottom: 12px;">
        <a-col :span="12">
          <div class="field-label">付款账户 <span class="req">*</span></div>
          <a-select v-model="settleForm.account_id" placeholder="请选择付款账户" style="width: 100%;">
            <a-select-option v-for="a in accounts" :key="a.id" :value="a.id">
              {{ a.name }}（余额 ¥{{ fmt(a.current_balance) }}）
            </a-select-option>
          </a-select>
        </a-col>
        <a-col :span="12">
          <div class="field-label">付款备注（选填）</div>
          <a-input v-model="settleForm.remark" placeholder="如：对公网银流水号、月结对账单号" />
        </a-col>
      </a-row>

      <a-table
        size="small"
        bordered
        rowKey="bill_id"
        :columns="settleCols"
        :dataSource="settleForm.items"
        :pagination="false"
        :scroll="{ y: 260 }"
      >
        <span slot="payAmtSlot" slot-scope="t, r">
          <a-input-number v-model="r.amount" :min="0.01" :max="r.remain_amount" :precision="2" size="small" style="width: 110px;" />
        </span>
      </a-table>

      <div style="text-align:right; margin-top:10px; font-size:14px;">
        本次实付合计：<b style="color:#ef4444; font-size:17px;">¥{{ fmt(settleTotal) }}</b>
      </div>
    </a-modal>

    <!-- 委外贴片加工费付款弹窗 -->
    <a-modal
      :title="`登记委外加工费付款 — ${woFeeTarget ? woFeeTarget.wo_no : ''}`"
      :width="500"
      :visible="woFeeVisible"
      :confirmLoading="woFeeSaving"
      @cancel="woFeeVisible = false"
    >
      <template slot="footer">
        <a-button @click="woFeeVisible = false">取消</a-button>
        <a-button :loading="woFeeSaving" @click="submitWoFee('0')">保存（待审核）</a-button>
        <a-button type="primary" icon="check" :loading="woFeeSaving" @click="submitWoFee('1')">保存并审核付款</a-button>
      </template>

      <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 17 }">
        <a-form-item label="贴片加工厂">
          <b>{{ woFeeTarget ? woFeeTarget.supplier_name : '' }}</b>
          <span v-if="woFeeTarget" style="color:#64748b; margin-left:8px;">({{ woFeeTarget.bom_name }} · 完工 {{ woFeeTarget.completed_qty }}/{{ woFeeTarget.plan_qty }})</span>
        </a-form-item>
        <a-form-item label="付款账户" :required="true">
          <a-select v-model="woFeeForm.account_id" placeholder="请选择付款账户">
            <a-select-option v-for="a in accounts" :key="a.id" :value="a.id">
              {{ a.name }}（余额 ¥{{ fmt(a.current_balance) }}）
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="本批加工费(¥)" :required="true">
          <a-input-number v-model="woFeeForm.outsource_fee" :min="0.01" :precision="2" style="width: 100%;" placeholder="请输入贴片厂本批报价金额" />
        </a-form-item>
        <a-form-item label="备注">
          <a-input v-model="woFeeForm.remark" placeholder="如：对账单号、含税/不含税说明" />
        </a-form-item>
      </a-form>
    </a-modal>
  </a-card>
</template>

<script>
  import { bomHttp, bomErrMsg } from '@/utils/bomHttp'

  export default {
    name: 'MoneyOutList',
    data () {
      return {
        loading: false,
        activeTab: 'pending',
        filterSupplierId: '',
        keyword: '',
        pendingList: [],
        bySupplier: [],
        outsourceList: [],
        recordsList: [],
        summary: {},
        accounts: [],
        selectedRowKeys: [],
        selectedRows: [],
        settleVisible: false,
        settleSaving: false,
        settleSupplierName: '',
        settleForm: {
          supplier_id: undefined,
          account_id: undefined,
          remark: '',
          items: []
        },
        woFeeVisible: false,
        woFeeSaving: false,
        woFeeTarget: null,
        woFeeForm: {
          account_id: undefined,
          outsource_fee: undefined,
          remark: ''
        },
        tableScrollY: 370,
        pendingColumns: [
          { title: '采购入库单号', dataIndex: 'bill_no', width: 165 },
          { title: '供应商', dataIndex: 'supplier_name', width: 120, ellipsis: true },
          { title: '关联采购订单', dataIndex: 'link_number', width: 155, customRender: t => t || '-' },
          { title: '入库物料', dataIndex: 'materials_summary', width: 200, ellipsis: true },
          { title: '入库时间', dataIndex: 'bill_time', width: 145 },
          { title: '应付总额', dataIndex: 'need_amount', width: 95, align: 'right', customRender: t => '¥' + Number(t || 0).toFixed(2) },
          { title: '已付金额', dataIndex: 'paid_amount', width: 92, align: 'right', customRender: t => '¥' + Number(t || 0).toFixed(2) },
          { title: '待付欠款', dataIndex: 'remain_amount', width: 105, align: 'right', scopedSlots: { customRender: 'remainSlot' } },
          { title: '操作', key: 'act', width: 90, align: 'center', fixed: 'right', scopedSlots: { customRender: 'actSlot' } }
        ],
        outsourceColumns: [
          { title: '委外加工单号', dataIndex: 'wo_no', width: 165 },
          { title: '贴片加工厂', dataIndex: 'supplier_name', width: 130, ellipsis: true },
          { title: '关联 BOM', dataIndex: 'bom_name', width: 160, ellipsis: true },
          { title: '完工 / 计划', key: 'qty', width: 105, align: 'center', customRender: (t, r) => `${r.completed_qty} / ${r.plan_qty} 套` },
          { title: '状态', dataIndex: 'status', width: 115, align: 'center', scopedSlots: { customRender: 'woStatusSlot' } },
          { title: '累计已结加工费', dataIndex: 'paid_fee', width: 125, align: 'right', scopedSlots: { customRender: 'woFeeSlot' } },
          { title: '创建时间', dataIndex: 'create_time', width: 150 },
          { title: '操作', key: 'act', width: 130, align: 'center', fixed: 'right', scopedSlots: { customRender: 'woActSlot' } }
        ],
        recordColumns: [
          { title: '付款单号', dataIndex: 'bill_no', width: 165 },
          { title: '状态', dataIndex: 'status', width: 85, align: 'center', scopedSlots: { customRender: 'statusSlot' } },
          { title: '供应商 / 贴片厂', dataIndex: 'supplier_name', width: 135, ellipsis: true },
          { title: '付款账户', dataIndex: 'account_name', width: 120, ellipsis: true },
          { title: '实付金额', dataIndex: 'amount', width: 115, align: 'right', scopedSlots: { customRender: 'amtSlot' } },
          { title: '核销单据', dataIndex: 'linked_bills', width: 185, ellipsis: true, customRender: t => t || '-' },
          { title: '付款时间', dataIndex: 'bill_time', width: 150 },
          { title: '备注', dataIndex: 'remark', ellipsis: true },
          { title: '操作', key: 'act', width: 110, align: 'center', fixed: 'right', scopedSlots: { customRender: 'recActSlot' } }
        ],
        settleCols: [
          { title: '入库单号', dataIndex: 'bill_no', width: 165 },
          { title: '入库物料', dataIndex: 'materials_summary', ellipsis: true },
          { title: '剩余应付', dataIndex: 'remain_amount', width: 95, align: 'right', customRender: t => '¥' + Number(t || 0).toFixed(2) },
          { title: '本次实付(¥)', key: 'amount', width: 125, align: 'center', scopedSlots: { customRender: 'payAmtSlot' } }
        ]
      }
    },
    computed: {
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
        this.tableScrollY = Math.max(270, document.documentElement.clientHeight - 345)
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
          if (this.filterSupplierId) params.supplier_id = this.filterSupplierId
          const r = await bomHttp.get('/api/erp-v2/finance/payables', { params })
          const d = (r && r.data) || {}
          this.pendingList = d.pending || []
          this.bySupplier = d.by_supplier || []
          this.outsourceList = d.outsource_orders || []
          this.recordsList = d.records || []
          this.summary = d.summary || {}
        } catch (e) {
          this.$message.error(bomErrMsg(e, '加载应付账款失败'))
        } finally {
          this.loading = false
        }
      },
      toggleSupplierFilter (sid) {
        this.filterSupplierId = this.filterSupplierId === sid ? '' : sid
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
        const sids = Array.from(new Set(rows.map(r => r.supplier_id)))
        if (sids.length > 1) {
          this.$message.warning('一次合并付款仅支持勾选同一供应商的采购入库单（可先点击上方供应商标签筛选）！')
          return
        }
        const defAcc = this.accounts.find(a => a.is_default) || this.accounts[0]
        this.settleSupplierName = rows[0].supplier_name
        this.settleForm = {
          supplier_id: rows[0].supplier_id,
          account_id: defAcc ? defAcc.id : undefined,
          remark: '',
          items: rows.map(r => ({
            bill_id: r.bill_id,
            bill_no: r.bill_no,
            materials_summary: r.materials_summary,
            remain_amount: r.remain_amount,
            amount: r.remain_amount
          }))
        }
        this.settleVisible = true
      },
      async submitSettle (status) {
        if (!this.settleForm.account_id) {
          this.$message.warning('请选择付款账户')
          return
        }
        this.settleSaving = true
        try {
          await bomHttp.post('/api/erp-v2/finance/payables/settle', { ...this.settleForm, status })
          this.$message.success(status === '1' ? '供应商付款已审核出账' : '付款单已保存（待审核）')
          this.settleVisible = false
          this.loadData()
          this.loadAccounts()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '付款核销失败'))
        } finally {
          this.settleSaving = false
        }
      },
      openOutsourceFeeModal (wo) {
        const defAcc = this.accounts.find(a => a.is_default) || this.accounts[0]
        this.woFeeTarget = wo
        this.woFeeForm = {
          account_id: defAcc ? defAcc.id : undefined,
          outsource_fee: undefined,
          remark: ''
        }
        this.woFeeVisible = true
      },
      async submitWoFee (status) {
        if (!this.woFeeForm.account_id) {
          this.$message.warning('请选择付款账户')
          return
        }
        if (!this.woFeeForm.outsource_fee || Number(this.woFeeForm.outsource_fee) <= 0) {
          this.$message.warning('请输入大于 0 的本批加工费金额')
          return
        }
        this.woFeeSaving = true
        try {
          await bomHttp.post('/api/erp-v2/finance/payables/settle', {
            supplier_id: this.woFeeTarget.supplier_id,
            account_id: this.woFeeForm.account_id,
            outsource_id: this.woFeeTarget.id,
            outsource_fee: this.woFeeForm.outsource_fee,
            remark: this.woFeeForm.remark,
            status
          })
          this.$message.success(status === '1' ? '委外加工费已审核付款' : '加工费付款单已保存（待审核）')
          this.woFeeVisible = false
          this.loadData()
          this.loadAccounts()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '登记加工费失败'))
        } finally {
          this.woFeeSaving = false
        }
      },
      handleAuditVoucher (row) {
        this.$auditDecision({
          title: `供应商付款单审核 — ${row.bill_no}`,
          passHint: '审核通过后立即从付款账户扣款并核减供应商应付欠款。',
          onConfirm: ({ status, auditRemark }) => bomHttp.post(`/api/erp-v2/finance/vouchers/${row.id}/audit`, { status, auditRemark }),
          onSuccess: ({ status }) => {
            this.$message.success(status === '4' ? '已标记为审核不通过' : '审核通过，已出账')
            this.loadData()
            this.loadAccounts()
          }
        })
      },
      async handleInvalidateVoucher (row) {
        try {
          await bomHttp.delete(`/api/erp-v2/finance/vouchers/${row.id}`)
          this.$message.success('付款单已失效')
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
    background: #fff7ed;
    border-radius: 4px;
    border: 1px solid #fed7aa;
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
