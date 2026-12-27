<template>
  <a-row :gutter="24">
    <a-col :md="24">
      <a-card :style="cardStyle" :bordered="false">
        <!-- 查询区域 -->
        <div class="table-page-search-wrapper">
          <a-form layout="inline" @keyup.enter.native="searchQuery">
            <a-row :gutter="24">
              <a-col :md="6" :sm="24">
                <a-form-item label="入库单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入入库单号" v-model="queryParam.number"></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item label="入库类型" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-select placeholder="请选择入库类型" v-model="queryParam.subType" @change="searchQuery">
                    <a-select-option value="">全部</a-select-option>
                    <a-select-option value="采购">采购入库</a-select-option>
                    <a-select-option value="其它">成品/其它入库</a-select-option>
                    <a-select-option value="销售退货">销售退货入库</a-select-option>
                  </a-select>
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
                  <a-form-item label="关联单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入关联单号" v-model="queryParam.linkNumber"></a-input>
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
                  <a-form-item label="备注" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入备注" v-model="queryParam.remark"></a-input>
                  </a-form-item>
                </a-col>
              </a-row>
            </template>
          </a-form>
        </div>
        <!-- 操作按钮区域 -->
        <div class="table-operator" style="margin-top: 5px">
          <a-button v-if="btnEnableList.indexOf(1)>-1" @click="myHandleAdd" type="primary" icon="plus">手工新增入库</a-button>
          <a-button v-if="inOutManageFlag && btnEnableList.indexOf(1)>-1" @click="handleWaitBill" icon="link">待入库({{waitTotal}})</a-button>
          <a-button v-if="isShowExcel && btnEnableList.indexOf(3)>-1" icon="download" @click="handleExport">导出</a-button>
          <a-popover trigger="click" placement="right">
            <template slot="content">
              <a-checkbox-group @change="onColChange" v-model="settingDataIndex" :defaultValue="settingDataIndex">
                <a-row style="width: 500px">
                  <template v-for="(item,index) in defColumns">
                    <a-col :span="8" :key="index">
                      <a-checkbox :value="item.dataIndex">
                        <j-ellipsis :value="item.title" :length="10"></j-ellipsis>
                      </a-checkbox>
                    </a-col>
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
          <a-tooltip placement="left" title="汇总展示仓库所有入库记录（采购入库、成品/完工/退料入库、销售退货入库），同时支持手工新增成品/其它入库。" slot="action">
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
              <a @click="openRowDetail(record)">查看</a>
              <template v-if="record.subType === '其它'">
                <template v-if="(record.status === '0' || record.status === '4') && checkFlag && btnEnableList.indexOf(2)>-1">
                  <a-divider type="vertical" />
                  <a @click="myHandleRowAudit(record)">审核</a>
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
                  <a-popconfirm title="确定失效该入库单吗?" @confirm="() => myHandleDelete(record)">
                    <a style="color:#ff4d4f;">失效</a>
                  </a-popconfirm>
                </template>
              </template>
            </span>
            <template slot="customRenderSubType" slot-scope="text">
              <a-tag v-if="text === '采购'" color="blue">采购入库</a-tag>
              <a-tag v-else-if="text === '销售退货'" color="orange">销售退货</a-tag>
              <a-tag v-else color="cyan">成品/其它入库</a-tag>
            </template>
            <template slot="customRenderDepot" slot-scope="text, record">
              <div style="line-height: 1.4;">
                <div>{{ text || '-' }}</div>
                <div v-if="record.shelfPositions" style="margin-top: 2px;">
                  <a-tag
                    v-for="pos in String(record.shelfPositions).split(',').filter(Boolean)"
                    :key="pos"
                    color="blue"
                    style="margin: 1px 2px 1px 0; font-family: Consolas, monospace; font-size: 11px;"
                  >{{ pos }}</a-tag>
                </div>
              </div>
            </template>
            <template slot="customRenderStatus" slot-scope="status, record">
              <a-tag v-if="status == '0'" color="red">未审核</a-tag>
              <a-tag v-if="status == '1'" color="green">已审核</a-tag>
              <a-tooltip v-if="status == '4'" :title="record.auditRemark || '审核不通过'">
                <a-tag color="volcano">审核不通过</a-tag>
              </a-tooltip>
              <a-tag v-if="status == '9'" color="orange">审核中</a-tag>
            </template>
          </a-table>
        </div>
        <!-- table区域-end -->
        <!-- 表单区域 -->
        <other-in-modal ref="modalForm" @ok="modalFormOk" @close="modalFormClose"></other-in-modal>
        <bill-detail ref="modalDetail" @ok="modalFormOk" @close="modalFormClose"></bill-detail>
        <bill-excel-iframe ref="billExcelIframe" @ok="modalFormOk" @close="modalFormClose"></bill-excel-iframe>
        <batch-wait-bill-list ref="batchWaitBill" @ok="modalFormOk" @close="waitModalFormClose"></batch-wait-bill-list>
      </a-card>
    </a-col>
  </a-row>
