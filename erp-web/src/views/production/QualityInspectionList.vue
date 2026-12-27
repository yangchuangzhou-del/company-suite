<template>
  <a-row :gutter="16">
    <a-col :md="24">
      <a-card :bordered="false">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 14px;">
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
            <a-input-search
              v-model="filters.q"
              placeholder="搜质检单号 / 来源单号 / 物料 / 供应商"
              style="width: 280px;"
              allowClear
              @search="loadList"
            />
            <a-select v-model="filters.qc_type" style="width: 130px;" @change="loadList">
              <a-select-option value="">全部检验类型</a-select-option>
              <a-select-option value="IQC">IQC 来料检验</a-select-option>
              <a-select-option value="FQC">FQC 成品检验</a-select-option>
            </a-select>
            <a-select v-model="filters.status" style="width: 130px;" @change="loadList">
              <a-select-option value="">全部状态</a-select-option>
              <a-select-option value="0">待检</a-select-option>
              <a-select-option value="1">已判定</a-select-option>
              <a-select-option value="2">已执行出入库</a-select-option>
            </a-select>
            <a-button icon="reload" @click="loadList">刷新</a-button>
          </div>
          <div>
            <a-button type="primary" icon="plus" @click="openCreateModal">新增质检单</a-button>
          </div>
        </div>

        <a-table
          :columns="columns"
          :dataSource="qcList"
          :loading="loading"
          rowKey="id"
          size="middle"
          bordered
          :scroll="{ x: 1280 }"
          :pagination="{ pageSize: 20, showTotal: t => `共 ${t} 条质检单` }"
        >
          <span slot="typeSlot" slot-scope="t">
            <a-tag :color="t === 'IQC' ? 'blue' : 'purple'">{{ t === 'IQC' ? 'IQC 来料' : 'FQC 成品' }}</a-tag>
          </span>
          <div slot="qtySlot" slot-scope="t, r">
            <div>送检: <b>{{ r.inspect_qty }}</b></div>
            <div v-if="r.status > 0" style="font-size: 12px;">
              <span style="color: #15803d;">合格 {{ r.qualified_qty }}</span> /
              <span :style="{ color: Number(r.unqualified_qty || 0) > 0 ? '#dc2626' : '#64748b' }">不良 {{ r.unqualified_qty }}</span>
            </div>
          </div>
          <span slot="dispSlot" slot-scope="t">
            <a-tag v-if="t === 'ACCEPT'" color="green">合格入库</a-tag>
            <a-tag v-else-if="t === 'CONCESSION'" color="orange">让步接收</a-tag>
            <a-tag v-else-if="t === 'REJECT'" color="red">拒收退货</a-tag>
            <a-tag v-else-if="t === 'REWORK'" color="volcano">返工</a-tag>
            <a-tag v-else>待判定</a-tag>
          </span>
          <span slot="statusSlot" slot-scope="t">
            <a-tag v-if="t === 0" color="orange">待检</a-tag>
            <a-tag v-else-if="t === 1" color="blue">已判定</a-tag>
            <a-tag v-else-if="t === 2" color="green">已执行入库/退货</a-tag>
          </span>
          <div slot="resultSlot" slot-scope="t, r" style="font-size: 12px;">
            <div v-if="r.result_in_bill_no" style="color: #15803d;">入库: {{ r.result_in_bill_no }}</div>
            <div v-if="r.result_return_bill_no" style="color: #dc2626;">退货: {{ r.result_return_bill_no }}</div>
            <span v-if="!r.result_in_bill_no && !r.result_return_bill_no" style="color: #94a3b8;">-</span>
          </div>
          <span slot="opSlot" slot-scope="t, r">
            <template v-if="r.status === 0">
              <a style="color: #1890ff; font-weight: 500;" @click="openJudgeModal(r)">质检判定</a>
              <a-divider type="vertical" />
              <a-popconfirm title="确定将该待检单置为失效吗？" @confirm="invalidateQc(r.id)">
                <a style="color: #ff4d4f;">失效</a>
              </a-popconfirm>
            </template>
            <span v-else style="color: #94a3b8;">已结案</span>
          </span>
        </a-table>
      </a-card>
    </a-col>

    <!-- 新增质检单弹窗 -->
    <a-modal
      title="新增质检单（IQC / FQC）"
      :visible="createVisible"
      :confirmLoading="createSaving"
      @ok="submitCreate"
      @cancel="createVisible = false"
      okText="创建质检单"
      cancelText="取消"
      :width="580"
    >
      <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 16 }">
        <a-form-item label="检验类型" :required="true">
          <a-radio-group v-model="createForm.qc_type">
            <a-radio-button value="IQC">IQC 来料检验</a-radio-button>
            <a-radio-button value="FQC">FQC 成品检验</a-radio-button>
          </a-radio-group>
        </a-form-item>
        <a-form-item label="物料 / 商品" :required="true">
          <a-select
            v-model="createForm.material_id"
            showSearch
            :filterOption="false"
            placeholder="输入名称/规格/条码搜索物料或商品"
            @search="searchMaterials"
          >
            <a-select-option v-for="m in materialOptions" :key="m.id" :value="m.id">
              {{ m.name }} {{ m.standard ? '(' + m.standard + ')' : '' }} [{{ m.bar_code || m.barCode || '' }}]
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="来源单号">
          <a-input v-model="createForm.source_bill_no" placeholder="如采购入库单号或委外加工单号（选填）" />
        </a-form-item>
        <a-form-item label="供应商 / 加工厂">
          <a-select v-model="createForm.supplier_id" showSearch allowClear optionFilterProp="children" placeholder="选填">
            <a-select-option v-for="s in supplierList" :key="s.id" :value="s.id">{{ s.supplier }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="目标入库仓库">
          <a-select v-model="createForm.depot_id" placeholder="默认按检验类型匹配">
            <a-select-option v-for="d in depotList" :key="d.id" :value="d.id">{{ d.name }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="送检数量" :required="true">
          <a-input-number v-model="createForm.inspect_qty" :min="1" :precision="0" style="width: 100%;" />
        </a-form-item>
        <a-form-item label="备注">
          <a-input v-model="createForm.remark" placeholder="选填" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 质检判定弹窗 -->
    <a-modal
      :title="'质检判定 — ' + (judgeTarget ? judgeTarget.qc_no : '')"
      :visible="judgeVisible"
      :confirmLoading="judgeSaving"
      @ok="submitJudge"
      @cancel="judgeVisible = false"
      okText="提交判定结果"
      cancelText="取消"
      :width="560"
    >
      <a-form v-if="judgeTarget" :label-col="{ span: 6 }" :wrapper-col="{ span: 16 }">
        <a-form-item label="检验物料">
          <b>{{ judgeTarget.material_name }}</b>
          <span v-if="judgeTarget.material_spec" style="color:#64748b;"> ({{ judgeTarget.material_spec }})</span>
        </a-form-item>
        <a-form-item label="送检数量">
          <b>{{ judgeTarget.inspect_qty }}</b>
        </a-form-item>
        <a-form-item label="合格数量" :required="true">
          <a-input-number
            v-model="judgeForm.qualified_qty"
            :min="0"
            :max="Number(judgeTarget.inspect_qty || 0)"
            :precision="0"
            style="width: 100%;"
            @change="onQualifiedChange"
          />
        </a-form-item>
        <a-form-item label="不合格数量" :required="true">
          <a-input-number
            v-model="judgeForm.unqualified_qty"
            :min="0"
            :max="Number(judgeTarget.inspect_qty || 0)"
            :precision="0"
            style="width: 100%;"
          />
        </a-form-item>
        <a-form-item label="处置结论" :required="true">
          <a-radio-group v-model="judgeForm.disposition" size="small">
            <a-radio-button value="ACCEPT">合格入库</a-radio-button>
            <a-radio-button value="CONCESSION">让步接收</a-radio-button>
            <a-radio-button value="REJECT">拒收退货</a-radio-button>
            <a-radio-button value="REWORK">返工</a-radio-button>
          </a-radio-group>
        </a-form-item>
        <a-form-item label="不良原因" :required="Number(judgeForm.unqualified_qty || 0) > 0">
          <a-textarea
            v-model="judgeForm.defect_reason"
            :rows="2"
            placeholder="当不合格数量 > 0 时必填，例如：引脚氧化 / 外观划伤 / 阻值超差"
          />
        </a-form-item>
        <a-form-item label="自动过账">
          <a-checkbox v-model="judgeForm.execute_stock">
            自动执行入库 / 生成采购退货单（推荐开启）
          </a-checkbox>
        </a-form-item>
      </a-form>
    </a-modal>
  </a-row>
</template>

<script>
import { bomErrMsg, bomHttp } from '@/utils/bomHttp'

export default {
  name: 'QualityInspectionList',
  data () {
    return {
      loading: false,
      qcList: [],
      filters: { q: '', qc_type: '', status: '' },
      supplierList: [],
      depotList: [],
      materialOptions: [],

      createVisible: false,
      createSaving: false,
      createForm: {
        qc_type: 'IQC',
        material_id: undefined,
        source_bill_no: '',
        supplier_id: undefined,
        depot_id: undefined,
        inspect_qty: 100,
        remark: ''
      },

      judgeVisible: false,
      judgeSaving: false,
      judgeTarget: null,
      judgeForm: {
        qualified_qty: 0,
        unqualified_qty: 0,
        disposition: 'ACCEPT',
        defect_reason: '',
        execute_stock: true
      },

      columns: [
        { title: '质检单号', dataIndex: 'qc_no', width: 165 },
        { title: '类型', dataIndex: 'qc_type', width: 100, align: 'center', scopedSlots: { customRender: 'typeSlot' } },
        { title: '来源单号', dataIndex: 'source_bill_no', width: 155, ellipsis: true },
        { title: '物料 / 商品', dataIndex: 'material_name', width: 165, ellipsis: true },
        { title: '供应商 / 加工厂', dataIndex: 'supplier_name', width: 130, ellipsis: true },
        { title: '送检 / 合格 / 不良', key: 'qty', width: 145, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
        { title: '处置结论', dataIndex: 'disposition', width: 105, align: 'center', scopedSlots: { customRender: 'dispSlot' } },
        { title: '状态', dataIndex: 'status', width: 120, align: 'center', scopedSlots: { customRender: 'statusSlot' } },
        { title: '关联单据', key: 'res', width: 155, scopedSlots: { customRender: 'resultSlot' } },
        { title: '不良原因', dataIndex: 'defect_reason', width: 150, ellipsis: true },
        { title: '创建时间', dataIndex: 'create_time', width: 155 },
        { title: '操作', key: 'op', width: 130, align: 'center', fixed: 'right', scopedSlots: { customRender: 'opSlot' } }
      ]
    }
  },
  created () {
    this.loadList()
    this.loadRefs()
  },
  methods: {
    loadList () {
      this.loading = true
      bomHttp.get('/api/erp-v2/quality-inspections', {
        params: {
          q: this.filters.q || '',
          qc_type: this.filters.qc_type || '',
          status: this.filters.status !== '' ? this.filters.status : ''
        }
      }).then(r => {
        this.qcList = (r.data && r.data.items) || []
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '加载质检单失败'))
      }).finally(() => {
        this.loading = false
      })
    },
    loadRefs () {
      bomHttp.get('/api/erp-bom/suppliers').then(r => { this.supplierList = (r.data && r.data.items) || [] }).catch(() => {})
      bomHttp.get('/api/erp-bom/depots').then(r => {
        this.depotList = ((r.data && r.data.items) || []).filter(d => d.depot_type !== 'PLATFORM')
      }).catch(() => {})
      this.searchMaterials('')
    },
    searchMaterials (q) {
      bomHttp.get('/api/erp-bom/materials/search', {
        params: { q: q || '', limit: 30, material_type: 'ALL' }
      }).then(r => {
        this.materialOptions = (r.data && r.data.items) || []
      }).catch(() => {})
    },
    openCreateModal () {
      this.createForm = {
        qc_type: 'IQC',
        material_id: undefined,
        source_bill_no: '',
        supplier_id: undefined,
        depot_id: undefined,
        inspect_qty: 100,
        remark: ''
      }
      this.createVisible = true
    },
    submitCreate () {
      if (!this.createForm.material_id) return this.$message.warning('请选择待检验物料/商品')
      this.createSaving = true
      bomHttp.post('/api/erp-v2/quality-inspections', this.createForm).then(r => {
        this.$message.success(`已创建质检单 ${(r.data && r.data.qc_no) || ''}`)
        this.createVisible = false
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '创建质检单失败'))
      }).finally(() => {
        this.createSaving = false
      })
    },
    openJudgeModal (record) {
      this.judgeTarget = record
      this.judgeForm = {
        qualified_qty: Number(record.inspect_qty || 0),
        unqualified_qty: 0,
        disposition: 'ACCEPT',
        defect_reason: '',
        execute_stock: true
      }
      this.judgeVisible = true
    },
    onQualifiedChange (val) {
      if (!this.judgeTarget) return
      const total = Number(this.judgeTarget.inspect_qty || 0)
      const q = Math.max(0, Math.min(total, Number(val || 0)))
      this.judgeForm.unqualified_qty = Math.max(0, Math.round(total - q))
    },
    submitJudge () {
      if (!this.judgeTarget) return
      if (Number(this.judgeForm.unqualified_qty || 0) > 0 && !(this.judgeForm.defect_reason || '').trim()) {
        return this.$message.warning('存在不合格品时必须填写不良原因')
      }
      this.judgeSaving = true
      bomHttp.post(`/api/erp-v2/quality-inspections/${this.judgeTarget.id}/judge`, this.judgeForm).then(r => {
        const d = r.data || {}
        let msg = `质检判定完成`
        if (d.result_in_bill_no) msg += `，已自动入库 ${d.result_in_bill_no}`
        if (d.result_return_bill_no) msg += `，已生成退货单 ${d.result_return_bill_no}`
        this.$message.success(msg)
        this.judgeVisible = false
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '提交质检判定失败'))
      }).finally(() => {
        this.judgeSaving = false
      })
    },
    invalidateQc (qcId) {
      bomHttp.delete(`/api/erp-v2/quality-inspections/${qcId}`).then(() => {
        this.$message.success('已置为失效')
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '失效操作失败'))
      })
    }
  }
}
</script>
