<template>
  <a-row :gutter="24">
    <a-col :md="24">
      <a-card :style="cardStyle" :bordered="false">
        <!-- 查询区域 -->
        <div class="table-page-search-wrapper">
          <!-- 搜索区域 -->
          <a-form layout="inline" @keyup.enter.native="searchQuery">
            <a-row :gutter="16">
              <a-col :xl="6" :lg="8" :md="12" :sm="24">
                <a-form-item label="采购单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入采购单号" v-model="queryParam.number" style="width: 100%;"></a-input>
                </a-form-item>
              </a-col>
              <a-col :xl="6" :lg="8" :md="12" :sm="24">
                <a-form-item label="关联请购单" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入关联请购单" v-model="queryParam.linkApply" style="width: 100%;"></a-input>
                </a-form-item>
              </a-col>
              <a-col :xl="6" :lg="8" :md="12" :sm="24">
                <a-form-item label="供应商" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-select placeholder="请选择供应商" showSearch allow-clear optionFilterProp="children" v-model="queryParam.organId" @search="handleSearchSupplier" @change="searchQuery" style="width: 100%;">
                    <div slot="dropdownRender" slot-scope="menu">
                      <v-nodes :vnodes="menu" />
                      <a-divider style="margin: 4px 0;" />
                      <div class="dropdown-btn" @mousedown="e => e.preventDefault()" @click="initSupplier(0)"><a-icon type="reload" /> 刷新列表</div>
                    </div>
                    <a-select-option v-for="(item,index) in supList" :key="index" :value="item.id">
                      {{ item.supplier }}
                    </a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
              <a-col :xl="6" :lg="24" :md="12" :sm="24">
                <span style="float: left;overflow: hidden;" class="table-page-search-submitButtons">
                  <a-button type="primary" @click="searchQuery">查询</a-button>
                  <a-button style="margin-left: 8px" @click="searchReset">重置</a-button>
                  <a @click="handleToggleSearch" style="margin-left: 8px">
                    {{ toggleSearchStatus ? '收起' : '展开' }}
                    <a-icon :type="toggleSearchStatus ? 'up' : 'down'"/>
                  </a>
                </span>
              </a-col>
            </a-row>
            <template v-if="toggleSearchStatus">
              <a-row :gutter="16">
                <a-col :xl="6" :lg="8" :md="12" :sm="24">
                  <a-form-item label="采购商品" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="条码、名称、规格、型号等" v-model="queryParam.materialParam" style="width: 100%;"></a-input>
                  </a-form-item>
                </a-col>
                <a-col :xl="6" :lg="8" :md="12" :sm="24">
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
                <a-col :xl="6" :lg="8" :md="12" :sm="24">
                  <a-form-item label="操作员" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择操作员" showSearch allow-clear optionFilterProp="children" v-model="queryParam.creator" style="width: 100%;">
                      <a-select-option v-for="(item,index) in userList" :key="index" :value="item.id">
                        {{ item.userName }}
                      </a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24" v-if="purchaseBySaleFlag">
                  <a-form-item label="关联订单" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入关联订单" v-model="queryParam.linkNumber"></a-input>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="结算账户" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择结算账户" showSearch allow-clear optionFilterProp="children" v-model="queryParam.accountId">
                      <a-select-option v-for="(item,index) in accountList" :key="index" :value="item.id">
                        {{ item.name }}
                      </a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="审核状态" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择审核状态" allow-clear v-model="queryParam.status">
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
                      <a-select-option value="0">待采购</a-select-option>
                      <a-select-option value="1">采购中</a-select-option>
                      <a-select-option value="3">已发货</a-select-option>
                      <a-select-option value="4">部分入库</a-select-option>
                      <a-select-option value="2">已入库</a-select-option>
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
          <a-button
            v-if="checkFlag && btnEnableList.indexOf(2)>-1"
            type="primary"
            ghost
            icon="check"
            :disabled="selectedUnauditIds.length === 0"
            @click="handleBatchAudit">
            批量审核并转采购入库{{ selectedUnauditIds.length ? ' (' + selectedUnauditIds.length + ')' : '' }}
          </a-button>
          <a-button
            icon="car"
            :disabled="selectedAuditedIds.length === 0"
            @click="openBatchExecModal">
            批量采购/物流{{ selectedAuditedIds.length ? ' (' + selectedAuditedIds.length + ')' : '' }}
          </a-button>
          <a-button
            icon="printer"
            @click="openPoPrintModal">
            生成采购订单(PDF/打印)
          </a-button>
          <a-button v-if="isShowExcel && btnEnableList.indexOf(3)>-1" icon="download" @click="handleExport">导出</a-button>
          <a-popover trigger="click" placement="right">
            <template slot="content">
              <a-checkbox-group @change="onColChange" v-model="settingDataIndex" :defaultValue="settingDataIndex">
                <a-row style="width: 500px">
                  <template v-for="(item,index) in defColumns">
                    <template>
                      <a-col :span="8" v-if="purchaseBySaleFlag">
                        <a-checkbox :value="item.dataIndex">
                          <j-ellipsis :value="item.title" :length="10"></j-ellipsis>
                        </a-checkbox>
                      </a-col>
                      <a-col :span="8" v-if="!purchaseBySaleFlag && item.dataIndex!=='linkNumber'">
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
          <a-tooltip placement="left" title="采购订单审核通过后将自动生成待收货采购入库单。" slot="action">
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
            :rowSelection="{ selectedRowKeys: selectedRowKeys, onChange: onSelectChange, getCheckboxProps: getAuditCheckboxProps }"
            @change="handleTableChange">
            <span slot="action" slot-scope="text, record" style="white-space: nowrap;">
              <a @click="myHandleDetail(record, '采购订单', prefixNo)">查看</a>
              <template v-if="checkFlag && btnEnableList.indexOf(2)>-1 && (record.status === '0' || record.status === '4') && record.deleteFlag !== '1'">
                <a-divider type="vertical" />
                <a style="color: #1890ff; font-weight: 500;" @click="handleRowAudit(record)">审核并转采购入库</a>
              </template>
              <template v-if="record.status == '1' && record.deleteFlag !== '1'">
                <a-divider type="vertical" />
                <a style="color: #1890ff; font-weight: 500;" @click="openExecModal(record)">采购/物流</a>
              </template>
              <a-divider v-if="btnEnableList.indexOf(1)>-1" type="vertical" />
              <a v-if="btnEnableList.indexOf(1)>-1" @click="myHandleEdit(record)">编辑</a>
              <a-divider v-if="btnEnableList.indexOf(1)>-1" type="vertical" />
              <a v-if="btnEnableList.indexOf(1)>-1" @click="myHandleCopyAdd(record)">复制</a>
              <a-divider v-if="btnEnableList.indexOf(1)>-1 && record.status === '0' && record.deleteFlag !== '1'" type="vertical" />
              <a-popconfirm v-if="btnEnableList.indexOf(1)>-1 && record.status === '0' && record.deleteFlag !== '1'" title="确定将该采购订单置为失效吗?" @confirm="() => myHandleDelete(record)">
                <a style="color: #ff4d4f;">失效</a>
              </a-popconfirm>
            </span>
            <template slot="customRenderNumber" slot-scope="text, record">
              <div style="line-height: 1.4;">
                <div style="font-weight: 500; color: #262626;">{{ record.linkNumber ? text + '[转]' : text }}</div>
                <div v-if="record.linkApply" style="font-size: 12px; color: #8c8c8c;">请购: {{ record.linkApply }}</div>
              </div>
            </template>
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
                  <a-tag v-if="record.execStatus == 2" color="cyan" style="margin-right: 0;">已入库</a-tag>
                  <a-tag v-else-if="record.execStatus == 4" color="geekblue" style="margin-right: 0;">部分入库</a-tag>
                  <a-tag v-else-if="record.execStatus == 3" color="purple" style="margin-right: 0;">已发货</a-tag>
                  <a-tag v-else-if="record.execStatus == 1" color="blue" style="margin-right: 0;">采购中</a-tag>
                  <a-tag v-else color="orange" style="margin-right: 0;">待采购</a-tag>
                </div>
              </div>
            </template>
            <template slot="customRenderChannel" slot-scope="text, record">
              <span v-if="record.purchaseChannel === 'SUPPLIER'">
                <a-tag color="blue">供应商直采</a-tag>
                <span v-if="record.organName">{{ record.organName }}</span>
              </span>
              <span v-else-if="record.purchaseChannel === 'ECOMMERCE'">
                <a-tag color="orange">电商平台</a-tag>
                <span v-if="record.purchasePlatform">{{ record.purchasePlatform }}</span>
              </span>
              <span v-else style="color: #8c8c8c;">-</span>
            </template>
            <template slot="customRenderTracking" slot-scope="text, record">
              <span v-if="record.deliveryMethod === 'SELF_DELIVERY'">
                <a-tag color="green">供应商送货上门</a-tag>
              </span>
              <span v-else-if="record.trackingNo">
                <span v-if="record.expressCompany" style="color: #666; margin-right: 4px;">[{{ record.expressCompany }}]</span>
                {{ record.trackingNo }}
              </span>
              <span v-else style="color: #8c8c8c;">-</span>
            </template>
            <template slot="customRenderValid" slot-scope="text, record">
              <a-tag v-if="record.deleteFlag === '1'" color="red">已失效</a-tag>
              <a-tag v-else color="green">有效</a-tag>
            </template>
          </a-table>
        </div>
        <!-- table区域-end -->
        <!-- 表单区域 -->
        <purchase-order-modal ref="modalForm" @ok="modalFormOk" @close="modalFormClose"></purchase-order-modal>
        <bill-detail ref="modalDetail" @ok="modalFormOk" @close="modalFormClose"></bill-detail>
        <bill-excel-iframe ref="billExcelIframe" @ok="modalFormOk" @close="modalFormClose"></bill-excel-iframe>
        <!-- 登记采购途径与物流信息弹窗（支持单条与批量） -->
        <a-modal
          :title="execBatchIds.length > 0 ? ('批量登记采购与物流信息 — 共 ' + execBatchIds.length + ' 条') : ('登记采购与物流信息 — ' + (execForm.number || ''))"
          :visible="execModalVisible"
          :confirmLoading="execSaving"
          :zIndex="1000"
          @ok="savePurchaseExec"
          @cancel="execModalVisible = false"
          okText="保存并更新执行状态"
          cancelText="取消"
          :width="560">
          <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 16 }">
            <a-form-item label="购买途径" :required="true">
              <a-radio-group v-model="execForm.purchaseChannel">
                <a-radio-button value="SUPPLIER">供应商直采</a-radio-button>
                <a-radio-button value="ECOMMERCE">电商平台采购</a-radio-button>
              </a-radio-group>
            </a-form-item>

            <!-- Tab 1: 供应商直采 -->
            <template v-if="execForm.purchaseChannel === 'SUPPLIER'">
              <a-form-item label="供应商" :required="true">
                <a-select
                  placeholder="请搜索并选择供应商"
                  showSearch
                  allow-clear
                  optionFilterProp="children"
                  v-model="execForm.organId"
                  @search="handleSearchSupplier"
                  style="width: 100%;">
                  <div slot="dropdownRender" slot-scope="menu">
                    <v-nodes :vnodes="menu" />
                    <a-divider style="margin: 4px 0;" />
                    <div class="dropdown-btn" @mousedown="e => e.preventDefault()" @click="openAddSupplier"><a-icon type="plus" /> 新增供应商</div>
                    <div class="dropdown-btn" @mousedown="e => e.preventDefault()" @click="initSupplier(0)"><a-icon type="reload" /> 刷新列表</div>
                  </div>
                  <a-select-option v-for="(item,index) in supList" :key="index" :value="item.id">
                    {{ item.supplier }}
                  </a-select-option>
                </a-select>
              </a-form-item>
              <a-form-item label="合同/单号">
                <a-input v-model="execForm.externalOrderNo" placeholder="供应商合同号或报价单号（选填）" />
              </a-form-item>
              <a-form-item label="配送方式" :required="true">
                <a-radio-group v-model="execForm.deliveryMethod">
                  <a-radio-button value="EXPRESS">快递物流</a-radio-button>
                  <a-radio-button value="SELF_DELIVERY">供应商送货上门</a-radio-button>
                </a-radio-group>
              </a-form-item>
              <template v-if="execForm.deliveryMethod === 'EXPRESS'">
                <a-form-item label="物流/快递公司">
                  <a-select
                    placeholder="请选择或搜索物流/快递公司（选填）"
                    showSearch
                    allow-clear
                    optionFilterProp="children"
                    v-model="execForm.expressCompany"
                    @search="v => expressSearchText = (v || '').trim()"
                    @blur="() => {}"
                    style="width: 100%;">
                    <div slot="dropdownRender" slot-scope="menu">
                      <v-nodes :vnodes="menu" />
                      <a-divider style="margin: 4px 0;" />
                      <div
                        v-if="expressSearchText && expressCompanyOptions.indexOf(expressSearchText) === -1"
                        class="dropdown-btn"
                        @mousedown="e => e.preventDefault()"
                        @click="addDictOption('express_company_list', expressSearchText)">
                        <a-icon type="plus" /> 添加「{{ expressSearchText }}」并选中
                      </div>
                      <div class="dropdown-btn" @mousedown="e => e.preventDefault()" @click="openQuickAddDict('express_company_list')">
                        <a-icon type="plus-circle" /> 手动新增快递公司
                      </div>
                    </div>
                    <a-select-option v-for="opt in expressCompanyOptions" :key="opt" :value="opt">{{ opt }}</a-select-option>
                  </a-select>
                </a-form-item>
                <a-form-item label="快递单号">
                  <a-input v-model="execForm.trackingNo" placeholder="填写快递单号后自动推进为已发货（在途）" />
                </a-form-item>
              </template>
              <a-alert
                v-else
                type="success"
                show-icon
                style="margin: 0 24px 8px 42px;"
                message="供应商直接送货上门，无需填写快递单号；保存后自动推进为「已发货（送货中）」" />
            </template>

            <!-- Tab 2: 电商平台采购 -->
            <template v-else>
              <a-form-item label="采购平台" :required="true">
                <a-select
                  placeholder="请选择或搜索采购平台"
                  showSearch
                  allow-clear
                  optionFilterProp="children"
                  v-model="execForm.purchasePlatform"
                  @search="v => platformSearchText = (v || '').trim()"
                  style="width: 100%;">
                  <div slot="dropdownRender" slot-scope="menu">
                    <v-nodes :vnodes="menu" />
                    <a-divider style="margin: 4px 0;" />
                    <div
                      v-if="platformSearchText && purchasePlatformOptions.indexOf(platformSearchText) === -1"
                      class="dropdown-btn"
                      @mousedown="e => e.preventDefault()"
                      @click="addDictOption('purchase_platform_list', platformSearchText)">
                      <a-icon type="plus" /> 添加「{{ platformSearchText }}」并选中
                    </div>
                    <div class="dropdown-btn" @mousedown="e => e.preventDefault()" @click="openQuickAddDict('purchase_platform_list')">
                      <a-icon type="plus-circle" /> 手动新增采购平台
                    </div>
                  </div>
                  <a-select-option v-for="opt in purchasePlatformOptions" :key="opt" :value="opt">{{ opt }}</a-select-option>
                </a-select>
              </a-form-item>
              <a-form-item label="外部采购订单号">
                <a-input v-model="execForm.externalOrderNo" placeholder="填写电商平台订单号（选填，保存后推进为采购中）" />
              </a-form-item>
              <a-form-item label="物流/快递公司">
                <a-select
                  placeholder="请选择或搜索物流/快递公司（选填）"
                  showSearch
                  allow-clear
                  optionFilterProp="children"
                  v-model="execForm.expressCompany"
                  @search="v => expressSearchText = (v || '').trim()"
                  style="width: 100%;">
                  <div slot="dropdownRender" slot-scope="menu">
                    <v-nodes :vnodes="menu" />
                    <a-divider style="margin: 4px 0;" />
                    <div
                      v-if="expressSearchText && expressCompanyOptions.indexOf(expressSearchText) === -1"
                      class="dropdown-btn"
                      @mousedown="e => e.preventDefault()"
                      @click="addDictOption('express_company_list', expressSearchText)">
                      <a-icon type="plus" /> 添加「{{ expressSearchText }}」并选中
                    </div>
                    <div class="dropdown-btn" @mousedown="e => e.preventDefault()" @click="openQuickAddDict('express_company_list')">
                      <a-icon type="plus-circle" /> 手动新增快递公司
                    </div>
                  </div>
                  <a-select-option v-for="opt in expressCompanyOptions" :key="opt" :value="opt">{{ opt }}</a-select-option>
                </a-select>
              </a-form-item>
              <a-form-item label="快递单号">
                <a-input v-model="execForm.trackingNo" placeholder="填写快递单号后自动推进为已发货（在途）" />
              </a-form-item>
            </template>
          </a-form>
        </a-modal>
        <!-- 手动新增采购平台 / 快递公司弹窗 -->
        <a-modal
          :title="quickDictKey === 'purchase_platform_list' ? '新增采购平台' : '新增物流/快递公司'"
          :visible="quickDictVisible"
          :zIndex="1250"
          @ok="confirmQuickAddDict"
          @cancel="quickDictVisible = false"
          okText="添加并选中"
          cancelText="取消"
          :width="400">
          <a-input
            v-model="quickDictValue"
            :placeholder="quickDictKey === 'purchase_platform_list' ? '请输入采购平台名称' : '请输入物流/快递公司名称'"
            @keyup.enter.native="confirmQuickAddDict" />
        </a-modal>
        <vendor-modal ref="vendorModalForm" @ok="vendorModalFormOk"></vendor-modal>
        <purchase-order-print-modal ref="poPrintModal"></purchase-order-print-modal>
      </a-card>
    </a-col>
  </a-row>
