<template>
  <a-card :bordered="false" class="fin-card" :bodyStyle="{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, padding: '12px 16px' }">
    <!-- 顶部操作栏与汇总 -->
    <div class="top-bar">
      <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
        <a-select v-model="bizType" style="width: 130px;" @change="loadData">
          <a-select-option value="">全部类型</a-select-option>
          <a-select-option value="支出">费用支出</a-select-option>
          <a-select-option value="收入">其它收入</a-select-option>
        </a-select>
        <a-input-search v-model="keyword" placeholder="搜单号 / 账户 / 备注" style="width: 220px;" allowClear @search="loadData" />
        <a-button icon="reload" @click="loadData">刷新</a-button>
      </div>
      <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
        <span style="font-size:13px;">
          已审支出 <b style="color:#ef4444;">-¥{{ fmt(summary.total_expense) }}</b> ｜
          已审收入 <b style="color:#16a34a;">+¥{{ fmt(summary.total_income) }}</b>
        </span>
        <a-button icon="tags" @click="openCatModal">科目维护</a-button>
        <a-button type="primary" icon="plus" @click="openCreateModal">记一笔费用 / 收入</a-button>
      </div>
    </div>

    <div style="flex: 1; min-height: 0;">
      <a-table
        size="small"
        bordered
        rowKey="id"
        :columns="columns"
        :dataSource="items"
        :loading="loading"
        :scroll="{ y: tableScrollY, x: 960 }"
        :pagination="{ pageSize: 20, showTotal: t => `共 ${t} 条费用与收支记录` }"
      >
        <span slot="typeSlot" slot-scope="t">
          <a-tag :color="t === '支出' ? 'volcano' : 'green'">{{ t === '支出' ? '费用支出' : '其它收入' }}</a-tag>
        </span>
        <span slot="statusSlot" slot-scope="s, r">
          <a-tag v-if="s === '1'" color="green">已审核</a-tag>
          <a-tag v-else-if="s === '0'" color="red">未审核</a-tag>
          <a-tooltip v-else-if="s === '4'" :title="r.audit_remark || '审核不通过'">
            <a-tag color="volcano">审核不通过</a-tag>
          </a-tooltip>
        </span>
        <span slot="amtSlot" slot-scope="t, r">
          <b :style="{ color: r.type === '支出' ? '#ef4444' : '#16a34a' }">
            {{ r.type === '支出' ? '-' : '+' }}¥{{ fmt(t) }}
          </b>
        </span>
        <span slot="actSlot" slot-scope="t, r" style="white-space: nowrap;">
          <template v-if="r.status === '0' || r.status === '4'">
            <a @click="handleAudit(r)">审核</a>
            <template v-if="r.status === '0'">
              <a-divider type="vertical" />
              <a-popconfirm title="确定失效该记录吗？" @confirm="() => handleInvalidate(r)">
                <a style="color:#ff4d4f;">失效</a>
              </a-popconfirm>
            </template>
          </template>
          <span v-else style="color:#94a3b8;">-</span>
        </span>
      </a-table>
    </div>

    <!-- 新增费用/其它收入弹窗 -->
    <a-modal
      title="记一笔费用支出 / 其它收入"
      :width="520"
      :visible="createVisible"
      :confirmLoading="createSaving"
      @cancel="createVisible = false"
    >
      <template slot="footer">
        <a-button @click="createVisible = false">取消</a-button>
        <a-button :loading="createSaving" @click="submitCreate('0')">保存（待审核）</a-button>
        <a-button type="primary" icon="check" :loading="createSaving" @click="submitCreate('1')">保存并审核入账</a-button>
      </template>

      <a-form :label-col="{ span: 5 }" :wrapper-col="{ span: 18 }">
        <a-form-item label="收支类型" :required="true">
          <a-radio-group v-model="form.type" buttonStyle="solid" @change="onFormTypeChange">
            <a-radio-button value="支出">费用支出 (-)</a-radio-button>
            <a-radio-button value="收入">其它收入 (+)</a-radio-button>
          </a-radio-group>
        </a-form-item>
        <a-form-item label="收支科目" :required="true">
          <a-select v-model="form.in_out_item_id" placeholder="请选择收支科目" showSearch optionFilterProp="children">
            <a-select-option v-for="c in filteredCategories" :key="c.id" :value="c.id">{{ c.name }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="资金账户" :required="true">
          <a-select v-model="form.account_id" placeholder="请选择资金账户">
            <a-select-option v-for="a in accounts" :key="a.id" :value="a.id">
              {{ a.name }}（余额 ¥{{ fmt(a.current_balance) }}）
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="金额(¥)" :required="true">
          <a-input-number v-model="form.amount" :min="0.01" :precision="2" style="width: 100%;" placeholder="请输入金额" />
        </a-form-item>
        <a-form-item label="备注说明">
          <a-textarea v-model="form.remark" :rows="2" :maxLength="300" placeholder="如：顺丰月结运费、PCB打样费、12月房租等" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 收支科目维护弹窗 -->
    <a-modal
      title="收支科目维护"
      :width="560"
      :visible="catVisible"
      :footer="null"
      @cancel="catVisible = false"
    >
      <div style="display:flex; gap:8px; margin-bottom:12px;">
        <a-select v-model="newCat.type" style="width: 110px;">
          <a-select-option value="支出">支出科目</a-select-option>
          <a-select-option value="收入">收入科目</a-select-option>
        </a-select>
        <a-input v-model="newCat.name" placeholder="输入新科目名称，如：测试治具费" style="flex:1;" @pressEnter="addCategory" />
        <a-button type="primary" :loading="catSaving" @click="addCategory">添加</a-button>
      </div>
      <a-table
        size="small"
        bordered
        rowKey="id"
        :dataSource="categories"
        :pagination="false"
        :scroll="{ y: 300 }"
        :columns="catCols"
      >
        <span slot="catTypeSlot" slot-scope="t">
          <a-tag :color="t === '支出' ? 'volcano' : 'green'">{{ t }}</a-tag>
        </span>
        <span slot="catActSlot" slot-scope="t, r">
          <a-popconfirm title="确定删除该科目吗？" @confirm="() => removeCategory(r.id)">
            <a style="color:#ff4d4f;">删除</a>
          </a-popconfirm>
        </span>
      </a-table>
    </a-modal>
  </a-card>
</template>

<script>
  import { bomHttp, bomErrMsg } from '@/utils/bomHttp'

  export default {
    name: 'ItemOutList',
    data () {
      return {
        loading: false,
        bizType: '',
        keyword: '',
        items: [],
        summary: {},
        accounts: [],
        categories: [],
        createVisible: false,
        createSaving: false,
        form: {
          type: '支出',
          in_out_item_id: undefined,
          account_id: undefined,
          amount: undefined,
          remark: ''
        },
        catVisible: false,
        catSaving: false,
        newCat: { type: '支出', name: '' },
        tableScrollY: 420,
        columns: [
          { title: '单号', dataIndex: 'bill_no', width: 165 },
          { title: '类型', dataIndex: 'type', width: 100, align: 'center', scopedSlots: { customRender: 'typeSlot' } },
          { title: '收支科目', dataIndex: 'category_name', width: 140, ellipsis: true },
          { title: '状态', dataIndex: 'status', width: 88, align: 'center', scopedSlots: { customRender: 'statusSlot' } },
          { title: '资金账户', dataIndex: 'account_name', width: 120, ellipsis: true },
          { title: '金额', dataIndex: 'amount', width: 120, align: 'right', scopedSlots: { customRender: 'amtSlot' } },
          { title: '时间', dataIndex: 'bill_time', width: 155 },
          { title: '备注说明', dataIndex: 'remark', ellipsis: true },
          { title: '操作', key: 'act', width: 115, align: 'center', fixed: 'right', scopedSlots: { customRender: 'actSlot' } }
        ],
        catCols: [
          { title: '类型', dataIndex: 'type', width: 85, align: 'center', scopedSlots: { customRender: 'catTypeSlot' } },
          { title: '科目名称', dataIndex: 'name' },
          { title: '操作', key: 'act', width: 70, align: 'center', scopedSlots: { customRender: 'catActSlot' } }
        ]
      }
    },
    computed: {
      filteredCategories () {
        return (this.categories || []).filter(c => c.type === this.form.type)
      }
    },
    mounted () {
      this.calcScrollY()
      window.addEventListener('resize', this.calcScrollY)
      this.loadBase()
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
        this.tableScrollY = Math.max(300, document.documentElement.clientHeight - 245)
      },
      async loadBase () {
        try {
          const [rAcc, rCat] = await Promise.all([
            bomHttp.get('/api/erp-v2/finance/overview'),
            bomHttp.get('/api/erp-v2/finance/in-out-items')
          ])
          this.accounts = ((rAcc && rAcc.data && rAcc.data.accounts) || []).filter(a => a.enabled)
          this.categories = (rCat && rCat.data && rCat.data.items) || []
        } catch (e) {}
      },
      async loadData () {
        this.loading = true
        try {
          const r = await bomHttp.get('/api/erp-v2/finance/expenses', {
            params: { biz_type: this.bizType, q: (this.keyword || '').trim() }
          })
          const d = (r && r.data) || {}
          this.items = d.items || []
          this.summary = d.summary || {}
        } catch (e) {
          this.$message.error(bomErrMsg(e, '加载费用与收支失败'))
        } finally {
          this.loading = false
        }
      },
      openCreateModal () {
        const defAcc = this.accounts.find(a => a.is_default) || this.accounts[0]
        const firstExp = (this.categories || []).find(c => c.type === '支出')
        this.form = {
          type: '支出',
          in_out_item_id: firstExp ? firstExp.id : undefined,
          account_id: defAcc ? defAcc.id : undefined,
          amount: undefined,
          remark: ''
        }
        this.createVisible = true
      },
      onFormTypeChange () {
        const first = this.filteredCategories[0]
        this.form.in_out_item_id = first ? first.id : undefined
      },
      async submitCreate (status) {
        if (!this.form.in_out_item_id) {
          this.$message.warning('请选择收支科目')
          return
        }
        if (!this.form.account_id) {
          this.$message.warning('请选择资金账户')
          return
        }
        if (!this.form.amount || Number(this.form.amount) <= 0) {
          this.$message.warning('请输入大于 0 的金额')
          return
        }
        this.createSaving = true
        try {
          await bomHttp.post('/api/erp-v2/finance/expenses', { ...this.form, status })
          this.$message.success(status === '1' ? '已审核并同步账户资金流水' : '已保存（待审核）')
          this.createVisible = false
          this.loadData()
          this.loadBase()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '记账失败'))
        } finally {
          this.createSaving = false
        }
      },
      handleAudit (row) {
        this.$auditDecision({
          title: `${row.type === '支出' ? '费用支出' : '其它收入'}审核 — ${row.bill_no}`,
          passHint: '审核通过后立即同步更新对应资金账户余额与流水。',
          onConfirm: ({ status, auditRemark }) => bomHttp.post(`/api/erp-v2/finance/vouchers/${row.id}/audit`, { status, auditRemark }),
          onSuccess: ({ status }) => {
            this.$message.success(status === '4' ? '已标记为审核不通过' : '审核通过，已入账')
            this.loadData()
            this.loadBase()
          }
        })
      },
      async handleInvalidate (row) {
        try {
          await bomHttp.delete(`/api/erp-v2/finance/vouchers/${row.id}`)
          this.$message.success('记录已失效')
          this.loadData()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '失效失败'))
        }
      },
      openCatModal () {
        this.newCat = { type: '支出', name: '' }
        this.catVisible = true
      },
      async addCategory () {
        const name = (this.newCat.name || '').trim()
        if (!name) {
          this.$message.warning('请输入科目名称')
          return
        }
        this.catSaving = true
        try {
          await bomHttp.post('/api/erp-v2/finance/in-out-items', this.newCat)
          this.$message.success('科目已添加')
          this.newCat.name = ''
          await this.loadBase()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '添加科目失败'))
        } finally {
          this.catSaving = false
        }
      },
      async removeCategory (id) {
        try {
          await bomHttp.delete(`/api/erp-v2/finance/in-out-items/${id}`)
          this.$message.success('科目已删除')
          await this.loadBase()
        } catch (e) {
          this.$message.error(bomErrMsg(e, '删除失败'))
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
    margin-bottom: 12px;
  }
</style>
