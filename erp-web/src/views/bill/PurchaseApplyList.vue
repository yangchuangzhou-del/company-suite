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
                <a-form-item label="请购单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入请购单号" v-model="queryParam.number"></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item label="采购商品" :labelCol="labelCol" :wrapperCol="wrapperCol">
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
                      <a-select-option value="0">未转采购</a-select-option>
                      <a-select-option value="1">部分转采购</a-select-option>
                      <a-select-option value="2">已转采购</a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="有效状态" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择有效状态" v-model="queryParam.isValid" @change="searchQuery">
                      <a-select-option value="0">有效</a-select-option>
                      <a-select-option value="1">已失效</a-select-option>
                      <a-select-option value="all">全部</a-select-option>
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
          <a-tooltip placement="left" title="请购单审核通过后将自动按每条物料生成独立采购订单（不合并）。" slot="action">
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
              <a @click="myHandleDetail(record, '请购单', prefixNo)">查看</a>
              <template v-if="btnEnableList.indexOf(1)>-1 && record.execStatus == 1 && record.deleteFlag !== '1'">
                <a-divider type="vertical" />
                <a-popconfirm title="确定将该部分转采购的请购单强制结单吗?" @confirm="() => handleRowForceClose(record)">
                  <a style="color: #fa8c16;">强制结单</a>
                </a-popconfirm>
              </template>
              <a-divider v-if="btnEnableList.indexOf(1)>-1" type="vertical" />
              <a v-if="btnEnableList.indexOf(1)>-1" @click="myHandleEdit(record)">编辑</a>
              <a-divider v-if="btnEnableList.indexOf(1)>-1" type="vertical" />
              <a v-if="btnEnableList.indexOf(1)>-1" @click="myHandleCopyAdd(record)">复制</a>
              <a-divider v-if="btnEnableList.indexOf(1)>-1 && record.status === '0' && record.deleteFlag !== '1'" type="vertical" />
              <a-popconfirm v-if="btnEnableList.indexOf(1)>-1 && record.status === '0' && record.deleteFlag !== '1'" title="确定将该请购单置为失效吗?" @confirm="() => myHandleDelete(record)">
                <a style="color: #ff4d4f;">失效</a>
              </a-popconfirm>
            </span>
            <template slot="customRenderStatus" slot-scope="status, record">
              <div style="display: flex; flex-direction: column; align-items: center; gap: 4px;">
                <div>
                  <a-tag v-if="status == '0'" color="red" style="margin-right: 0;">未审核</a-tag>
                  <a-tag v-else-if="status == '1'" color="green" style="margin-right: 0;">已审核</a-tag>
                  <a-tooltip v-else-if="status == '4'" :title="record.auditRemark || '审核不通过'">
                    <a-tag color="volcano" style="margin-right: 0;">审核不通过</a-tag>
                  </a-tooltip>
                  <a-tag v-else-if="status == '9'" color="orange" style="margin-right: 0;">审核中</a-tag>
                </div>
                <div>
                  <a-tag v-if="record.execStatus == 2" color="cyan" style="margin-right: 0;">已转采购</a-tag>
                  <a-tag v-else-if="record.execStatus == 1" color="blue" style="margin-right: 0;">部分转采购</a-tag>
                  <a-tag v-else color="orange" style="margin-right: 0;">未转采购</a-tag>
                </div>
              </div>
            </template>
            <template slot="customRenderValid" slot-scope="text, record">
              <a-tag v-if="record.deleteFlag === '1'" color="red">已失效</a-tag>
              <a-tag v-else color="green">有效</a-tag>
            </template>
          </a-table>
        </div>
        <!-- table区域-end -->
        <!-- 表单区域 -->
        <purchase-apply-modal ref="modalForm" @ok="modalFormOk" @close="modalFormClose"></purchase-apply-modal>
        <bill-detail ref="modalDetail" @ok="modalFormOk" @close="modalFormClose"></bill-detail>
        <bill-excel-iframe ref="billExcelIframe" @ok="modalFormOk" @close="modalFormClose"></bill-excel-iframe>
      </a-card>
    </a-col>
  </a-row>
