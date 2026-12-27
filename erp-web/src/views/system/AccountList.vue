<template>
  <div class="fin-page">
    <!-- 顶部 4 项资金总览 KPI -->
    <a-row :gutter="12" style="margin-bottom: 12px; flex-shrink: 0;">
      <a-col :span="6">
        <div class="kpi-card">
          <div class="kpi-label">总资金实时余额（启用账户）</div>
          <div class="kpi-val" style="color: #1890ff;">¥{{ fmt(kpis.total_balance) }}</div>
          <div class="kpi-sub">共 {{ enabledAccountCount }} 个启用账户</div>
        </div>
      </a-col>
      <a-col :span="6">
        <div class="kpi-card">
          <div class="kpi-label">本月资金流入 / 流出</div>
          <div class="kpi-val" style="font-size: 18px;">
            <span style="color: #16a34a;">+¥{{ fmt(kpis.month_in) }}</span>
            <span style="color: #cbd5e1; margin: 0 6px;">/</span>
            <span style="color: #ef4444;">-¥{{ fmt(kpis.month_out) }}</span>
          </div>
          <div class="kpi-sub">本月净现金流：¥{{ fmt(Number(kpis.month_in || 0) - Number(kpis.month_out || 0)) }}</div>
        </div>
      </a-col>
      <a-col :span="6">
        <div class="kpi-card clickable" @click="$router.push('/financial/money_in')">
          <div class="kpi-label">客户待收应收账款 <a-icon type="right" style="font-size: 11px;" /></div>
          <div class="kpi-val" style="color: #0284c7;">¥{{ fmt(kpis.total_receivable) }}</div>
          <div class="kpi-sub">{{ kpis.pending_receivable_count || 0 }} 笔待收款单据（点击核销）</div>
        </div>
      </a-col>
      <a-col :span="6">
        <div class="kpi-card clickable" @click="$router.push('/financial/money_out')">
          <div class="kpi-label">供应商待付应付账款 <a-icon type="right" style="font-size: 11px;" /></div>
          <div class="kpi-val" style="color: #ea580c;">¥{{ fmt(kpis.total_payable) }}</div>
          <div class="kpi-sub">{{ kpis.pending_payable_count || 0 }} 笔待付款单据（点击付款）</div>
        </div>
      </a-col>
    </a-row>

    <!-- 资金账户卡片列表 -->
    <a-card size="small" :bordered="false" style="margin-bottom: 12px; flex-shrink: 0;">
      <div slot="title" style="display:flex; align-items:center; justify-content:space-between;">
        <span style="font-weight:600;">资金账户列表（实时余额 = 期初 + 业务实收实退 + 财务收付款/转账）</span>
        <div style="display:flex; gap:8px;">
          <a-button size="small" icon="swap" @click="openTransferModal" :disabled="enabledAccountCount < 2">账户转账</a-button>
          <a-button size="small" type="primary" icon="plus" @click="handleAdd">新增账户</a-button>
          <a-button size="small" icon="reload" @click="loadAll">刷新</a-button>
        </div>
      </div>
      <a-table
        size="small"
        bordered
        rowKey="id"
        :columns="accColumns"
        :dataSource="accounts"
        :loading="loading"
        :pagination="false"
      >
        <span slot="nameSlot" slot-scope="t, r">
          <span style="font-weight: 600; color: #1e293b;">{{ t }}</span>
          <a-tag v-if="r.is_default" color="blue" style="margin-left: 6px;">默认</a-tag>
          <a-tag v-if="!r.enabled" style="margin-left: 4px;">已停用</a-tag>
        </span>
        <span slot="balSlot" slot-scope="t">
          <span :style="{ fontWeight: 700, color: Number(t || 0) >= 0 ? '#1890ff' : '#ef4444' }">¥{{ fmt(t) }}</span>
        </span>
        <span slot="inOutSlot" slot-scope="t, r">
          <span style="color:#16a34a;">+{{ fmt(r.month_in) }}</span>
          <span style="color:#cbd5e1; margin:0 4px;">/</span>
          <span style="color:#ef4444;">-{{ fmt(r.month_out) }}</span>
        </span>
        <span slot="actSlot" slot-scope="t, r" style="white-space: nowrap;">
          <a @click="filterByAccount(r.id)">只看流水</a>
          <a-divider type="vertical" />
          <a @click="handleEdit(r)">编辑</a>
          <template v-if="!r.is_default && r.enabled">
            <a-divider type="vertical" />
            <a-popconfirm title="确定设为默认结算账户吗？" @confirm="() => handleSetDefault(r.id)">
              <a>设为默认</a>
            </a-popconfirm>
          </template>
          <a-divider type="vertical" />
          <a-popconfirm title="确定停用/删除该账户吗？" @confirm="() => handleDelete(r.id)">
            <a style="color:#ff4d4f;">删除</a>
          </a-popconfirm>
        </span>
      </a-table>
    </a-card>

    <!-- 全量实时资金流水 -->
    <a-card size="small" :bordered="false" class="ledger-card" :bodyStyle="{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, padding: '10px 14px' }">
      <div class="toolbar">
        <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
          <span style="font-weight: 600; color: #1e293b;">全量资金流水</span>
          <a-select v-model="ledgerQuery.account_id" allowClear placeholder="全部账户" size="small" style="width: 150px;" @change="loadLedger">
            <a-select-option value="">全部账户</a-select-option>
            <a-select-option v-for="a in accounts" :key="a.id" :value="a.id">{{ a.name }}</a-select-option>
          </a-select>
          <a-select v-model="ledgerQuery.direction" size="small" style="width: 110px;" @change="loadLedger">
            <a-select-option value="ALL">全部方向</a-select-option>
            <a-select-option value="IN">仅流入(+)</a-select-option>
            <a-select-option value="OUT">仅流出(-)</a-select-option>
          </a-select>
          <a-input-search
            v-model="ledgerQuery.q"
            placeholder="搜单号 / 业务类型 / 往来单位 / 备注"
            size="small"
            style="width: 240px;"
            allowClear
            @search="loadLedger"
          />
          <a-button size="small" @click="resetLedgerFilter">重置</a-button>
        </div>
        <div style="font-size: 12px; color: #475569;">
          共 <b>{{ ledgerSummary.count || 0 }}</b> 笔 ｜ 流入 <b style="color:#16a34a;">+¥{{ fmt(ledgerSummary.total_in) }}</b> ｜ 流出 <b style="color:#ef4444;">-¥{{ fmt(ledgerSummary.total_out) }}</b>
        </div>
      </div>

      <div style="flex: 1; min-height: 0;">
        <a-table
          size="small"
          bordered
          rowKey="uid"
          :columns="ledgerColumns"
          :dataSource="ledgerItems"
          :loading="ledgerLoading"
          :scroll="{ y: ledgerScrollY, x: 960 }"
          :pagination="{ pageSize: 50, showSizeChanger: true, pageSizeOptions: ['20', '50', '100'], showTotal: t => `共 ${t} 笔资金流水` }"
        >
          <span slot="bizSlot" slot-scope="t, r">
            <a-tag :color="r.direction === 'IN' ? 'green' : 'volcano'">{{ t }}</a-tag>
          </span>
          <span slot="amtSlot" slot-scope="t">
            <span :style="{ fontWeight: 700, color: Number(t || 0) >= 0 ? '#16a34a' : '#ef4444' }">
              {{ Number(t || 0) >= 0 ? '+' : '-' }}¥{{ fmt(Math.abs(Number(t || 0))) }}
            </span>
          </span>
        </a-table>
      </div>
    </a-card>

    <!-- 账户新增/编辑弹窗 -->
    <account-modal ref="modalForm" @ok="loadAll"></account-modal>

    <!-- 账户内部转账弹窗 -->
    <a-modal
      title="账户内部转账"
      :width="480"
      :visible="transferVisible"
      :confirmLoading="transferSaving"
      @ok="submitTransfer"
      @cancel="transferVisible = false"
      okText="确认转账"
      cancelText="取消"
    >
      <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 17 }">
        <a-form-item label="转出账户" :required="true">
          <a-select v-model="transferForm.from_account_id" placeholder="选择转出账户">
            <a-select-option v-for="a in enabledAccounts" :key="a.id" :value="a.id">
              {{ a.name }}（当前余额 ¥{{ fmt(a.current_balance) }}）
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="转入账户" :required="true">
          <a-select v-model="transferForm.to_account_id" placeholder="选择转入账户">
            <a-select-option v-for="a in enabledAccounts" :key="a.id" :value="a.id">
              {{ a.name }}（当前余额 ¥{{ fmt(a.current_balance) }}）
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="转账金额(¥)" :required="true">
          <a-input-number v-model="transferForm.amount" :min="0.01" :precision="2" style="width: 100%;" placeholder="请输入转账金额" />
        </a-form-item>
        <a-form-item label="备注">
          <a-input v-model="transferForm.remark" placeholder="选填，如：备用金划拨、公户转私户等" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<script>
  import AccountModal from './modules/AccountModal'
  import { postAction, deleteAction } from '@/api/manage'
  import { bomHttp, bomErrMsg } from '@/utils/bomHttp'

  export default {
    name: 'AccountList',
    components: { AccountModal },
    data () {
      return {
        loading: false,
        ledgerLoading: false,
        kpis: {},
        accounts: [],
        ledgerItems: [],
        ledgerSummary: {},
        ledgerQuery: {
          account_id: '',
          direction: 'ALL',
          q: ''
        },
        transferVisible: false,
        transferSaving: false,
        transferForm: {
          from_account_id: undefined,
          to_account_id: undefined,
          amount: undefined,
          remark: ''
        },
        ledgerScrollY: 300,
        accColumns: [
          { title: '账户名称', dataIndex: 'name', width: 200, scopedSlots: { customRender: 'nameSlot' } },
          { title: '账号/编号', dataIndex: 'serial_no', width: 150, ellipsis: true },
          { title: '期初余额', dataIndex: 'initial_amount', width: 115, align: 'right', customRender: t => '¥' + Number(t || 0).toFixed(2) },
          { title: '当前实时余额', dataIndex: 'current_balance', width: 135, align: 'right', scopedSlots: { customRender: 'balSlot' } },
          { title: '本月流入 / 流出', key: 'inout', width: 185, align: 'right', scopedSlots: { customRender: 'inOutSlot' } },
          { title: '备注', dataIndex: 'remark', ellipsis: true },
          { title: '操作', key: 'act', width: 210, align: 'center', fixed: 'right', scopedSlots: { customRender: 'actSlot' } }
        ],
        ledgerColumns: [
          { title: '发生时间', dataIndex: 'biz_time', width: 155 },
          { title: '资金账户', dataIndex: 'account_name', width: 120, ellipsis: true },
          { title: '业务类型', dataIndex: 'biz_type', width: 145, scopedSlots: { customRender: 'bizSlot' } },
          { title: '关联单号', dataIndex: 'bill_no', width: 165 },
          { title: '往来单位', dataIndex: 'partner_name', width: 130, ellipsis: true, customRender: t => t || '-' },
          { title: '金额变动', dataIndex: 'amount', width: 125, align: 'right', scopedSlots: { customRender: 'amtSlot' } },
          { title: '备注', dataIndex: 'remark', ellipsis: true }
        ]
      }
    },
    computed: {
      enabledAccounts () {
        return (this.accounts || []).filter(a => a.enabled)
      },
      enabledAccountCount () {
        return this.enabledAccounts.length
      }
    },
    mounted () {
      this.calcScrollY()
      window.addEventListener('resize', this.calcScrollY)
      this.loadAll()
    },
    beforeDestroy () {
      window.removeEventListener('resize', this.calcScrollY)
    },
    methods: {
      fmt (v) {
        return Number(v || 0).toFixed(2)
      },
      calcScrollY () {
        this.ledgerScrollY = Math.max(220, document.documentElement.clientHeight - 485)
      },
      async loadAll () {
        await Promise.all([this.loadOverview(), this.loadLedger()])
      },
      async loadOverview () {
        this.loading = true
        try {
          const r = await bomHttp.get('/api/erp-v2/finance/overview')
          const d = (r && r.data) || {}
          this.kpis = d.kpis || {}
          this.accounts = d.accounts || []
        } catch (e) {
          this.$message.error(bomErrMsg(e, '加载资金账户失败'))
        } finally {
          this.loading = false
        }
      },
      async loadLedger () {
        this.ledgerLoading = true
        try {
          const params = {
            direction: this.ledgerQuery.direction || 'ALL',
            q: (this.ledgerQuery.q || '').trim()
          }
          if (this.ledgerQuery.account_id) params.account_id = this.ledgerQuery.account_id
          const r = await bomHttp.get('/api/erp-v2/finance/ledger', { params })
          const d = (r && r.data) || {}
          this.ledgerItems = d.items || []
          this.ledgerSummary = d.summary || {}
        } catch (e) {
          this.$message.error(bomErrMsg(e, '加载资金流水失败'))
        } finally {
          this.ledgerLoading = false
        }
      },
      filterByAccount (id) {
        this.ledgerQuery.account_id = id
        this.loadLedger()
      },
      resetLedgerFilter () {
        this.ledgerQuery = { account_id: '', direction: 'ALL', q: '' }
        this.loadLedger()
      },
      handleAdd () {
        this.$refs.modalForm.add()
        this.$refs.modalForm.title = '新增资金账户'
      },
      handleEdit (row) {
        this.$refs.modalForm.edit({
          id: row.id,
          name: row.name,
          serialNo: row.serial_no,
          initialAmount: row.initial_amount,
          remark: row.remark,
          sort: row.sort
        })
        this.$refs.modalForm.title = '编辑资金账户'
      },
      handleSetDefault (id) {
        postAction('/account/updateIsDefault', { id }).then(res => {
          if (res && res.code === 200) {
            this.$message.success('已设为默认账户')
            this.loadAll()
          } else {
            this.$message.warning((res && res.data && res.data.message) || '设置失败')
          }
        })
      },
      handleDelete (id) {
        deleteAction('/account/delete', { id }).then(res => {
          if (res && res.code === 200) {
            this.$message.success('删除成功')
            this.loadAll()
          } else {
            this.$message.warning((res && res.data && res.data.message) || '删除失败')
          }
        })
      },
      openTransferModal () {
        const list = this.enabledAccounts
        this.transferForm = {
          from_account_id: list[0] ? list[0].id : undefined,
          to_account_id: list[1] ? list[1].id : undefined,
          amount: undefined,
          remark: ''
        }
        this.transferVisible = true
      },
      async submitTransfer () {
        if (!this.transferForm.from_account_id || !this.transferForm.to_account_id) {
          this.$message.warning('请选择转出与转入账户')
          return
        }
        if (this.transferForm.from_account_id === this.transferForm.to_account_id) {
          this.$message.warning('转出与转入账户不能相同')
          return
        }
        if (!this.transferForm.amount || Number(this.transferForm.amount) <= 0) {
          this.$message.warning('请输入大于 0 的转账金额')
          return
        }
        this.transferSaving = true
        try {
          await bomHttp.post('/api/erp-v2/finance/transfer', this.transferForm)
          this.$message.success('账户转账成功，余额与流水已实时更新')
          this.transferVisible = false
          this.loadAll()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '转账失败'))
        } finally {
          this.transferSaving = false
        }
      }
    }
  }
</script>

<style scoped>
  .fin-page {
    height: calc(100vh - 96px);
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .kpi-card {
    background: #fff;
    border-radius: 4px;
    padding: 12px 16px;
    border: 1px solid #e2e8f0;
  }
  .kpi-card.clickable {
    cursor: pointer;
    transition: border-color 0.2s;
  }
  .kpi-card.clickable:hover {
    border-color: #1890ff;
  }
  .kpi-label {
    font-size: 12px;
    color: #64748b;
    margin-bottom: 4px;
  }
  .kpi-val {
    font-size: 22px;
    font-weight: 700;
    line-height: 1.3;
  }
  .kpi-sub {
    font-size: 12px;
    color: #94a3b8;
    margin-top: 4px;
  }
  .ledger-card {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 10px;
  }
</style>
