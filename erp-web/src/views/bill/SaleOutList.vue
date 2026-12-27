<!-- create j i s h e n g h u a -->
<template>
  <a-row :gutter="24">
    <a-col :md="24">
      <a-card :style="cardStyle" :bordered="false">
        <!-- 查询区域 -->
        <div class="table-page-search-wrapper">
          <!-- 搜索区域 -->
          <a-form layout="inline" @keyup.enter.native="searchQuery">
            <a-row :gutter="24">
              <a-col :md="6" :sm="24">
                <a-form-item label="出库单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入出库单号" v-model="queryParam.number"></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item label="销售订单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入关联销售订单号" v-model="queryParam.linkNumber"></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item label="商品信息" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入条码、名称、规格、型号等" v-model="queryParam.materialParam"></a-input>
                </a-form-item>
              </a-col>
              <span style="float: left;overflow: hidden;" class="table-page-search-submitButtons">
                <a-col :md="6" :sm="24">
                  <a-button type="primary" @click="searchQuery">查询</a-button>
                  <a-button style="margin-left: 8px" @click="searchReset">重置</a-button>
                  <a @click="handleToggleSearch" style="margin-left: 8px">
                    {{ toggleSearchStatus ? '收起' : '展开' }}
                    <a-icon :type="toggleSearchStatus ? 'up' : 'down'"/>
                  </a>
                </a-col>
              </span>
            </a-row>
            <template v-if="toggleSearchStatus">
              <a-row :gutter="24">
                <a-col :md="6" :sm="24">
                  <a-form-item label="客户" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择客户" showSearch allow-clear optionFilterProp="children" v-model="queryParam.organId" @search="handleSearchCustomer">
                      <div slot="dropdownRender" slot-scope="menu">
                        <v-nodes :vnodes="menu" />
                        <a-divider style="margin: 4px 0;" />
                        <div class="dropdown-btn" @mousedown="e => e.preventDefault()" @click="initCustomer(0)"><a-icon type="reload" /> 刷新列表</div>
                      </div>
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option v-for="(item,index) in cusList" :key="index" :value="item.id">
                        {{ item.supplier }}
                      </a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="仓库名称" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择仓库" showSearch allow-clear optionFilterProp="children" v-model="queryParam.depotId">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option v-for="(depot,index) in depotList" :key="index" :value="depot.id">
                        {{ depot.depotName }}
                      </a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="操作员" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择操作员" showSearch allow-clear optionFilterProp="children" v-model="queryParam.creator">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option v-for="(item,index) in userList" :key="index" :value="item.id">
                        {{ item.userName }}
                      </a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="创建时间" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-range-picker
                      style="width:100%"
                      v-model="queryParam.createTimeRange"
                      format="YYYY-MM-DD"
                      :placeholder="['开始时间', '结束时间']"
                      @change="onDateChange"
                      @ok="onDateOk"
                    />
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="结算账户" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择结算账户" showSearch allow-clear optionFilterProp="children" v-model="queryParam.accountId">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option v-for="(item,index) in accountList" :key="index" :value="item.id">
                        {{ item.name }}
                      </a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="本次欠款" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择有无本次欠款" allow-clear v-model="queryParam.hasDebt">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option value="1">有欠款</a-select-option>
                      <a-select-option value="0">无欠款</a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="最终欠款" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择有无最终欠款" allow-clear v-model="queryParam.hasLastDebt">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option value="1">有欠款</a-select-option>
                      <a-select-option value="0">无欠款</a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="审核状态" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择审核状态" allow-clear v-model="queryParam.status">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option value="0">未审核</a-select-option>
                      <a-select-option value="9" v-if="!checkFlag">审核中</a-select-option>
                      <a-select-option value="1">已审核</a-select-option>
                      <a-select-option value="4">审核不通过</a-select-option>
                      <a-select-option value="3">部分出库</a-select-option>
                      <a-select-option value="2">完成出库</a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="备注" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入备注" v-model="queryParam.remark"></a-input>
                  </a-form-item>
                </a-col>
              </a-row>
            </template>
          </a-form>
        </div>
        <!-- 操作按钮区域 -->
        <div class="table-operator"  style="margin-top: 5px">
          <a-button v-if="btnEnableList.indexOf(1)>-1" @click="myHandleAdd" type="primary" icon="plus">新增</a-button>
          <a-button v-if="isShowExcel && btnEnableList.indexOf(3)>-1" icon="download" @click="handleExport">导出</a-button>
          <a-popover trigger="click" placement="right">
            <template slot="content">
              <a-checkbox-group @change="onColChange" v-model="settingDataIndex" :defaultValue="settingDataIndex">
                <a-row style="width: 500px">
                  <template v-for="(item,index) in defColumns">
                    <template>
                      <a-col :span="8">
                        <a-checkbox :value="item.dataIndex">
                          <j-ellipsis :value="item.title" :length="10"></j-ellipsis>
                        </a-checkbox>
                      </a-col>
                    </template>
                  </template>
                </a-row>
                <a-row style="padding-top: 10px;">
                  <a-col>
                    恢复默认列配置：<a-button @click="handleRestDefault" type="link" size="small">恢复默认</a-button>
                  </a-col>
                </a-row>
              </a-checkbox-group>
            </template>
            <a-button icon="setting">列设置</a-button>
          </a-popover>
          <a-tooltip placement="left" title="销售出库单审核后自动扣减库存；已审核的销售出库单可在操作列直接发起退货。" slot="action">
            <a-icon v-if="btnEnableList.indexOf(1)>-1" type="question-circle" style="font-size:20px;float:right;" />
          </a-tooltip>
        </div>
        <!-- table区域-begin -->
        <div>
          <a-table
            ref="table"
            size="middle"
            bordered
            rowKey="id"
            :columns="columns"
            :dataSource="dataSource"
            :components="handleDrag(columns)"
            :pagination="ipagination"
            :scroll="scroll"
            :loading="loading"
            @change="handleTableChange">
            <span slot="action" slot-scope="text, record" style="white-space: nowrap;">
              <a @click="myHandleDetail(record, '销售出库', prefixNo)">查看</a>
              <template v-if="(record.status === '0' || record.status === '4') && checkFlag && btnEnableList.indexOf(2)>-1">
                <a-divider type="vertical" />
                <a @click="handleRowAudit(record)">审核</a>
              </template>
              <template v-else-if="record.status === '1' && btnEnableList.indexOf(1)>-1">
                <a-divider type="vertical" />
                <a @click="handleRowReturn(record)">退货</a>
              </template>
              <template v-if="record.status === '0' && btnEnableList.indexOf(1)>-1">
                <a-divider type="vertical" />
                <a @click="myHandleEdit(record)">编辑</a>
              </template>
              <template v-if="btnEnableList.indexOf(1)>-1">
                <a-divider type="vertical" />
                <a @click="myHandleCopyAdd(record)">复制</a>
              </template>
              <template v-if="record.status === '0' && btnEnableList.indexOf(1)>-1">
                <a-divider type="vertical" />
                <a-popconfirm title="确定失效该单据吗?" @confirm="() => myHandleDelete(record)">
                  <a style="color:#ff4d4f;">失效</a>
                </a-popconfirm>
              </template>
            </span>
            <template slot="customRenderDepot" slot-scope="text, record">
              <div style="line-height: 1.4;">
                <div v-if="text">{{ text }}</div>
                <a-tag v-else-if="record.status === '0' || record.status === '4'" color="orange" style="margin:0;">待仓库指定</a-tag>
                <span v-else>-</span>
                <div v-if="record.shelfPositions" style="margin-top: 2px;">
                  <a-tag
                    v-for="pos in String(record.shelfPositions).split(',').filter(Boolean).slice(0, 3)"
                    :key="pos"
                    color="blue"
                    style="margin: 1px 2px 1px 0; font-family: Consolas, monospace; font-size: 11px;"
                  >{{ pos }}</a-tag>
                </div>
              </div>
            </template>
            <template slot="customRenderDebt" slot-scope="value, record">
              <a-tooltip title="有收款单">
                <span style="color:green" v-if="Number(value||0)>0 && Number(value||0)>Number(record.lastDebt||0)">{{ Number(value || 0).toFixed(2) }}</span>
              </a-tooltip>
              <a-tooltip title="暂未收款">
                <span style="color:red" v-if="Number(value||0)>0 && Number(value||0)===Number(record.lastDebt||0)">{{ Number(value || 0).toFixed(2) }}</span>
              </a-tooltip>
              <span v-if="Number(value||0)===0">0.00</span>
            </template>
            <template slot="customRenderStatus" slot-scope="status, record">
              <a-tag v-if="status == '0'" color="red">未审核</a-tag>
              <a-tag v-if="status == '1'" color="green">已审核</a-tag>
              <a-tooltip v-if="status == '4'" :title="record.auditRemark || '审核不通过'">
                <a-tag color="volcano">审核不通过</a-tag>
              </a-tooltip>
              <a-tag v-if="status == '2'" color="cyan">完成出库</a-tag>
              <a-tag v-if="status == '3'" color="blue">部分出库</a-tag>
              <a-tag v-if="status == '9'" color="orange">审核中</a-tag>
            </template>
          </a-table>
        </div>
        <!-- table区域-end -->
        <!-- 表单区域 -->
        <sale-out-modal ref="modalForm" @ok="modalFormOk" @close="modalFormClose"></sale-out-modal>
        <sale-back-modal ref="transferModalForm" @ok="modalFormOk" @close="modalFormClose"></sale-back-modal>
        <bill-detail ref="modalDetail" @ok="modalFormOk" @close="modalFormClose"></bill-detail>
        <bill-excel-iframe ref="billExcelIframe" @ok="modalFormOk" @close="modalFormClose"></bill-excel-iframe>

        <!-- 仓库审核出库弹窗（按商品逐行选出库仓库 + 核对实时库存/货架 + 实发数量） -->
        <a-modal
          :title="`确认审核出库 — ${auditModal.record ? (auditModal.record.number || '') : ''}`"
          :width="980"
          :visible="auditModal.visible"
          :confirmLoading="auditModal.submitting"
          :maskClosable="false"
          okText="确认提交"
          cancelText="取消"
          @ok="confirmSaleOutAudit"
          @cancel="auditModal.visible = false"
        >
          <a-spin :spinning="auditModal.loading">
            <a-form :labelCol="{ span: 3 }" :wrapperCol="{ span: 20 }">
              <a-form-item label="审核结果" required>
                <a-radio-group v-model="auditModal.decision" button-style="solid">
                  <a-radio-button value="1">审核通过并出库</a-radio-button>
                  <a-radio-button value="4">审核不通过</a-radio-button>
                </a-radio-group>
              </a-form-item>

              <template v-if="auditModal.decision === '1'">
                <a-form-item label="出库明细核对" required>
                  <a-table
                    :columns="auditItemColumns"
                    :dataSource="auditModal.items"
                    rowKey="id"
                    size="small"
                    bordered
                    :pagination="false"
                    :scroll="{ y: 300 }"
                  >
                    <span slot="matSlot" slot-scope="t, r">
                      <div style="font-weight: 500; color: #1e293b;">
                        <a-tag v-if="r.materialId" color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">#{{ r.materialId }}</a-tag>{{ r.name }}
                      </div>
                      <div style="font-size: 12px; color: #64748b;">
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
                        @change="val => onAuditRowDepotChange(r, val)"
                      >
                        <a-select-option v-for="d in auditModal.depots" :key="d.id" :value="d.id">
                          {{ d.name }}{{ d.depot_code ? (' (' + d.depot_code + ')') : '' }} · 可用 {{ Math.round(getAuditRowDepotStock(r, d.id)) }}
                        </a-select-option>
                      </a-select>
                    </span>
                    <span slot="posSlot" slot-scope="t">
                      <a-tag v-if="t" color="blue" style="font-family: Consolas, monospace; margin: 0;">{{ t }}</a-tag>
                      <span v-else style="color: #94a3b8;">-</span>
                    </span>
                    <span slot="stkSlot" slot-scope="t, r">
                      <span :style="{ fontWeight: 600, color: !r.depotId || Number(t || 0) < Number(r.actualQty || 0) ? '#ef4444' : '#16a34a' }">
                        {{ Math.round(Number(t || 0)) }} {{ r.unit }}
                      </span>
                    </span>
                    <span slot="qtySlot" slot-scope="t, r">
                      <a-input-number v-model="r.actualQty" :min="1" :precision="0" size="small" style="width: 82px;" />
                      <div style="font-size: 11px; color: #64748b;">计划: {{ Math.round(Number(r.planQty || 0)) }}</div>
                    </span>
                  </a-table>
                  <a-alert
                    v-if="auditMissingDepot"
                    type="warning"
                    show-icon
                    style="margin-top: 8px;"
                    message="请为每一行出库商品指定出库仓库后再提交审核。"
                  />
                  <a-alert
                    v-else-if="auditHasShortage"
                    type="error"
                    show-icon
                    style="margin-top: 8px;"
                    message="存在商品在所选出库仓库的可用库存不足，无法审核出库，请为对应行切换有货仓库或调整实发数量。"
                  />
                  <a-alert
                    v-else
                    type="info"
                    show-icon
                    style="margin-top: 8px;"
                    message="支持跨仓发货：系统已按各商品库存自动推荐最优仓库，审核通过后将分别扣减对应仓库库存并同步订单与财务应收。"
                  />
                </a-form-item>
              </template>

              <a-form-item v-else label="不通过原因" required>
                <a-textarea v-model="auditModal.auditRemark" :rows="3" placeholder="请填写审核不通过原因（必填）" :maxLength="500" />
              </a-form-item>
            </a-form>
          </a-spin>
        </a-modal>
      </a-card>
    </a-col>
  </a-row>
