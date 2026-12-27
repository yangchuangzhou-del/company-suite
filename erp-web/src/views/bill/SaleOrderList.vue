<!-- create jishenghua-->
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
                <a-form-item label="销售单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入销售单号" v-model="queryParam.number"></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item label="商品信息" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入条码、名称、助记码、规格、型号等信息" v-model="queryParam.materialParam"></a-input>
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
                  <a-form-item label="审核状态" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择审核状态" allow-clear v-model="queryParam.status">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option value="0">未审核</a-select-option>
                      <a-select-option value="9" v-if="!checkFlag">审核中</a-select-option>
                      <a-select-option value="1">已审核</a-select-option>
                      <a-select-option value="4">审核不通过</a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="执行状态" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择执行状态" allow-clear v-model="queryParam.execStatus">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option value="0">未出库</a-select-option>
                      <a-select-option value="1">部分出库</a-select-option>
                      <a-select-option value="2">已出库</a-select-option>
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
          <a-tooltip placement="left" title="销售订单审核后自动进入转销售出库流程，已审核未全部出库的订单可继续转销售出库。" slot="action">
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
            <span slot="action" slot-scope="text, record">
              <a @click="myHandleDetail(record, '销售订单', prefixNo)">查看</a>
              <template v-if="(record.status === '0' || record.status === '4') && checkFlag && btnEnableList.indexOf(2)>-1">
                <a-divider type="vertical" />
                <a @click="handleAuditAndTransferOut(record)">审核并转出库</a>
              </template>
              <template v-else-if="record.status === '1' && Number(record.execStatus || 0) !== 2 && Number(record.remainingToShipQty != null ? record.remainingToShipQty : 1) > 0 && btnEnableList.indexOf(1)>-1">
                <a-divider type="vertical" />
                <a @click="handleRowTransferOut(record)">转销售出库</a>
                <template v-if="Number(record.execStatus || 0) === 1">
                  <a-divider type="vertical" />
                  <a-popconfirm title="确定强制结单吗？结单后剩余未出库数量将不再出库" @confirm="() => handleRowForceClose(record)">
                    <a>强制结单</a>
                  </a-popconfirm>
                </template>
              </template>
              <template v-else-if="record.status === '1' && (Number(record.pendingOutCount || 0) > 0 || Number(record.allocatedOutQty || 0) > 0)">
                <a-divider type="vertical" />
                <a @click="goLinkedSaleOut(record)">查看出库单</a>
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
            <template slot="customRenderStatus" slot-scope="status, record">
              <a-tag v-if="status == '0'" color="red">未审核</a-tag>
              <a-tag v-else-if="status == '1'" color="green">已审核</a-tag>
              <a-tooltip v-else-if="status == '4'" :title="record.auditRemark || '审核不通过'">
                <a-tag color="volcano">审核不通过</a-tag>
              </a-tooltip>
              <a-tag v-else-if="status == '9'" color="orange">审核中</a-tag>
            </template>
            <template slot="customRenderExecStatus" slot-scope="execStatus, record">
              <a-tag v-if="execStatus == 2" color="cyan">已出库</a-tag>
              <a-tag v-else-if="execStatus == 1" color="blue">部分出库</a-tag>
              <a-tag v-else-if="Number((record && record.pendingOutCount) || 0) > 0" color="purple">待仓库出库</a-tag>
              <a-tag v-else color="orange">未出库</a-tag>
            </template>
            <template slot="customRenderPurchaseStatus" slot-scope="purchaseStatus">
              <a-tag v-if="purchaseStatus == '0'" color="red">未采购</a-tag>
              <a-tag v-if="purchaseStatus == '2'" color="cyan">完成采购</a-tag>
              <a-tag v-if="purchaseStatus == '3'" color="blue">部分采购</a-tag>
            </template>
          </a-table>
        </div>
        <!-- table区域-end -->
        <!-- 表单区域 -->
        <sale-order-modal ref="modalForm" @ok="modalFormOk" @close="modalFormClose"></sale-order-modal>
        <sale-out-modal ref="transferModalForm" @ok="modalFormOk" @close="modalFormClose"></sale-out-modal>
        <purchase-order-modal ref="transferPurchaseModalForm" @ok="modalFormOk" @close="modalFormClose"></purchase-order-modal>
        <bill-detail ref="modalDetail" @ok="modalFormOk" @close="modalFormClose"></bill-detail>
        <bill-excel-iframe ref="billExcelIframe" @ok="modalFormOk" @close="modalFormClose"></bill-excel-iframe>
      </a-card>
    </a-col>
  </a-row>
