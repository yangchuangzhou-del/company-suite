<template>
  <a-row :gutter="16">
    <a-col :md="24">
      <a-card :bordered="false">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 14px;">
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
            <a-input-search
              v-model="filters.q"
              placeholder="搜委外单号 / BOM名称 / 成品 / 加工厂"
              style="width: 280px;"
              allowClear
              @search="loadList"
            />
            <a-select v-model="filters.status" style="width: 130px;" @change="loadList">
              <a-select-option value="">全部状态</a-select-option>
              <a-select-option value="DRAFT">待发料</a-select-option>
              <a-select-option value="ISSUED">加工中</a-select-option>
              <a-select-option value="PARTIAL_DONE">部分完工</a-select-option>
              <a-select-option value="COMPLETED">已完工</a-select-option>
            </a-select>
            <a-button icon="reload" @click="loadList">刷新</a-button>
          </div>
          <div>
            <a-button type="primary" icon="plus" @click="openCreateModal">新增委外加工单</a-button>
          </div>
        </div>

        <a-table
          :columns="columns"
          :dataSource="orderList"
          :loading="loading"
          rowKey="id"
          size="middle"
          bordered
          :scroll="{ x: 1180 }"
          :pagination="{ pageSize: 20, showTotal: t => `共 ${t} 条委外加工单` }"
        >
          <span slot="qtySlot" slot-scope="t, r">
            <b>{{ r.completed_qty || 0 }}</b> / {{ r.plan_qty || 0 }} 套
          </span>
          <div slot="costSlot" slot-scope="t, r">
            <div>单套料费 ¥{{ fmt(r.bom_unit_cost, 4) }}</div>
            <div v-if="Number(r.total_process_fee || 0) > 0" style="font-size: 12px; color: #15803d;">批次加工费 ¥{{ fmt(r.total_process_fee, 2) }}</div>
            <div v-else style="font-size: 12px; color: #94a3b8;">加工费待完工结算</div>
          </div>
          <span slot="statusSlot" slot-scope="t">
            <a-tag v-if="t === 'DRAFT'" color="orange">待发料</a-tag>
            <a-tag v-else-if="t === 'ISSUED'" color="blue">加工中</a-tag>
            <a-tag v-else-if="t === 'PARTIAL_DONE'" color="geekblue">部分完工</a-tag>
            <a-tag v-else-if="t === 'COMPLETED'" color="green">已完工</a-tag>
            <a-tag v-else>{{ t }}</a-tag>
          </span>
          <span slot="opSlot" slot-scope="t, r">
            <a @click="openDetail(r.id)">详情 / 作业</a>
            <template v-if="r.status === 'DRAFT'">
              <a-divider type="vertical" />
              <a-popconfirm title="确定将该委外加工单置为失效吗？" @confirm="invalidateOrder(r.id)">
                <a style="color: #ff4d4f;">失效</a>
              </a-popconfirm>
            </template>
          </span>
        </a-table>
      </a-card>
    </a-col>

    <!-- 新增委外加工单弹窗 -->
    <a-modal
      title="新增委外加工单（SMT / 代工）"
      :visible="createVisible"
      :confirmLoading="createSaving"
      @ok="submitCreate"
      @cancel="createVisible = false"
      okText="创建加工单"
      cancelText="取消"
      :width="600"
    >
      <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 16 }">
        <a-form-item label="建单来源" :required="true">
          <a-radio-group v-model="createForm.source_mode" buttonStyle="solid" @change="onSourceModeChange">
            <a-radio-button value="PLAN">按生产计划（推荐）</a-radio-button>
            <a-radio-button value="BOM">直接按 BOM 建单</a-radio-button>
          </a-radio-group>
        </a-form-item>

        <template v-if="createForm.source_mode === 'PLAN'">
          <a-form-item label="选择生产计划" :required="true">
            <a-select
              v-model="createForm.plan_id"
              showSearch
              allowClear
              optionFilterProp="children"
              placeholder="请选择待生产的生产计划"
              @change="onSelectPlan"
            >
              <a-select-option v-for="p in planList" :key="p.id" :value="Number(p.id)">
                {{ p.plan_no }} — {{ p.plan_name }} ({{ p.plan_qty }}套)
              </a-select-option>
            </a-select>
          </a-form-item>
          <a-form-item v-if="selectedPlanObj" label="计划关联信息">
            <div style="padding: 6px 10px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 4px; font-size: 12px; line-height: 1.6; color: #334155;">
              <div>关联 BOM：<b>{{ selectedPlanObj.bom_name }}</b></div>
              <div>计划生产套数：<b>{{ selectedPlanObj.plan_qty }} 套</b>（可在下方按需调整本批委外套数）</div>
            </div>
          </a-form-item>
        </template>

        <template v-else>
          <a-form-item label="选择 BOM 清单" :required="true">
            <a-select
              v-model="createForm.bom_id"
              showSearch
              optionFilterProp="children"
              placeholder="请选择关联 BOM 清单"
            >
              <a-select-option v-for="b in bomList" :key="b.id" :value="Number(b.id)">
                {{ b.bom_name }}{{ b.material_bar_code ? ' [' + b.material_bar_code + ']' : '' }}
              </a-select-option>
            </a-select>
          </a-form-item>
        </template>

        <a-form-item label="委外加工厂" :required="true">
          <a-select v-model="createForm.vendor_id" showSearch optionFilterProp="children" placeholder="请选择委外加工厂/贴片厂">
            <a-select-option v-for="s in supplierList" :key="s.id" :value="s.id">{{ s.supplier }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="本批加工套数" :required="true">
          <a-input-number v-model="createForm.plan_qty" :min="1" :precision="0" style="width: 100%;" />
        </a-form-item>
        <a-form-item label="备注">
          <a-input v-model="createForm.remark" placeholder="选填：如贴片工艺要求、交期说明" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 委外加工单详情与发料/完工/退料抽屉 -->
    <a-drawer
      :title="detailOrder ? ('委外加工单 — ' + detailOrder.wo_no) : '委外加工单详情'"
      :visible="detailVisible"
      :width="1060"
      @close="detailVisible = false"
    >
      <a-spin :spinning="detailLoading">
        <div v-if="detailOrder">
          <a-descriptions bordered size="small" :column="3" style="margin-bottom: 14px;">
            <a-descriptions-item label="加工单号">{{ detailOrder.wo_no }}</a-descriptions-item>
            <a-descriptions-item label="关联生产计划">{{ detailOrder.plan_no || '-' }}</a-descriptions-item>
            <a-descriptions-item label="委外加工厂">{{ detailOrder.vendor_name || '-' }}</a-descriptions-item>
            <a-descriptions-item label="当前状态">
              <a-tag v-if="detailOrder.status === 'DRAFT'" color="orange">待发料</a-tag>
              <a-tag v-else-if="detailOrder.status === 'ISSUED'" color="blue">加工中</a-tag>
              <a-tag v-else-if="detailOrder.status === 'PARTIAL_DONE'" color="geekblue">部分完工</a-tag>
              <a-tag v-else-if="detailOrder.status === 'COMPLETED'" color="green">已完工</a-tag>
            </a-descriptions-item>
            <a-descriptions-item label="关联 BOM">{{ detailOrder.bom_name }}</a-descriptions-item>
            <a-descriptions-item label="关联产品">{{ detailOrder.product_name || '-' }}</a-descriptions-item>
            <a-descriptions-item label="完工进度">
              <b>{{ detailOrder.completed_qty || 0 }}</b> / {{ detailOrder.plan_qty || 0 }} 套
            </a-descriptions-item>
            <a-descriptions-item label="料费 / 加工费">
              单套料费 ¥{{ fmt(detailOrder.bom_unit_cost, 4) }}
              <span v-if="Number(detailOrder.total_process_fee || 0) > 0" style="color:#15803d;font-size:12px;"> · 累计加工费 ¥{{ fmt(detailOrder.total_process_fee, 2) }}</span>
            </a-descriptions-item>
            <a-descriptions-item label="发料出库单">{{ detailOrder.issue_bill_no || '-' }}</a-descriptions-item>
            <a-descriptions-item label="完工/送检单">{{ detailOrder.complete_bill_nos || '-' }}</a-descriptions-item>
          </a-descriptions>

          <div style="display: flex; gap: 10px; margin-bottom: 14px; flex-wrap: wrap; align-items: center;">
            <a-button icon="printer" @click="printIssueList">打印发料 / 备料清单</a-button>
            <template v-if="detailOrder.status === 'DRAFT'">
              <a-radio-group v-model="issueMode" size="small" buttonStyle="solid" @change="applyIssueModeToRows">
                <a-radio-button value="PACK">按最小包装整包发料</a-radio-button>
                <a-radio-button value="EXACT">按BOM理论数量发料</a-radio-button>
              </a-radio-group>
              <a-popconfirm
                title="将按下方「本次实发」数量生成待审核发料单（QTCK草稿），交由仓库管理员在「仓库管理 → 其它出库」拣货审核并扣减库存，确认发起吗？"
                @confirm="doIssueMaterials(false)"
              >
                <a-button type="primary" icon="export" :loading="actionLoading">通知仓库备料发料 (QTCK草稿)</a-button>
              </a-popconfirm>
            </template>
            <a-button
              v-if="detailOrder.status === 'ISSUED' || detailOrder.status === 'PARTIAL_DONE'"
              type="primary"
              icon="check-circle"
              @click="openCompleteModal"
            >分批完工入库</a-button>
            <a-button
              v-if="detailOrder.status === 'ISSUED' || detailOrder.status === 'PARTIAL_DONE' || detailOrder.status === 'COMPLETED'"
              icon="rollback"
              @click="openReturnModal"
            >多余原料退库 (QTRK)</a-button>
          </div>

          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
            <span style="font-weight: 600;">BOM 展开原料发料清单</span>
            <span v-if="detailOrder.status === 'DRAFT'" style="font-size: 12px; color: #64748b;">
              默认按物料最小包装（MPQ）整盘/整包发料，也可在「本次实发」列逐行微调；完工后多余整盘/余料可走「多余原料退库」。
            </span>
          </div>
          <a-table
            :columns="matCols"
            :dataSource="detailOrder.materials || []"
            rowKey="id"
            size="small"
            bordered
            :pagination="false"
            :scroll="{ x: 980, y: 380 }"
          >
            <span slot="mpqSlot" slot-scope="t, r">
              <a-tag v-if="Number(r.pack_qty || 1) > 1" color="purple" style="margin: 0; font-size: 11px;">
                {{ Number(r.pack_qty) }}/{{ r.pack_unit || '盘' }}
              </a-tag>
              <span v-else style="color: #94a3b8;">1/{{ r.unit || 'PCS' }}</span>
            </span>
            <span slot="actualIssueSlot" slot-scope="t, r">
              <template v-if="detailOrder.status === 'DRAFT'">
                <div style="display: flex; align-items: center; justify-content: flex-end; gap: 4px;">
                  <a-input-number
                    v-model="r._issue_qty"
                    :min="1"
                    :step="Number(r.pack_qty || 1) > 1 ? Number(r.pack_qty) : 1"
                    :precision="0"
                    size="small"
                    style="width: 82px;"
                  />
                  <span v-if="Number(r.pack_qty || 1) > 1" style="font-size: 11px; color: #7c3aed; white-space: nowrap;">
                    ({{ fmtPacks(r._issue_qty, r.pack_qty) }}{{ r.pack_unit || '盘' }})
                  </span>
                </div>
              </template>
              <template v-else>
                <b>{{ Number(r.issued_qty || 0) }}</b>
                <span v-if="Number(r.pack_qty || 1) > 1 && Number(r.issued_qty || 0) > 0" style="font-size: 11px; color: #7c3aed; margin-left: 3px;">
                  ({{ fmtPacks(r.issued_qty, r.pack_qty) }}{{ r.pack_unit || '盘' }})
                </span>
              </template>
            </span>
            <span slot="stockSlot" slot-scope="t, r">
              <span :style="{ color: Number(t || 0) < Number(detailOrder.status === 'DRAFT' ? (r._issue_qty || r.required_qty || 0) : (r.required_qty || 0)) && detailOrder.status === 'DRAFT' ? '#dc2626' : '#15803d', fontWeight: 600 }">
                {{ t }}
              </span>
            </span>
          </a-table>
        </div>
      </a-spin>
    </a-drawer>

    <!-- 完工入库弹窗 -->
    <a-modal
      title="委外分批完工入库"
      :visible="completeVisible"
      :confirmLoading="actionLoading"
      @ok="submitComplete"
      @cancel="completeVisible = false"
      okText="确认完工"
      cancelText="取消"
      :width="460"
    >
      <a-form :label-col="{ span: 7 }" :wrapper-col="{ span: 15 }">
        <a-form-item label="剩余待完工">
          <b>{{ remainCompleteQty }} 套</b>
        </a-form-item>
        <a-form-item label="本次完工套数" :required="true">
          <a-input-number v-model="completeForm.complete_qty" :min="1" :max="remainCompleteQty" :precision="0" style="width: 100%;" />
        </a-form-item>
        <a-form-item label="本批加工费(¥)">
          <a-input-number v-model="completeForm.batch_process_fee" :min="0" :precision="2" placeholder="选填：贴片厂按批次报价总金额" style="width: 100%;" />
        </a-form-item>
        <a-form-item label="质检流程">
          <a-checkbox v-model="completeForm.need_fqc">先送 FQC 成品检验（检验合格后自动入成品仓）</a-checkbox>
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 多余料退库弹窗 -->
    <a-modal
      title="委外多余原料退回原材料仓"
      :visible="returnVisible"
      :confirmLoading="actionLoading"
      @ok="submitReturn"
      @cancel="returnVisible = false"
      okText="确认退库"
      cancelText="取消"
      :width="680"
    >
      <a-table
        :columns="returnCols"
        :dataSource="returnRows"
        rowKey="id"
        size="small"
        bordered
        :pagination="false"
        :scroll="{ y: 300 }"
      >
        <span slot="retQtySlot" slot-scope="t, r">
          <a-input-number v-model="r.return_qty" :min="0" :max="r.max_return" :precision="0" size="small" style="width: 90px;" />
        </span>
      </a-table>
    </a-modal>
  </a-row>
</template>

<script>
import Vue from 'vue'
import { bomErrMsg, bomHttp, fmtBomNum } from '@/utils/bomHttp'

export default {
  name: 'OutsourceOrderList',
  data () {
    return {
      loading: false,
      orderList: [],
      filters: { q: '', status: '' },
      planList: [],
      bomList: [],
      supplierList: [],

      createVisible: false,
      createSaving: false,
      createForm: {
        source_mode: 'PLAN',
        plan_id: undefined,
        plan_no: '',
        bom_id: undefined,
        vendor_id: undefined,
        plan_qty: 100,
        remark: ''
      },

      detailVisible: false,
      detailLoading: false,
      actionLoading: false,
      detailOrder: null,
      issueMode: 'PACK',

      completeVisible: false,
      completeForm: { complete_qty: 1, batch_process_fee: 0, need_fqc: false },

      returnVisible: false,
      returnRows: [],

      columns: [
        { title: '委外单号', dataIndex: 'wo_no', width: 165 },
        { title: '关联生产计划', dataIndex: 'plan_no', width: 150, ellipsis: true },
        { title: '委外加工厂', dataIndex: 'vendor_name', width: 140, ellipsis: true },
        { title: '关联 BOM', dataIndex: 'bom_name', width: 170, ellipsis: true },
        { title: '关联产品', dataIndex: 'product_name', width: 155, ellipsis: true },
        { title: '完工 / 计划', key: 'qty', width: 120, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
        { title: '成本 / 加工费', key: 'cost', width: 185, align: 'right', scopedSlots: { customRender: 'costSlot' } },
        { title: '状态', dataIndex: 'status', width: 95, align: 'center', scopedSlots: { customRender: 'statusSlot' } },
        { title: '创建时间', dataIndex: 'create_time', width: 155 },
        { title: '操作', key: 'op', width: 150, align: 'center', fixed: 'right', scopedSlots: { customRender: 'opSlot' } }
      ],
      matCols: [
        { title: '原料名称', dataIndex: 'material_name', width: 135, ellipsis: true },
        { title: '规格', dataIndex: 'material_spec', width: 125, ellipsis: true },
        { title: '仓位货架', dataIndex: 'shelf_position', width: 90, ellipsis: true },
        { title: '单位', dataIndex: 'unit', width: 50, align: 'center' },
        { title: '最小包装', key: 'mpq', width: 92, align: 'center', scopedSlots: { customRender: 'mpqSlot' } },
        { title: '单套', dataIndex: 'unit_qty', width: 55, align: 'right' },
        { title: '理论应发', dataIndex: 'required_qty', width: 78, align: 'right' },
        { title: '本次实发(整包)', key: 'actual_issue', width: 145, align: 'right', scopedSlots: { customRender: 'actualIssueSlot' } },
        { title: '原料仓实时库存', dataIndex: 'live_stock', width: 105, align: 'right', scopedSlots: { customRender: 'stockSlot' } },
        { title: '已退料', dataIndex: 'returned_qty', width: 70, align: 'right' }
      ],
      returnCols: [
        { title: '原料名称', dataIndex: 'material_name', width: 160, ellipsis: true },
        { title: '规格', dataIndex: 'material_spec', width: 150, ellipsis: true },
        { title: '已发料', dataIndex: 'issued_qty', width: 80, align: 'right' },
        { title: '已退料', dataIndex: 'returned_qty', width: 80, align: 'right' },
        { title: '本次退料', key: 'ret', width: 110, align: 'center', scopedSlots: { customRender: 'retQtySlot' } }
      ]
    }
  },
  computed: {
    selectedPlanObj () {
      if (!this.createForm.plan_id) return null
      return this.planList.find(p => Number(p.id) === Number(this.createForm.plan_id)) || null
    },
    remainCompleteQty () {
      if (!this.detailOrder) return 0
      return Math.max(0, Math.round(Number(this.detailOrder.plan_qty || 0) - Number(this.detailOrder.completed_qty || 0)))
    }
  },
  created () {
    this.loadList()
    this.loadRefs().then(() => {
      this.checkRoutePlanId()
    })
  },
  activated () {
    this.checkRoutePlanId()
  },
  watch: {
    '$route.query.planId' () {
      this.checkRoutePlanId()
    }
  },
  methods: {
    fmt (v, d) { return fmtBomNum(v, d) },
    loadList () {
      this.loading = true
      bomHttp.get('/api/erp-v2/outsource-orders', {
        params: { q: this.filters.q || '', status: this.filters.status || '' }
      }).then(r => {
        this.orderList = (r.data && r.data.items) || []
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '加载委外加工单失败'))
      }).finally(() => {
        this.loading = false
      })
    },
    loadRefs () {
      return Promise.all([
        bomHttp.get('/api/erp-bom/production-plans', { params: { page: 1, page_size: 100 } })
          .then(r => { this.planList = (r.data && r.data.items) || [] }).catch(() => {}),
        bomHttp.get('/api/erp-bom').then(r => { this.bomList = (r.data && r.data.items) || [] }).catch(() => {}),
        bomHttp.get('/api/erp-bom/suppliers').then(r => { this.supplierList = (r.data && r.data.items) || [] }).catch(() => {})
      ])
    },
    checkRoutePlanId () {
      const pid = this.$route && this.$route.query && this.$route.query.planId
      if (!pid) return
      const matched = this.planList.find(p => String(p.id) === String(pid))
      if (matched) {
        this.openCreateModal(matched)
      }
    },
    onSourceModeChange () {
      if (this.createForm.source_mode === 'BOM') {
        this.createForm.plan_id = undefined
        this.createForm.plan_no = ''
      } else {
        this.createForm.bom_id = undefined
      }
    },
    onSelectPlan (planId) {
      if (!planId) {
        this.createForm.plan_no = ''
        this.createForm.bom_id = undefined
        return
      }
      const p = this.planList.find(x => Number(x.id) === Number(planId))
      if (p) {
        this.createForm.plan_no = p.plan_no || ''
        this.createForm.bom_id = Number(p.bom_id)
        this.createForm.plan_qty = Math.max(1, Math.round(Number(p.plan_qty || 100)))
        if (!this.createForm.remark) {
          this.createForm.remark = `来自生产计划 ${p.plan_no}`
        }
      }
    },
    openCreateModal (presetPlan) {
      const hasPlan = Boolean(presetPlan && presetPlan.id)
      this.createForm = {
        source_mode: 'PLAN',
        plan_id: hasPlan ? Number(presetPlan.id) : undefined,
        plan_no: hasPlan && presetPlan.plan_no ? presetPlan.plan_no : '',
        bom_id: hasPlan && presetPlan.bom_id ? Number(presetPlan.bom_id) : undefined,
        vendor_id: undefined,
        plan_qty: hasPlan && presetPlan.plan_qty ? Math.max(1, Math.round(Number(presetPlan.plan_qty))) : 100,
        remark: hasPlan && presetPlan.plan_no ? `来自生产计划 ${presetPlan.plan_no}` : ''
      }
      this.createVisible = true
    },
    submitCreate () {
      if (this.createForm.source_mode === 'PLAN' && !this.createForm.plan_id) {
        return this.$message.warning('请选择关联的生产计划')
      }
      if (!this.createForm.bom_id) return this.$message.warning('请选择 BOM 清单')
      if (!this.createForm.vendor_id) return this.$message.warning('请选择委外加工厂')
      this.createSaving = true
      bomHttp.post('/api/erp-v2/outsource-orders', this.createForm).then(r => {
        this.$message.success(`已创建委外加工单 ${(r.data && r.data.wo_no) || ''}`)
        this.createVisible = false
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '创建委外加工单失败'))
      }).finally(() => {
        this.createSaving = false
      })
    },
    fmtPacks (qty, packQty) {
      const q = Number(qty || 0)
      const p = Math.max(1, Number(packQty || 1))
      const val = q / p
      return Math.abs(val - Math.round(val)) < 1e-6 ? String(Math.round(val)) : val.toFixed(1)
    },
    applyIssueModeToRows () {
      if (!this.detailOrder || !Array.isArray(this.detailOrder.materials)) return
      this.detailOrder.materials.forEach(m => {
        const target = this.issueMode === 'PACK'
          ? Math.round(Number(m.suggested_issue_qty || m.required_qty || 0))
          : Math.round(Number(m.required_qty || 0))
        this.$set(m, '_issue_qty', Math.max(1, target))
      })
    },
    openDetail (woId) {
      this.detailVisible = true
      this.detailLoading = true
      this.issueMode = 'PACK'
      bomHttp.get(`/api/erp-v2/outsource-orders/${woId}`).then(r => {
        this.detailOrder = r.data || null
        this.applyIssueModeToRows()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '加载详情失败'))
      }).finally(() => {
        this.detailLoading = false
      })
    },
    doIssueMaterials (autoApprove = false) {
      if (!this.detailOrder) return
      const itemQuantities = (this.detailOrder.materials || []).map(m => ({
        id: m.id,
        issue_qty: Math.max(1, Math.round(Number(m._issue_qty || m.suggested_issue_qty || m.required_qty || 0)))
      }))
      this.actionLoading = true
      bomHttp.post(`/api/erp-v2/outsource-orders/${this.detailOrder.id}/issue`, {
        auto_approve: Boolean(autoApprove),
        issue_mode: this.issueMode,
        item_quantities: itemQuantities
      }).then(r => {
        this.detailOrder = r.data || this.detailOrder
        this.applyIssueModeToRows()
        const no = this.detailOrder.issue_bill_no || ''
        if (autoApprove) {
          this.$message.success(`发料出库成功，已生成出库单 ${no}`)
        } else {
          this.$message.success(`已生成待审发料单 ${no}，请仓库管理员前往「仓库管理 → 其它出库」拣货审核出库`)
        }
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '发起发料失败'))
      }).finally(() => {
        this.actionLoading = false
      })
    },
    openCompleteModal () {
      this.completeForm = { complete_qty: Math.max(1, this.remainCompleteQty), batch_process_fee: 0, need_fqc: false }
      this.completeVisible = true
    },
    submitComplete () {
      if (!this.detailOrder) return
      this.actionLoading = true
      bomHttp.post(`/api/erp-v2/outsource-orders/${this.detailOrder.id}/complete`, this.completeForm).then(r => {
        const d = r.data || {}
        this.detailOrder = d
        this.completeVisible = false
        if (d.created_qc_no) {
          this.$message.success(`已生成 FQC 成品检验单 ${d.created_qc_no}，请前往「质检管理」完成判定`)
        } else {
          this.$message.success(`完工入库成功，已生成入库单 ${d.created_in_bill_no || ''}`)
        }
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '完工提交失败'))
      }).finally(() => {
        this.actionLoading = false
      })
    },
    openReturnModal () {
      const mats = (this.detailOrder && this.detailOrder.materials) || []
      this.returnRows = mats.map(m => ({
        ...m,
        max_return: Math.max(0, Number(m.issued_qty || 0) - Number(m.returned_qty || 0)),
        return_qty: 0
      }))
      this.returnVisible = true
    },
    submitReturn () {
      const items = this.returnRows
        .filter(r => Number(r.return_qty || 0) > 0)
        .map(r => ({ material_id: r.material_id, return_qty: Number(r.return_qty) }))
      if (!items.length) return this.$message.warning('请至少填写一项大于 0 的退料数量')
      this.actionLoading = true
      bomHttp.post(`/api/erp-v2/outsource-orders/${this.detailOrder.id}/return-materials`, { items }).then(r => {
        const d = r.data || {}
        this.detailOrder = d
        this.returnVisible = false
        this.$message.success(`退料入库成功，已生成入库单 ${d.created_return_bill_no || ''}`)
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '退料提交失败'))
      }).finally(() => {
        this.actionLoading = false
      })
    },
    invalidateOrder (woId) {
      bomHttp.delete(`/api/erp-v2/outsource-orders/${woId}`).then(() => {
        this.$message.success('已置为失效')
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '失效操作失败'))
      })
    },
    printIssueList () {
      if (!this.detailOrder) return
      const wo = this.detailOrder
      const mats = wo.materials || []
      const esc = v => String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      let companyName = '广东明燊智能信息技术有限公司'
      try {
        const saved = Vue.ls && Vue.ls.get('cs_erp_po_print_company_v1')
        if (saved && typeof saved === 'object' && saved.name) companyName = saved.name
      } catch (e) {}
      const rowsHtml = mats.map((m, idx) => {
        const pq = Math.max(1, Number(m.pack_qty || 1))
        const pu = m.pack_unit || '盘'
        const mpqStr = pq > 1 ? `${pq}/${pu}` : `1/${m.unit || 'PCS'}`
        const actualQ = wo.status === 'DRAFT'
          ? Math.round(Number(m._issue_qty || m.suggested_issue_qty || m.required_qty || 0))
          : Math.round(Number(m.issued_qty || m.required_qty || 0))
        const packNote = pq > 1 ? ` (${this.fmtPacks(actualQ, pq)}${pu})` : ''
        return `
        <tr>
          <td style="text-align:center;">${idx + 1}</td>
          <td>${esc(m.material_name || '-')}</td>
          <td>${esc(m.material_spec || '-')}</td>
          <td style="text-align:center;">${esc(m.shelf_position || '-')}</td>
          <td style="text-align:center;">${esc(mpqStr)}</td>
          <td style="text-align:right;">${esc(m.unit_qty)}</td>
          <td style="text-align:right;">${Math.round(Number(m.required_qty || 0))}</td>
          <td style="text-align:right;font-weight:700;">${actualQ}${esc(packNote)}</td>
          <td style="text-align:right;">${Math.round(Number(m.live_stock || 0))}</td>
          <td style="text-align:center;">□</td>
        </tr>`
      }).join('')
      const nowStr = new Date().toLocaleString()
      const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><title>委外发料/备料清单 - ${esc(wo.wo_no)}</title>
        <style>
          body{font-family:"Microsoft YaHei",Arial,sans-serif;padding:20px;color:#111;font-size:12px;}
          .company-title{text-align:center;font-size:17px;font-weight:700;margin:0 0 4px;letter-spacing:2px;}
          h2{text-align:center;margin:0 0 12px;font-size:16px;letter-spacing:2px;}
          .meta{display:flex;flex-wrap:wrap;gap:10px 26px;margin-bottom:12px;padding:8px 12px;border:1px solid #cbd5e1;background:#f8fafc;}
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
        <h2>委外加工发料 / 备料清单（SMT 随货签收单）</h2>
        <div class="meta">
          <div><b>委外单号：</b>${esc(wo.wo_no)}</div>
          <div><b>关联生产计划：</b>${esc(wo.plan_no || '-')}</div>
          <div><b>委外加工厂：</b>${esc(wo.vendor_name || '-')}</div>
          <div><b>计划加工套数：</b>${esc(wo.plan_qty)} 套</div>
          <div><b>发料出库单号：</b>${esc(wo.issue_bill_no || '待发料')}</div>
          <div><b>打印时间：</b>${esc(nowStr)}</div>
        </div>
        <table>
          <thead><tr>
            <th style="width:36px;">序号</th><th>物料名称</th><th>规格型号</th><th style="width:76px;">仓位货架</th><th style="width:72px;">最小包装</th>
            <th style="width:52px;">单套</th><th style="width:65px;">理论应发</th><th style="width:105px;">实发(整包)</th>
            <th style="width:68px;">当前库存</th><th style="width:52px;">点检签收</th>
          </tr></thead>
          <tbody>${rowsHtml}</tbody>
        </table>
        <div class="sign">
          <div>发料仓管：___________________</div>
          <div>物流/经办人：___________________</div>
          <div>贴片厂收料签收：___________________</div>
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