</template>
<!--power by ji shenghua-->
<script>
  import Vue from 'vue'
  import OtherInModal from './modules/OtherInModal'
  import BillDetail from './dialog/BillDetail'
  import BillExcelIframe from '@/components/tools/BillExcelIframe'
  import BatchWaitBillList from './dialog/BatchWaitBillList'
  import { JeecgListMixin } from '@/mixins/JeecgListMixin'
  import { BillListMixin } from './mixins/BillListMixin'
  import JEllipsis from '@/components/jeecg/JEllipsis'
  import JDate from '@/components/jeecg/JDate'
  import { deleteAction } from '@/api/manage'
  export default {
    name: "OtherInList",
    mixins:[JeecgListMixin,BillListMixin],
    components: {
      OtherInModal,
      BillDetail,
      BillExcelIframe,
      BatchWaitBillList,
      JEllipsis,
      JDate,
      VNodes: {
        functional: true,
        render: (h, ctx) => ctx.props.vnodes,
      }
    },
    data () {
      return {
        // 查询条件（默认查全部类型入库单）
        queryParam: {
          number: "",
          materialParam: "",
          type: "入库",
          subType: "",
          depotId: undefined,
          creator: undefined,
          linkNumber: "",
          status: undefined,
          dateField: 'createTime',
          remark: ""
        },
        prefixNo: 'QTRK',
        urlPath: '/bill/other_in',
        inOutManageFlag: false,
        labelCol: {
          span: 5
        },
        wrapperCol: {
          span: 18,
          offset: 1
        },
        // 默认索引
        defDataIndex:['number','subType','status','depotName','materialsList','materialCount','linkNumber','userName','createTimeStr','action'],
        // 默认列
        defColumns: [
          { title: '入库单号', dataIndex: 'number', width: 170 },
          { title: '入库类型', dataIndex: 'subType', width: 115, align: 'center',
            scopedSlots: { customRender: 'customRenderSubType' }
          },
          { title: '状态', dataIndex: 'status', width: 85, align: 'center',
            scopedSlots: { customRender: 'customRenderStatus' }
          },
          { title: '仓库 / 货架', dataIndex: 'depotName', width: 150,
            scopedSlots: { customRender: 'customRenderDepot' }
          },
          { title: '商品信息', dataIndex: 'materialsList', width: 220, ellipsis: true },
          { title: '数量', dataIndex: 'materialCount', width: 80, align: 'right',
            customRender: (text) => (text != null && text !== '' ? Math.round(Number(text)) : 0)
          },
          { title: '关联单号', dataIndex: 'linkNumber', width: 165, ellipsis: true },
          { title: '操作员', dataIndex: 'userName', width: 85, ellipsis: true },
          { title: '创建时间', dataIndex: 'createTimeStr', width: 155 },
          { title: '金额合计', dataIndex: 'totalPrice', width: 90 },
          { title: '备注', dataIndex: 'remark', width: 200, ellipsis: true },
          {
            title: '操作',
            dataIndex: 'action',
            align: 'center', width: 185, fixed: 'right',
            scopedSlots: { customRender: 'action' },
          }
        ],
        url: {
          list: "/depotHead/list",
          delete: "/depotHead/delete",
          deleteBatch: "/depotHead/deleteBatch",
          batchSetStatusUrl: "/depotHead/batchSetStatus"
        }
      }
    },
    created() {
      if (!Vue.ls.get('QTRK_UI_V2')) {
        Vue.ls.remove(this.prefixNo)
        Vue.ls.set('QTRK_UI_V2', 1)
        this.initColumnsSetting()
      }
      this.initSystemConfig()
      this.getDepotData()
      this.initUser()
      this.initWaitBillCount('入库', '采购,销售退货', '1,3')
    },
    methods: {
      openRowDetail (record) {
        const st = (record && record.subType) || '其它'
        if (st === '采购') {
          this.myHandleDetail(record, '采购入库', 'CGRK')
        } else if (st === '销售退货') {
          this.myHandleDetail(record, '销售退货入库', 'XSTH')
        } else {
          this.myHandleDetail(record, '其它入库', this.prefixNo)
        }
      },
      searchQuery() {
        this.loadData(1)
        if(this.inOutManageFlag) {
          this.initWaitBillCount('入库', '采购,销售退货', '1,3')
        }
      },
      searchReset() {
        this.queryParam = {
          number: "",
          materialParam: "",
          type: "入库",
          subType: "",
          depotId: undefined,
          creator: undefined,
          linkNumber: "",
          status: undefined,
          dateField: 'createTime',
          remark: ""
        }
        this.loadData(1)
        if(this.inOutManageFlag) {
          this.initWaitBillCount('入库', '采购,销售退货', '1,3')
        }
      },
      myHandleDelete(record) {
        let that = this
        if(record.status === '0') {
          deleteAction(that.url.delete, {id: record.id}).then((res) => {
            if(res.code === 200){
              that.loadData(1)
              if(that.inOutManageFlag) {
                that.initWaitBillCount('入库', '采购,销售退货', '1,3')
              }
            } else {
              that.$message.warning(res.data.message);
            }
          })
        } else {
          this.$message.warning("抱歉，只有未审核的单据才能失效！")
        }
      },
      handleWaitBill() {
        this.$refs.batchWaitBill.show('入库', '采购,销售退货', "1,3")
        this.$refs.batchWaitBill.title = "批量选择采购入库或销售退货"
      },
      waitModalFormClose() {
        this.loadData()
        this.initWaitBillCount('入库', '采购,销售退货', '1,3')
      },
    }
  }
</script>
<style scoped>
  @import '~@assets/less/common.less'
</style>