</template>
<!-- by  ji  sheng  hua-->
<script>
  import Vue from 'vue'
  import { postAction } from '@/api/manage'
  import PurchaseApplyModal from './modules/PurchaseApplyModal'
  import BillDetail from './dialog/BillDetail'
  import BillExcelIframe from '@/components/tools/BillExcelIframe'
  import { JeecgListMixin } from '@/mixins/JeecgListMixin'
  import { BillListMixin } from './mixins/BillListMixin'
  import JEllipsis from '@/components/jeecg/JEllipsis'
  import JDate from '@/components/jeecg/JDate'
  export default {
    name: "PurchaseApplyList",
    mixins:[JeecgListMixin,BillListMixin],
    components: {
      PurchaseApplyModal,
      BillDetail,
      BillExcelIframe,
      JEllipsis,
      JDate
    },
    data () {
      return {
        // 查询条件
        queryParam: {
          number: "",
          materialParam: "",
          type: "其它",
          subType: "请购单",
          creator: undefined,
          status: undefined,
          execStatus: undefined,
          isValid: '0',
          dateField: 'createTime',
          remark: ""
        },
        prefixNo: 'QGD',
        urlPath: '/bill/purchase_apply',
        labelCol: {
          span: 5
        },
        wrapperCol: {
          span: 18,
          offset: 1
        },
        // 默认索引（按关键业务信息排序，默认不勾选备注与失效状态，操作列固定在最右侧）
        defDataIndex:['number','status','materialsList','materialCount','totalPrice','userName','createTimeStr','updateTimeStr','action'],
        // 默认列
        defColumns: [
          { title: '请购单号', dataIndex: 'number',width:170},
          { title: '审核/执行状态', dataIndex: 'status', width: 115, align: "center",
            scopedSlots: { customRender: 'customRenderStatus' }
          },
          { title: '采购商品', dataIndex: 'materialsList',width:300, ellipsis:true},
          { title: '数量', dataIndex: 'materialCount',width:80,
            customRender: function (text) {
              return text != null && text !== '' ? Math.round(Number(text)) : 0
            }
          },
          { title: '金额合计', dataIndex: 'totalPrice', width: 95 },
          { title: '操作员', dataIndex: 'userName',width:110, ellipsis:true},
          { title: '创建时间', dataIndex: 'createTimeStr',width:155},
          { title: '更新时间', dataIndex: 'updateTimeStr',width:155},
          { title: '备注', dataIndex: 'remark',width:200, ellipsis:true},
          { title: '失效状态', dataIndex: 'deleteFlag', width: 85, align: "center",
            scopedSlots: { customRender: 'customRenderValid' }
          },
          {
            title: '操作',
            dataIndex: 'action',
            align:"center", width: 210, fixed: 'right',
            scopedSlots: { customRender: 'action' },
          }
        ],
        url: {
          list: "/api/erp-v2/orders/purchase-apply/list",
          delete: "/api/erp-v2/orders/purchase-apply/delete",
          deleteBatch: "/api/erp-v2/orders/purchase-apply/deleteBatch",
          forceCloseBatch: "/api/erp-v2/orders/purchase-apply/forceCloseBatch"
        }
      }
    },
    created() {
      if (!Vue.ls.get('QGD_UI_V6')) {
        Vue.ls.remove(this.prefixNo)
        Vue.ls.set('QGD_UI_V6', 1)
        this.initColumnsSetting()
      }
      this.applyRouteQuery(true)
      this.initSystemConfig()
      this.initUser()
      this.initQuickBtn()
      this.getDepotByCurrentUser()
    },
    activated() {
      this.applyRouteQuery(true)
    },
    watch: {
      '$route.query.number'(val) {
        if (val) {
          this.queryParam.number = String(val)
          this.loadData(1)
        }
      }
    },
    computed: {
    },
    methods: {
      applyRouteQuery (shouldReload = false) {
        const qNum = this.$route && this.$route.query && this.$route.query.number
        if (qNum) {
          this.queryParam.number = String(qNum)
          if (shouldReload) {
            this.$nextTick(() => {
              this.loadData(1)
            })
          }
        }
      },
      handleRowForceClose (record) {
        postAction(this.url.forceCloseBatch, { ids: String(record.id) }).then(res => {
          if (res && res.code === 200) {
            this.$message.success('已强制结单')
            this.loadData()
          } else {
            this.$message.warning((res && res.data && res.data.message) || '强制结单失败')
          }
        }).catch(() => this.$message.error('强制结单异常'))
      }
    }
  }
</script>
<style scoped>
  @import '~@assets/less/common.less'
</style>