</template>
<!-- by  ji  sheng  hua-->
<script>
  import Vue from 'vue'
  import { getAction, postAction } from '@/api/manage'
  import PurchaseOrderModal from './modules/PurchaseOrderModal'
  import BillDetail from './dialog/BillDetail'
  import PurchaseOrderPrintModal from './dialog/PurchaseOrderPrintModal'
  import BillExcelIframe from '@/components/tools/BillExcelIframe'
  import VendorModal from '../system/modules/VendorModal'
  import { JeecgListMixin } from '@/mixins/JeecgListMixin'
  import { BillListMixin } from './mixins/BillListMixin'
  import JEllipsis from '@/components/jeecg/JEllipsis'
  import JDate from '@/components/jeecg/JDate'
  export default {
    name: "PurchaseOrderList",
    mixins:[JeecgListMixin,BillListMixin],
    components: {
      PurchaseOrderModal,
      BillDetail,
      PurchaseOrderPrintModal,
      BillExcelIframe,
      VendorModal,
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
          subType: "采购订单",
          organId: undefined,
          depotId: undefined,
          linkApply: "",
          linkNumber: "",
          accountId: undefined,
          creator: undefined,
          status: undefined,
          execStatus: undefined,
          isValid: '0',
          dateField: 'createTime',
          remark: ""
        },
        prefixNo: 'CGDD',
        urlPath: '/bill/purchase_order',
        labelCol: {
          span: 5
        },
        wrapperCol: {
          span: 18,
          offset: 1
        },
        // 默认索引（供应商排在商品名称左侧，操作列固定在最右侧）
        defDataIndex:['number','status','organName','_materialName','_standard','materialCount','_unitPrice','totalPrice',
          'purchaseChannel','externalOrderNo','trackingNo','createTimeStr','updateTimeStr','action'],
        // 默认列
        defColumns: [
          { title: '采购单号 / 关联请购单', dataIndex: 'number', width: 185,
            scopedSlots: { customRender: 'customRenderNumber' }
          },
          { title: '审核/执行状态', dataIndex: 'status', width: 115, align: "center",
            scopedSlots: { customRender: 'customRenderStatus' }
          },
          { title: '供应商', dataIndex: 'organName',width:120, ellipsis:true},
          { title: '商品名称', dataIndex: '_materialName',width:180, ellipsis:true},
          { title: '规格', dataIndex: '_standard',width:150, ellipsis:true},
          { title: '数量', dataIndex: 'materialCount',width:70,
            customRender: function (text) {
              return text != null && text !== '' ? Math.round(Number(text)) : 0
            }
          },
          { title: '单价', dataIndex: '_unitPrice',width:80},
          { title: '金额合计', dataIndex: 'totalPrice',width:85},
          { title: '购买途径', dataIndex: 'purchaseChannel', width: 150, ellipsis: true,
            scopedSlots: { customRender: 'customRenderChannel' }
          },
          { title: '外部订单号', dataIndex: 'externalOrderNo', width: 150, ellipsis: true },
          { title: '物流/配送', dataIndex: 'trackingNo', width: 165, ellipsis: true,
            scopedSlots: { customRender: 'customRenderTracking' }
          },
          { title: '创建时间', dataIndex: 'createTimeStr',width:155},
          { title: '更新时间', dataIndex: 'updateTimeStr',width:155},
          { title: '备注', dataIndex: 'remark',width:160, ellipsis:true},
          { title: '关联订单', dataIndex: 'linkNumber',width:140},
          { title: '条码', dataIndex: '_barCode',width:110, ellipsis:true},
          { title: '品牌', dataIndex: '_brand',width:100, ellipsis:true},
          { title: '单位', dataIndex: '_unit',width:60},
          { title: '采购商品', dataIndex: 'materialsList',width:220, ellipsis:true},
          { title: '操作员', dataIndex: 'userName',width:80, ellipsis:true},
          { title: '含税合计', dataIndex: 'totalTaxLastMoney',width:80,
            customRender:function (text,record,index) {
              if(record.discountLastMoney) {
                return (record.discountMoney + record.discountLastMoney).toFixed(2);
              } else {
                return record.totalPrice;
              }
            }
          },
          { title: '优惠率', dataIndex: 'discount',width:60,
            customRender:function (text,record,index) {
              return text? text + '%':''
            }
          },
          { title: '付款优惠', dataIndex: 'discountMoney',width:80},
          { title: '优惠后金额', dataIndex: 'discountLastMoney',width:100},
          { title: '结算账户', dataIndex: 'accountName',width:80},
          { title: '支付订金', dataIndex: 'changeAmount',width:80},
          { title: '剩余订金', dataIndex: 'lastDeposit',width:80},
          { title: '失效状态', dataIndex: 'deleteFlag', width: 85, align: "center",
            scopedSlots: { customRender: 'customRenderValid' }
          },
          {
            title: '操作',
            dataIndex: 'action',
            align:"center", width: 320, fixed: 'right',
            scopedSlots: { customRender: 'action' },
          }
        ],
        url: {
          list: "/depotHead/list",
          delete: "/depotHead/delete",
          deleteBatch: "/depotHead/deleteBatch",
          forceCloseBatch: "/depotHead/forceCloseBatch",
          batchSetLastDepositUrl: "/depotHead/batchSetLastDeposit",
          batchSetStatusUrl: "/depotHead/batchSetStatus"
        },
        execModalVisible: false,
        execSaving: false,
        execBatchIds: [],
        purchasePlatformOptions: [],
        expressCompanyOptions: [],
        platformSearchText: '',
        expressSearchText: '',
        quickDictVisible: false,
        quickDictKey: '',
        quickDictValue: '',
        execForm: {
          id: null,
          number: '',
          organId: undefined,
          purchaseChannel: 'SUPPLIER',
          purchasePlatform: '',
          externalOrderNo: '',
          deliveryMethod: 'EXPRESS',
          expressCompany: '',
          trackingNo: ''
        }
      }
    },
    created() {
      if (!Vue.ls.get('CGDD_FLAT_V9')) {
        Vue.ls.remove(this.prefixNo)
        Vue.ls.set('CGDD_FLAT_V9', 1)
        this.initColumnsSetting()
      }
      this.applyRouteQuery(true)
      this.initSystemConfig()
      this.initSupplier()
      this.initUser()
      this.initAccount()
      this.initQuickBtn()
      this.getDepotByCurrentUser()
      this.loadPlatformDicts()
    },
    activated() {
      this.applyRouteQuery(true)
    },
    watch: {
      '$route.query.linkApply'(val) {
        if (val) {
          this.queryParam.linkApply = String(val)
          this.loadData(1)
        }
      },
      dataSource: {
        handler (list) {
          this.loadPurchaseItemDetails(list)
        }
      }
    },
    computed: {
      selectedUnauditIds () {
        return (this.selectionRows || []).filter(r => r && (r.status === '0' || r.status === '4') && r.deleteFlag !== '1').map(r => r.id)
      },
      selectedAuditedIds () {
        return (this.selectionRows || []).filter(r => r && r.status === '1' && r.deleteFlag !== '1').map(r => r.id)
      }
    },
    methods: {
      getAuditCheckboxProps (record) {
        return {
          props: {
            disabled: record.deleteFlag === '1'
          }
        }
      },
      handleBatchAudit () {
        const targetIds = this.selectedUnauditIds
        if (!targetIds || targetIds.length === 0) {
          this.$message.warning('请先勾选未审核的采购订单！')
          return
        }
        const ids = targetIds.join(',')
        const count = targetIds.length
        this.$auditDecision({
          title: `批量审核采购订单（共 ${count} 条）`,
          passHint: `审核通过后将自动为选中的 ${count} 条采购订单生成对应的待收货采购入库单。`,
          onConfirm: ({ status, auditRemark }) => postAction(this.url.batchSetStatusUrl, { status, ids, auditRemark }),
          onSuccess: ({ status }) => {
            this.$message.success(status === '4' ? `已批量标记 ${count} 条采购订单为审核不通过` : `已批量审核 ${count} 条采购订单并生成待收货采购入库单`)
            this.onClearSelected()
            this.loadData()
          }
        })
      },
      handleRowAudit (record) {
        this.$auditDecision({
          title: `采购订单审核 — ${record.number || ''}`,
          passHint: '审核通过后将自动生成待收货采购入库单。',
          onConfirm: ({ status, auditRemark }) => postAction(this.url.batchSetStatusUrl, { status, ids: String(record.id), auditRemark }),
          onSuccess: ({ status }) => {
            this.$message.success(status === '4' ? '已标记为审核不通过' : '已审核并自动生成待收货采购入库单')
            this.loadData()
          }
        })
      },
      loadPlatformDicts () {
        getAction('/platformConfig/getInfoByKey', { platformKey: 'purchase_platform_list' }).then(res => {
          if (res && res.code === 200 && res.data && res.data.platformValue) {
            this.purchasePlatformOptions = res.data.platformValue.split(',').map(s => s.trim()).filter(Boolean)
          }
        }).catch(() => {})
        getAction('/platformConfig/getInfoByKey', { platformKey: 'express_company_list' }).then(res => {
          if (res && res.code === 200 && res.data && res.data.platformValue) {
            this.expressCompanyOptions = res.data.platformValue.split(',').map(s => s.trim()).filter(Boolean)
          }
        }).catch(() => {})
      },
      addDictOption (key, rawVal) {
        const val = (rawVal || '').trim()
        if (!val) return
        const listRef = key === 'purchase_platform_list' ? this.purchasePlatformOptions : this.expressCompanyOptions
        const nextList = listRef.indexOf(val) === -1 ? [...listRef, val] : listRef.slice()
        postAction('/platformConfig/updatePlatformConfigByKey', {
          platformKey: key,
          platformValue: nextList.join(',')
        }).then(res => {
          if (res && res.code === 200) {
            if (key === 'purchase_platform_list') {
              this.purchasePlatformOptions = nextList
              this.execForm.purchasePlatform = val
              this.platformSearchText = ''
            } else {
              this.expressCompanyOptions = nextList
              this.execForm.expressCompany = val
              this.expressSearchText = ''
            }
            this.$message.success('已添加「' + val + '」')
          } else {
            this.$message.warning((res && res.data && res.data.message) || '保存字典失败')
          }
        }).catch(() => this.$message.error('保存字典异常'))
      },
      openQuickAddDict (key) {
        this.quickDictKey = key
        this.quickDictValue = ''
        this.quickDictVisible = true
      },
      confirmQuickAddDict () {
        const val = (this.quickDictValue || '').trim()
        if (!val) {
          this.$message.warning('请输入名称')
          return
        }
        this.addDictOption(this.quickDictKey, val)
        this.quickDictVisible = false
      },
      openAddSupplier () {
        this.$refs.vendorModalForm.add()
        this.$refs.vendorModalForm.title = '新增供应商'
        this.$refs.vendorModalForm.disableSubmit = false
      },
      vendorModalFormOk () {
        this.initSupplier(0)
      },
      openExecModal (record) {
        this.execBatchIds = []
        this.execForm = {
          id: record.id,
          number: record.number,
          organId: record.organId || undefined,
          purchaseChannel: record.purchaseChannel || 'SUPPLIER',
          purchasePlatform: record.purchasePlatform || '',
          externalOrderNo: record.externalOrderNo || '',
          deliveryMethod: record.deliveryMethod || 'EXPRESS',
          expressCompany: record.expressCompany || '',
          trackingNo: record.trackingNo || ''
        }
        this.execModalVisible = true
      },
      openBatchExecModal () {
        const auditedRows = (this.selectionRows || []).filter(r => r && r.status === '1' && r.deleteFlag !== '1')
        if (auditedRows.length === 0) {
          this.$message.warning('请先勾选已审核的采购订单再批量登记采购/物流信息！')
          return
        }
        this.execBatchIds = auditedRows.map(r => r.id)
        const first = auditedRows[0]
        this.execForm = {
          id: null,
          number: '',
          organId: first.organId || undefined,
          purchaseChannel: first.purchaseChannel || 'SUPPLIER',
          purchasePlatform: first.purchasePlatform || '',
          externalOrderNo: first.externalOrderNo || '',
          deliveryMethod: first.deliveryMethod || 'EXPRESS',
          expressCompany: first.expressCompany || '',
          trackingNo: first.trackingNo || ''
        }
        this.execModalVisible = true
      },
      savePurchaseExec () {
        const isBatch = this.execBatchIds && this.execBatchIds.length > 0
        if (!isBatch && !this.execForm.id) return
        if (this.execForm.purchaseChannel === 'SUPPLIER') {
          if (!this.execForm.organId) {
            this.$message.warning('供应商直采请选择供应商')
            return
          }
        } else {
          if (!(this.execForm.purchasePlatform || '').trim()) {
            this.$message.warning('请选择采购平台')
            return
          }
        }
        const isSelfDelivery = this.execForm.purchaseChannel === 'SUPPLIER' && this.execForm.deliveryMethod === 'SELF_DELIVERY'
        this.execSaving = true
        const payload = {
          organId: this.execForm.purchaseChannel === 'SUPPLIER' ? this.execForm.organId : null,
          purchaseChannel: this.execForm.purchaseChannel || '',
          purchasePlatform: this.execForm.purchaseChannel === 'ECOMMERCE' ? (this.execForm.purchasePlatform || '') : '',
          externalOrderNo: this.execForm.externalOrderNo || '',
          deliveryMethod: this.execForm.purchaseChannel === 'SUPPLIER' ? (this.execForm.deliveryMethod || 'EXPRESS') : 'EXPRESS',
          expressCompany: isSelfDelivery ? '' : (this.execForm.expressCompany || ''),
          trackingNo: isSelfDelivery ? '' : (this.execForm.trackingNo || '')
        }
        let reqUrl = '/depotHead/updatePurchaseExec'
        if (isBatch) {
          reqUrl = '/depotHead/batchUpdatePurchaseExec'
          payload.ids = this.execBatchIds.join(',')
        } else {
          payload.id = this.execForm.id
        }
        postAction(reqUrl, payload).then(res => {
          if (res && res.code === 200) {
            this.$message.success(isBatch ? `已批量更新 ${this.execBatchIds.length} 条采购订单的采购与物流信息` : '已保存采购与物流信息')
            this.execModalVisible = false
            this.execBatchIds = []
            if (isBatch) {
              this.onClearSelected()
            }
            this.loadData()
          } else {
            this.$message.warning((res && res.data && res.data.message) || '保存失败')
          }
        }).catch(() => {
          this.$message.error('保存采购与物流信息异常')
        }).finally(() => {
          this.execSaving = false
        })
      },
      applyRouteQuery (shouldReload = false) {
        const qApply = this.$route && this.$route.query && this.$route.query.linkApply
        if (qApply) {
          this.queryParam.linkApply = String(qApply)
          if (shouldReload) {
            this.$nextTick(() => {
              this.loadData(1)
            })
          }
        }
      },
      openPoPrintModal () {
        const sourceRows = (this.selectionRows && this.selectionRows.length > 0)
          ? this.selectionRows.filter(r => r && r.deleteFlag !== '1')
          : (this.dataSource || []).filter(r => r && r.deleteFlag !== '1')
        if (!sourceRows.length) {
          this.$message.warning('当前没有可生成采购订单的记录，请先筛选或勾选采购单')
          return
        }
        const hide = this.$message.loading('正在汇总采购明细...', 0)
        Promise.all(sourceRows.map(row =>
          getAction('/depotItem/getDetailList', { headerId: row.id, mpList: '', linkType: 'basic', isReadOnly: '1' })
            .then(res => {
              const rows = (res && res.code === 200 && res.data && Array.isArray(res.data.rows)) ? res.data.rows : []
              return rows.filter(it => it && it.barCode).map(it => ({
                ...it,
                supplierName: row.organName || it.defaultSupplierName || '未指定供应商',
                billNumber: row.number
              }))
            })
            .catch(() => [])
        )).then(nested => {
          hide()
          const flatItems = nested.reduce((acc, arr) => acc.concat(arr), [])
          if (!flatItems.length) {
            this.$message.warning('未获取到可打印的采购商品明细')
            return
          }
          let defaultSupplier = ''
          if (this.queryParam.organId && Array.isArray(this.supList)) {
            const matched = this.supList.find(s => String(s.id) === String(this.queryParam.organId))
            if (matched) defaultSupplier = matched.supplier
          }
          const singleBillNo = sourceRows.length === 1 ? sourceRows[0].number : ''
          this.$refs.poPrintModal.open({
            items: flatItems,
            defaultSupplier,
            billNo: singleBillNo
          })
        }).catch(() => {
          hide()
          this.$message.error('汇总采购明细失败')
        })
      },
      loadPurchaseItemDetails (list) {
        if (!Array.isArray(list) || list.length === 0) return
        const validRows = list.filter(r => r && r.id && !r._detailLoaded)
        if (validRows.length === 0) return
        validRows.forEach(row => {
          this.$set(row, '_detailLoaded', true)
          getAction('/depotItem/getDetailList', {
            headerId: row.id,
            mpList: '',
            linkType: 'basic'
          }).then(res => {
            if (res && res.code === 200 && res.data && Array.isArray(res.data.rows) && res.data.rows.length > 0) {
              const items = res.data.rows
              const first = items[0]
              const suffix = items.length > 1 ? ` 等${items.length}项` : ''
              this.$set(row, '_barCode', (first.barCode || '') + suffix)
              this.$set(row, '_materialName', (first.name || '') + suffix)
              this.$set(row, '_standard', first.standard || '')
              this.$set(row, '_brand', first.brand || '')
              this.$set(row, '_unit', first.unit || '')
              this.$set(row, '_unitPrice', first.unitPrice != null ? first.unitPrice : '')
            }
          }).catch(() => {})
        })
      }
    }
  }
</script>
<style scoped>
  @import '~@assets/less/common.less'
</style>