</template>
<script>
  import Vue from 'vue'
  import SaleOutModal from './modules/SaleOutModal'
  import SaleBackModal from './modules/SaleBackModal'
  import BillDetail from './dialog/BillDetail'
  import BillExcelIframe from '@/components/tools/BillExcelIframe'
  import { JeecgListMixin } from '@/mixins/JeecgListMixin'
  import { BillListMixin } from './mixins/BillListMixin'
  import { getAction, postAction } from '@/api/manage'
  import { bomHttp } from '@/utils/bomHttp'
  import JEllipsis from '@/components/jeecg/JEllipsis'
  import JDate from '@/components/jeecg/JDate'
  export default {
    name: "SaleOutList",
    mixins:[JeecgListMixin,BillListMixin],
    components: {
      SaleOutModal,
      SaleBackModal,
      BillDetail,
      BillExcelIframe,
      JEllipsis,
      JDate,
      VNodes: {
        functional: true,
        render: (h, ctx) => ctx.props.vnodes,
      }
    },
    data () {
      return {
        // 查询条件
        queryParam: {
          number: "",
          materialParam: "",
          type: "出库",
          subType: "销售",
          organId: undefined,
          depotId: undefined,
          creator: undefined,
          linkNumber: "",
          accountId: undefined,
          hasDebt: undefined,
          hasLastDebt: undefined,
          status: undefined,
          salesMan: undefined,
          remark: ""
        },
        prefixNo: 'XSCK',
        urlPath: '/bill/sale_out',
        //出入库管理开关，适合独立仓管场景
        inOutManageFlag: false,
        labelCol: {
          span: 5
        },
        wrapperCol: {
          span: 18,
          offset: 1
        },
        // 默认索引
        defDataIndex:['number','status','depotName','organName','materialsList','materialCount','totalPrice','changeAmount','debt','linkNumber','operTimeStr','action'],
        // 默认列
        defColumns: [
          { title: '出库单号', dataIndex: 'number', width: 165 },
          { title: '状态', dataIndex: 'status', width: 82, align: "center",
            scopedSlots: { customRender: 'customRenderStatus' }
          },
          { title: '仓库 / 货架', dataIndex: 'depotName', width: 145,
            scopedSlots: { customRender: 'customRenderDepot' }
          },
          { title: '客户', dataIndex: 'organName', width: 115, ellipsis: true },
          { title: '出库商品', dataIndex: 'materialsList', width: 210, ellipsis: true },
          { title: '数量', dataIndex: 'materialCount', width: 72, align: 'right',
            customRender: t => (t != null && t !== '' ? Math.round(Number(t)) : 0)
          },
          { title: '应收总额', dataIndex: 'totalPrice', width: 92, align: 'right',
            customRender: t => Number(t || 0).toFixed(2)
          },
          { title: '本次实收', dataIndex: 'changeAmount', width: 92, align: 'right',
            customRender: t => Number(t || 0).toFixed(2)
          },
          { title: '本次欠款', dataIndex: 'debt', width: 88, align: 'right',
            scopedSlots: { customRender: 'customRenderDebt' }
          },
          { title: '关联订单', dataIndex: 'linkNumber', width: 155 },
          { title: '操作员', dataIndex: 'userName', width: 80, ellipsis: true },
          { title: '创建时间', dataIndex: 'operTimeStr', width: 150 },
          { title: '结算账户', dataIndex: 'accountName', width: 90 },
          { title: '备注', dataIndex: 'remark', width: 180, ellipsis: true },
          {
            title: '操作',
            dataIndex: 'action',
            align: "center", width: 255, fixed: 'right',
            scopedSlots: { customRender: 'action' },
          }
        ],
        url: {
          list: "/depotHead/list",
          delete: "/depotHead/delete",
          deleteBatch: "/depotHead/deleteBatch",
          batchSetStatusUrl: "/depotHead/batchSetStatus"
        },
        auditModal: {
          visible: false,
          loading: false,
          submitting: false,
          record: null,
          decision: '1',
          depots: [],
          stockMatrix: { by_material: {}, by_barcode: {} },
          items: [],
          auditRemark: ''
        },
        auditItemColumns: [
          { title: '出库商品', key: 'mat', width: 225, scopedSlots: { customRender: 'matSlot' } },
          { title: '出库仓库', key: 'depot', width: 195, scopedSlots: { customRender: 'depotSlot' } },
          { title: '所在货架', dataIndex: 'position', width: 118, align: 'center', scopedSlots: { customRender: 'posSlot' } },
          { title: '本仓可用', dataIndex: 'depotStock', width: 92, align: 'right', scopedSlots: { customRender: 'stkSlot' } },
          { title: '实发数量', key: 'qty', width: 102, align: 'center', scopedSlots: { customRender: 'qtySlot' } }
        ]
      }
    },
    computed: {
      auditMissingDepot() {
        return (this.auditModal.items || []).some(it => !it.depotId)
      },
      auditHasShortage() {
        return (this.auditModal.items || []).some(it => it.depotId && Number(it.actualQty || 0) > Number(it.depotStock || 0))
      }
    },
    created() {
      if (!Vue.ls.get('XSCK_UI_V2')) {
        Vue.ls.remove(this.prefixNo)
        Vue.ls.set('XSCK_UI_V2', 1)
        this.initColumnsSetting()
      }
      this.initSystemConfig()
      this.initCustomer()
      this.initSalesman()
      this.getDepotData()
      this.initUser()
      this.initAccount()
      this.initQuickBtn()
      this.getDepotByCurrentUser()
      this.applyRouteLinkFilter()
    },
    watch: {
      '$route.query.linkNumber' () {
        this.applyRouteLinkFilter()
      }
    },
    methods: {
      applyRouteLinkFilter() {
        const ln = this.$route && this.$route.query && this.$route.query.linkNumber
        if (ln) {
          this.$set(this.queryParam, 'linkNumber', String(ln))
          this.$nextTick(() => this.loadData(1))
        }
      },
      async handleRowAudit(record) {
        if (!record || !record.id) return
        this.auditModal.record = record
        this.auditModal.decision = '1'
        this.auditModal.auditRemark = ''
        this.auditModal.items = []
        this.auditModal.visible = true
        this.auditModal.loading = true
        try {
          const detRes = await getAction('/depotItem/getDetailList', { headerId: record.id, mpList: '', linkType: 'basic' })
          const rows = (detRes && detRes.code === 200 && detRes.data && detRes.data.rows) || []
          const mids = rows.map(r => r.materialId).filter(Boolean).join(',')
          const bcs = rows.map(r => r.barCode).filter(Boolean).join(',')
          const matRes = await bomHttp.get('/api/erp-v2/warehouse/stock-matrix', {
            params: { material_ids: mids, bar_codes: bcs }
          })
          const matrix = (matRes && matRes.data) || { depots: [], by_material: {}, by_barcode: {} }
          this.auditModal.depots = matrix.depots || []
          this.auditModal.stockMatrix = matrix

          this.auditModal.items = rows.map(r => {
            const entry = (r.materialId && matrix.by_material && matrix.by_material[String(r.materialId)])
              || (r.barCode && matrix.by_barcode && matrix.by_barcode[r.barCode])
              || null
            const existingDepotId = r.depotId ? Number(r.depotId) : undefined
            const pickedDepotId = existingDepotId || (entry && entry.best_depot_id) || (this.auditModal.depots[0] ? this.auditModal.depots[0].id : undefined)
            const dInfo = (entry && entry.depots && pickedDepotId && entry.depots[String(pickedDepotId)]) || { stock: 0, position: '' }
            return {
              id: r.id,
              materialId: r.materialId,
              barCode: r.barCode,
              name: r.name || r.barCode,
              standard: r.standard || '',
              unit: r.unit || 'PCS',
              planQty: Math.round(Number(r.operNumber || 0)),
              actualQty: Math.max(1, Math.round(Number(r.operNumber || 1))),
              depotId: pickedDepotId,
              depotStock: Number(dInfo.stock || 0),
              position: dInfo.position || ''
            }
          })
        } catch (e) {
          this.$message.error('加载出库明细与各仓实时库存失败')
        } finally {
          this.auditModal.loading = false
        }
      },
      getAuditRowDepotStock(row, depotId) {
        const m = this.auditModal.stockMatrix || {}
        const entry = (row.materialId && m.by_material && m.by_material[String(row.materialId)])
          || (row.barCode && m.by_barcode && m.by_barcode[row.barCode])
        const info = entry && entry.depots && entry.depots[String(depotId)]
        return info ? Number(info.stock || 0) : 0
      },
      onAuditRowDepotChange(row, depotId) {
        const m = this.auditModal.stockMatrix || {}
        const entry = (row.materialId && m.by_material && m.by_material[String(row.materialId)])
          || (row.barCode && m.by_barcode && m.by_barcode[row.barCode])
        const info = (entry && entry.depots && depotId && entry.depots[String(depotId)]) || { stock: 0, position: '' }
        this.$set(row, 'depotId', depotId)
        this.$set(row, 'depotStock', Number(info.stock || 0))
        this.$set(row, 'position', info.position || '')
      },
      async confirmSaleOutAudit() {
        const m = this.auditModal
        if (!m.record || !m.record.id) return
        if (m.decision === '4') {
          if (!(m.auditRemark || '').trim()) {
            this.$message.warning('审核不通过时必须填写不通过原因！')
            return
          }
        } else {
          if (this.auditMissingDepot) {
            this.$message.warning('请为每一行商品选择出库仓库！')
            return
          }
          if (this.auditHasShortage) {
            this.$message.error('存在商品在所选仓库可用库存不足，禁止负库存出库！')
            return
          }
        }
        m.submitting = true
        try {
          const payload = {
            status: m.decision,
            ids: String(m.record.id),
            auditRemark: (m.auditRemark || '').trim()
          }
          if (m.decision === '1') {
            payload.itemQuantities = (m.items || []).map(it => ({
              id: it.id,
              operNumber: Math.max(1, Math.round(Number(it.actualQty || it.planQty || 1))),
              depotId: it.depotId
            }))
          }
          const res = await postAction(this.url.batchSetStatusUrl, payload)
          if (res && res.code === 200) {
            this.$message.success(m.decision === '4' ? '已标记为审核不通过' : '审核出库成功，已分别扣减对应仓库库存并同步订单状态')
            m.visible = false
            this.loadData()
          } else {
            this.$message.warning((res && res.data && res.data.message) || (res && res.data) || '审核提交失败')
          }
        } catch (e) {
          this.$message.error('审核提交异常')
        } finally {
          m.submitting = false
        }
      },
      handleRowReturn(record) {
        if (!record || !record.id) return
        getAction('/depotItem/getDetailList', { headerId: record.id, mpList: '', linkType: 'basic' }).then((res) => {
          if (res && res.code === 200) {
            const transferParam = {
              list: res.data.rows,
              number: record.number,
              organId: record.organId,
              discount: record.discount || 0,
              deposit: 0,
              remark: record.remark,
              accountId: record.accountId,
              salesMan: record.salesMan
            }
            this.$refs.transferModalForm.action = 'add'
            this.$refs.transferModalForm.transferParam = transferParam
            this.$refs.transferModalForm.defaultDepotId = this.defaultDepotId
            this.$refs.transferModalForm.materialPriceTaxFlag = this.materialPriceTaxFlag
            this.$refs.transferModalForm.add()
            this.$refs.transferModalForm.title = '转销售退货'
          } else {
            this.$message.warning((res && res.data && res.data.message) || '获取出库明细失败')
          }
        })
      }
    }
  }
</script>
<style scoped>
  @import '~@assets/less/common.less'
</style>