</template>
<script>
  import Vue from 'vue'
  import SaleOrderModal from './modules/SaleOrderModal'
  import SaleOutModal from './modules/SaleOutModal'
  import PurchaseOrderModal from './modules/PurchaseOrderModal'
  import BillDetail from './dialog/BillDetail'
  import BillExcelIframe from '@/components/tools/BillExcelIframe'
  import { getAction, postAction } from '@/api/manage'
  import { JeecgListMixin } from '@/mixins/JeecgListMixin'
  import { BillListMixin } from './mixins/BillListMixin'
  import { getCurrentSystemConfig } from '@/api/api'
  import JEllipsis from '@/components/jeecg/JEllipsis'
  import JDate from '@/components/jeecg/JDate'
  export default {
    name: "SaleOrderList",
    mixins:[JeecgListMixin,BillListMixin],
    components: {
      SaleOrderModal,
      SaleOutModal,
      PurchaseOrderModal,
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
          type: "其它",
          subType: "销售订单",
          organId: undefined,
          depotId: undefined,
          accountId: undefined,
          creator: undefined,
          status: undefined,
          salesMan: undefined,
          remark: ""
        },
        prefixNo: 'XSDD',
        urlPath: '/bill/sale_order',
        //以销定购开关
        purchaseBySaleFlag: false,
        labelCol: {
          span: 5
        },
        wrapperCol: {
          span: 18,
          offset: 1
        },
        // 默认索引
        defDataIndex:['number','status','execStatus','organName','materialsList','materialCount','totalPrice','changeAmount','userName','operTimeStr','action'],
        // 默认列
        defColumns: [
          { title: '销售单号', dataIndex: 'number', width: 165 },
          { title: '审核状态', dataIndex: 'status', width: 85, align: "center",
            scopedSlots: { customRender: 'customRenderStatus' }
          },
          { title: '执行状态', dataIndex: 'execStatus', width: 88, align: "center",
            scopedSlots: { customRender: 'customRenderExecStatus' }
          },
          { title: '客户', dataIndex: 'organName', width: 125, ellipsis: true },
          { title: '销售商品', dataIndex: 'materialsList', width: 220, ellipsis: true },
          { title: '数量', dataIndex: 'materialCount', width: 75, align: 'right',
            customRender: t => (t != null && t !== '' ? Math.round(Number(t)) : 0)
          },
          { title: '订单总额', dataIndex: 'totalPrice', width: 95, align: 'right',
            customRender: t => Number(t || 0).toFixed(2)
          },
          { title: '预收订金', dataIndex: 'changeAmount', width: 90, align: 'right',
            customRender: t => Number(t || 0).toFixed(2)
          },
          { title: '操作员', dataIndex: 'userName', width: 85, ellipsis: true },
          { title: '创建时间', dataIndex: 'operTimeStr', width: 150 },
          { title: '结算账户', dataIndex: 'accountName', width: 95 },
          { title: '备注', dataIndex: 'remark', width: 180, ellipsis: true },
          { title: '采购进度', dataIndex: 'purchaseStatus', width: 80, align: "center",
            scopedSlots: { customRender: 'customRenderPurchaseStatus' }
          },
          {
            title: '操作',
            dataIndex: 'action',
            align: "center", width: 235, fixed: 'right',
            scopedSlots: { customRender: 'action' },
          }
        ],
        url: {
          list: "/api/erp-v2/orders/sale-order/list",
          delete: "/api/erp-v2/orders/sale-order/delete",
          deleteBatch: "/api/erp-v2/orders/sale-order/deleteBatch",
          forceCloseBatch: "/api/erp-v2/orders/sale-order/forceCloseBatch",
          batchSetStatusUrl: "/api/erp-v2/orders/sale-order/audit"
        }
      }
    },
    created() {
      if (!Vue.ls.get('XSDD_UI_V2')) {
        Vue.ls.remove(this.prefixNo)
        Vue.ls.set('XSDD_UI_V2', 1)
        this.initColumnsSetting()
      }
      this.initSystemConfig()
      this.initCustomer()
      this.initSalesman()
      this.initUser()
      this.initAccount()
      this.getSystemConfig()
      this.initQuickBtn()
      this.getDepotByCurrentUser()
    },
    computed: {
    },
    methods: {
      getSystemConfig() {
        let statusIndex = 0
        for(let i=0; i<this.columns.length; i++){
          if(this.columns[i].dataIndex === 'purchaseStatus') {
            statusIndex = i
          }
        }
        getCurrentSystemConfig().then((res) => {
          if(res.code === 200 && res.data){
            let purchaseBySaleFlag = res.data.purchaseBySaleFlag
            if(purchaseBySaleFlag === "0") {
              if(statusIndex>0) {
                //移除采购进度列
                this.columns.splice(statusIndex, 1)
              }
            } else {
              if(statusIndex===0) {
                let purchaseStatusObj = { title: '采购进度', dataIndex: 'purchaseStatus', width: 70, align: "center",
                  scopedSlots: { customRender: 'customRenderPurchaseStatus' }
                }
                //添加采购进度列
                this.columns.splice(statusIndex-1, 0, purchaseStatusObj)
              }
            }
          } else {
            if(statusIndex>0) {
              //移除采购进度列
              this.columns.splice(statusIndex, 1)
            }
          }
        })
      },
      searchQuery() {
        this.loadData(1)
        this.getSystemConfig()
      },
      handleAuditAndTransferOut(record) {
        if (!record || !record.id) return
        this.$auditDecision({
          title: `销售订单审核 — ${record.number || ''}`,
          passHint: '审核通过后将自动打开销售出库单。',
          onConfirm: ({ status, auditRemark }) => postAction(this.url.batchSetStatusUrl, { status, ids: String(record.id), auditRemark }),
          onSuccess: ({ status }) => {
            this.loadData()
            if (status === '4') {
              this.$message.success('已标记为审核不通过')
            } else {
              this.$message.success('销售订单已审核，正在打开销售出库单')
              this.handleRowTransferOut(record)
            }
          }
        })
      },
      handleRowForceClose(record) {
        if (!record || !record.id) return
        postAction(this.url.forceCloseBatch, { ids: String(record.id) }).then((res) => {
          if (res && res.code === 200) {
            this.$message.success('强制结单成功')
            this.loadData()
          } else {
            this.$message.warning((res && res.data && res.data.message) || (res && res.data) || '强制结单失败')
          }
        })
      },
      goLinkedSaleOut(record) {
        if (!record || !record.number) return
        this.$router.push({ path: '/bill/sale_out', query: { linkNumber: record.number } })
      },
      handleRowTransferOut(record) {
        if (!record || !record.id) return
        getAction('/api/erp-v2/orders/sale-order/items', { headerId: record.id, mpList: '', linkType: 'basic' }).then((res) => {
          if (res && res.code === 200) {
            const deposit = Number(record.changeAmount || 0) - Number(record.finishDeposit || 0)
            const transferParam = {
              list: res.data.rows,
              number: record.number,
              organId: record.organId,
              discount: record.discount || 0,
              deposit: deposit,
              remark: record.remark,
              accountId: record.accountId,
              salesMan: record.salesMan
            }
            this.$refs.transferModalForm.action = 'add'
            this.$refs.transferModalForm.transferParam = transferParam
            this.$refs.transferModalForm.defaultDepotId = this.defaultDepotId
            this.$refs.transferModalForm.materialPriceTaxFlag = this.materialPriceTaxFlag
            this.$refs.transferModalForm.add()
            this.$refs.transferModalForm.title = '转销售出库'
          } else {
            this.$message.warning((res && res.data && res.data.message) || '获取订单明细失败')
          }
        })
      },
    }
  }
</script>
<style scoped>
  @import '~@assets/less/common.less'
</style>