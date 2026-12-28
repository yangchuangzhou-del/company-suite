<template>
  <a-row :gutter="24">
    <a-col :md="24">
      <a-card :style="cardStyle" :bordered="false">
        <!-- 查询区域 -->
        <div class="table-page-search-wrapper">
          <!-- 搜索区域 -->
          <a-form layout="inline" @keyup.enter.native="searchQuery">
            <a-row :gutter="16">
              <a-col :md="5" :sm="24">
                <a-form-item label="入库单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入入库单号" v-model="queryParam.number"></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="4" :sm="24">
                <a-form-item label="审核状态" :labelCol="{ span: 8 }" :wrapperCol="{ span: 16 }">
                  <a-select placeholder="审核状态" allow-clear v-model="queryParam.status" @change="searchQuery">
                    <a-select-option value="">全部</a-select-option>
                    <a-select-option value="0">未审核</a-select-option>
                    <a-select-option value="9" v-if="!checkFlag">审核中</a-select-option>
                    <a-select-option value="1">已审核</a-select-option>
                    <a-select-option value="4">审核不通过</a-select-option>
                    <a-select-option value="3">部分入库</a-select-option>
                    <a-select-option value="2">完成入库</a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
              <a-col :md="5" :sm="24">
                <a-form-item label="请购单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入请购单号" v-model="queryParam.linkApply"></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="5" :sm="24">
                <a-form-item label="采购单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入采购单号" v-model="queryParam.linkNumber"></a-input>
                </a-form-item>
              </a-col>
              <span style="float: left;overflow: hidden;" class="table-page-search-submitButtons">
                <a-col :md="5" :sm="24">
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
                  <a-form-item label="快递单号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请扫码或输入快递单号" v-model="queryParam.trackingNo"></a-input>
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
                  <a-form-item label="供应商" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择供应商" showSearch allow-clear optionFilterProp="children" v-model="queryParam.organId" @search="handleSearchSupplier">
                      <div slot="dropdownRender" slot-scope="menu">
                        <v-nodes :vnodes="menu" />
                        <a-divider style="margin: 4px 0;" />
                        <div class="dropdown-btn" @mousedown="e => e.preventDefault()" @click="initSupplier(0)"><a-icon type="reload" /> 刷新列表</div>
                      </div>
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option v-for="(item,index) in supList" :key="index" :value="item.id">
                        {{ item.supplier }}
                      </a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="仓库名称" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-select placeholder="请选择仓库" showSearch allow-clear optionFilterProp="children" v-model="queryParam.depotId">
                      <a-select-option value="">全部</a-select-option>
                      <a-select-option v-for="(depot,index) in localDepotList" :key="index" :value="depot.id">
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
                  <a-form-item label="采购商品" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入条码、名称、助记码、规格、型号等信息" v-model="queryParam.materialParam"></a-input>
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
            @click="openBatchAuditModal">
            批量审核入库{{ selectedUnauditIds.length ? ' (' + selectedUnauditIds.length + ')' : '' }}
          </a-button>
          <a-button
            icon="car"
            :disabled="selectedUnauditIds.length === 0"
            @click="openBatchTrackingModal">
            批量登记物流/快递{{ selectedUnauditIds.length ? ' (' + selectedUnauditIds.length + ')' : '' }}
          </a-button>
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
          <a-tooltip placement="left" title="采购入库单可以由采购订单转过来，也可以单独创建。
          采购入库单据中的仓库列表只显示当前用户有权限的仓库。采购入库单可以使用多账户付款。
          勾选单据之后可以进行批量操作（删除、审核）" slot="action">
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
              <a @click="myHandleDetail(record, '采购入库', prefixNo)">查看</a>
              <template v-if="checkFlag && btnEnableList.indexOf(2)>-1 && record.status === '0' && record.deleteFlag !== '1'">
                <a-divider type="vertical" />
                <a style="color: #1890ff; font-weight: 500;" @click="openAuditModal(record)">审核入库</a>
              </template>
              <template v-if="btnEnableList.indexOf(1)>-1 && record.status === '1' && record.deleteFlag !== '1'">
                <a-divider type="vertical" />
                <a style="color: #fa8c16; font-weight: 500;" @click="handleRowReturn(record)">退货</a>
              </template>
              <a-divider v-if="btnEnableList.indexOf(1)>-1" type="vertical" />
              <a v-if="btnEnableList.indexOf(1)>-1" @click="myHandleEdit(record)">编辑</a>
              <a-divider v-if="btnEnableList.indexOf(1)>-1" type="vertical" />
              <a v-if="btnEnableList.indexOf(1)>-1" @click="myHandleCopyAdd(record)">复制</a>
              <a-divider v-if="btnEnableList.indexOf(1)>-1 && record.status === '0' && record.deleteFlag !== '1'" type="vertical" />
              <a-popconfirm v-if="btnEnableList.indexOf(1)>-1 && record.status === '0' && record.deleteFlag !== '1'" title="确定将该入库单置为失效吗?" @confirm="() => myHandleDelete(record)">
                <a style="color: #ff4d4f;">失效</a>
              </a-popconfirm>
            </span>
            <template slot="customRenderNumber" slot-scope="text, record">
              <div style="line-height: 1.45;">
                <div style="font-weight: 500; color: #262626;">
                  入库：{{ text }}
                  <a-tag v-if="record.hasBackFlag" color="orange" style="margin-left: 4px;">退</a-tag>
                </div>
                <div v-if="record.linkNumber" style="font-size: 12px; color: #595959;">采购：{{ record.linkNumber }}</div>
                <div v-if="record.linkApply" style="font-size: 12px; color: #8c8c8c;">请购：{{ record.linkApply }}</div>
              </div>
            </template>
            <template slot="customRenderDebt" slot-scope="value, record">
              <a-tooltip title="有付款单">
                <span style="color:green" v-if="value>0 && value>record.lastDebt">{{value}}</span>
              </a-tooltip>
              <a-tooltip title="暂未付款">
                <span style="color:red" v-if="value>0 && value===record.lastDebt">{{value}}</span>
              </a-tooltip>
              <span v-if="value===0">{{value}}</span>
            </template>
            <template slot="customRenderStatus" slot-scope="status, record">
              <a-tag v-if="status == '0'" color="red">未审核</a-tag>
              <a-tag v-else-if="status == '1'" color="green">已审核</a-tag>
              <a-tooltip v-else-if="status == '4'" :title="record.auditRemark || '审核不通过'">
                <a-tag color="volcano">审核不通过</a-tag>
              </a-tooltip>
              <a-tag v-else-if="status == '2'" color="cyan">完成入库</a-tag>
              <a-tag v-else-if="status == '3'" color="blue">部分入库</a-tag>
              <a-tag v-else-if="status == '9'" color="orange">审核中</a-tag>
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
            <template slot="customRenderTracking" slot-scope="text, record">
              <span v-if="(record.deliveryMethod === 'SELF_DELIVERY' || (!record.trackingNo && record.linkDeliveryMethod === 'SELF_DELIVERY')) && !record.trackingNo">
                <a-tag color="green">供应商送货上门</a-tag>
              </span>
              <span v-else-if="record.trackingNo || record.linkTrackingNo">
                <span v-if="record.expressCompany || record.linkExpressCompany" style="color: #666; margin-right: 4px;">[{{ record.expressCompany || record.linkExpressCompany }}]</span>
                <span>{{ record.trackingNo || record.linkTrackingNo }}</span>
                <a-tooltip
                  v-if="record.trackingNo && record.linkTrackingNo && record.trackingNo.trim() !== record.linkTrackingNo.trim()"
                  :title="'采购订单单号：' + record.linkTrackingNo + ' ｜ 入库实收单号：' + record.trackingNo">
                  <a-tag color="orange" style="margin-left: 4px;">单号不符</a-tag>
                </a-tooltip>
              </span>
              <span v-else style="color: #8c8c8c;">-</span>
            </template>
            <template slot="customRenderValid" slot-scope="text, record">
              <a-tag v-if="record.deleteFlag === '1'" color="red">已失效</a-tag>
              <a-tag v-else color="green">有效</a-tag>
            </template>
            <template slot="customRenderQty" slot-scope="text, record">
              <div style="line-height: 1.35;">
                <div style="font-weight: 500;">{{ text != null && text !== '' ? Math.round(Number(text)) : 0 }}</div>
                <div v-if="record._poOrderedQty > 0" style="font-size: 11px; color: #64748b;">
                  采购 {{ Math.round(record._poOrderedQty) }}<span v-if="record._poPendingQty > 0" style="color: #ea580c;"> / 剩 {{ Math.round(record._poPendingQty) }}</span>
                </div>
              </div>
            </template>
          </a-table>
        </div>
        <!-- table区域-end -->
        <!-- 表单区域 -->
        <purchase-in-modal ref="modalForm" @ok="modalFormOk" @close="modalFormClose"></purchase-in-modal>
        <purchase-back-modal ref="transferModalForm" @ok="modalFormOk" @close="modalFormClose"></purchase-back-modal>
        <bill-detail ref="modalDetail" @ok="modalFormOk" @close="modalFormClose" @audit-purchase-in="openAuditModalFromDetail"></bill-detail>
        <bill-excel-iframe ref="billExcelIframe" @ok="modalFormOk" @close="modalFormClose"></bill-excel-iframe>
        <!-- 审核入库选择仓库、实收数量与核验快递弹窗 -->
        <a-modal
          :title="'确认审核入库 — ' + (auditRecord && auditRecord.number ? auditRecord.number : '')"
          :visible="auditModalVisible"
          :confirmLoading="auditSaving"
          @ok="confirmRowAudit"
          @cancel="auditModalVisible = false"
          okText="确认提交"
          cancelText="取消"
          :width="820">
          <a-form :label-col="{ span: 4 }" :wrapper-col="{ span: 19 }">
            <a-form-item label="审核结果" :required="true">
              <a-radio-group v-model="auditDecision" buttonStyle="solid">
                <a-radio-button value="1">审核通过</a-radio-button>
                <a-radio-button value="4">审核不通过</a-radio-button>
              </a-radio-group>
            </a-form-item>
            <a-form-item v-if="auditDecision === '4'" label="不通过原因" :required="true">
              <a-textarea v-model="auditRejectReason" :rows="3" :maxLength="500" placeholder="请填写审核不通过原因（必填）" />
            </a-form-item>
            <template v-if="auditDecision === '1'">
            <a-form-item label="入库仓库" :required="true">
              <a-select
                placeholder="请选择入库仓库"
                showSearch
                optionFilterProp="children"
                v-model="auditDepotId"
                @change="onAuditDepotChange"
                style="width: 100%;">
                <a-select-option v-for="(depot, index) in localDepotList" :key="index" :value="depot.id">
                  {{ depot.depotName }}
                </a-select-option>
              </a-select>
            </a-form-item>
            <a-form-item label="入仓数量" :required="true">
              <a-spin :spinning="auditItemsLoading">
                <div v-if="auditItems.length > 0" style="border: 1px solid #f0f0f0; border-radius: 4px; overflow: visible;">
                  <div
                    v-for="it in auditItems"
                    :key="it.id"
                    style="display: flex; align-items: center; justify-content: space-between; padding: 8px 12px; border-bottom: 1px solid #f5f5f5; gap: 12px;"
                  >
                    <div style="flex: 1; min-width: 180px;">
                      <div style="font-weight: 500; color: #262626; line-height: 1.4; word-break: break-all;" :title="it.name + (it.standard ? ' ' + it.standard : '')">
                        {{ it.name }}<span v-if="it.standard && it.standard !== it.name" style="color: #8c8c8c; font-weight: 400; margin-left: 4px;">({{ it.standard }})</span>
                      </div>
                      <div style="font-size: 12px; color: #8c8c8c; margin-top: 2px;">
                        计划：{{ it.planQty }} {{ it.unit || '' }}
                        <span v-if="it.actualQty !== it.planQty" style="color: #fa8c16; margin-left: 6px;">已调整</span>
                      </div>
                    </div>
                    <div style="display: flex; align-items: center; gap: 8px; flex-shrink: 0;">
                      <span style="font-size: 12px; color: #595959;">实收：</span>
                      <a-input-number
                        v-model="it.actualQty"
                        :min="1"
                        :precision="0"
                        size="small"
                        style="width: 86px;"
                      />
                      <span style="font-size: 12px; color: #595959;">货架：</span>
                      <a-select
                        v-model="it.shelfPosition"
                        size="small"
                        showSearch
                        allowClear
                        optionFilterProp="children"
                        :dropdownMatchSelectWidth="false"
                        :dropdownStyle="{ minWidth: '260px' }"
                        :getPopupContainer="trigger => trigger.parentNode"
                        placeholder="选择货架位"
                        style="width: 240px;"
                      >
                        <div slot="dropdownRender" slot-scope="menu">
                          <v-nodes :vnodes="menu" />
                          <a-divider style="margin: 4px 0;" />
                          <div class="dropdown-btn" style="padding: 4px 8px; cursor: pointer; color: #1890ff;" @mousedown="e => e.preventDefault()" @click="goLocationManage">
                            <a-icon type="appstore" /> 去货架管理维护
                          </div>
                        </div>
                        <a-select-option v-for="loc in auditDepotLocations" :key="loc.id" :value="loc.location_code">
                          {{ loc.location_code }}{{ loc.zone ? (' (' + loc.zone + ')') : '' }}
                        </a-select-option>
                      </a-select>
                    </div>
                  </div>
                </div>
                <span v-else style="color: #8c8c8c;">暂无明细</span>
              </a-spin>
            </a-form-item>
            <a-form-item label="订单预期物流">
              <span v-if="auditRecord && auditRecord.linkDeliveryMethod === 'SELF_DELIVERY'">
                <a-tag color="green">供应商送货上门</a-tag>
              </span>
              <span v-else-if="auditExpectedTrackingNo" style="font-weight: 500; color: #262626;">
                <span v-if="auditRecord && (auditRecord.linkExpressCompany || auditRecord.expressCompany)" style="color: #666; margin-right: 4px;">
                  [{{ auditRecord.linkExpressCompany || auditRecord.expressCompany }}]
                </span>
                {{ auditExpectedTrackingNo }}
              </span>
              <span v-else style="color: #8c8c8c;">采购订单暂未登记快递单号</span>
            </a-form-item>
            <a-form-item label="收货方式" :required="true">
              <a-radio-group v-model="auditDeliveryMethod" buttonStyle="solid">
                <a-radio-button value="EXPRESS">快递物流</a-radio-button>
                <a-radio-button value="SELF_DELIVERY">供应商送货上门</a-radio-button>
              </a-radio-group>
            </a-form-item>
            <template v-if="auditDeliveryMethod !== 'SELF_DELIVERY'">
            <a-form-item label="实收快递单号">
              <a-input
                v-model="auditActualTrackingNo"
                allowClear
                placeholder="可扫码枪直扫或手动修改实收快递单号（选填）" />
            </a-form-item>
            <template v-if="isTrackingMismatch">
              <a-alert
                type="warning"
                show-icon
                style="margin: 0 24px 12px 36px;"
                message="实收快递单号与采购订单不一致，确认后将保留订单原单号并在入库单标注「单号不符」" />
              <a-form-item label="差异说明">
                <a-input
                  v-model="auditTrackingDiffRemark"
                  placeholder="选填：如供应商换发快递、分包发货、录错单号等" />
              </a-form-item>
            </template>
            </template>
            <a-alert
              type="info"
              show-icon
              style="margin: 0 24px 0 36px;"
              message="确认后将按所选仓库更新商品实时库存，并同步上游采购订单执行状态。" />
            </template>
          </a-form>
        </a-modal>
        <!-- 批量审核入库选择仓库与实收快递弹窗 -->
        <a-modal
          :title="'批量审核入库 — 共 ' + selectedUnauditIds.length + ' 条'"
          :visible="batchAuditModalVisible"
          :confirmLoading="batchAuditSaving"
          @ok="confirmBatchAudit"
          @cancel="batchAuditModalVisible = false"
          okText="确认提交"
          cancelText="取消"
          :width="500">
          <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 16 }">
            <a-form-item label="审核结果" :required="true">
              <a-radio-group v-model="batchAuditDecision" buttonStyle="solid">
                <a-radio-button value="1">审核通过</a-radio-button>
                <a-radio-button value="4">审核不通过</a-radio-button>
              </a-radio-group>
            </a-form-item>
            <a-form-item v-if="batchAuditDecision === '4'" label="不通过原因" :required="true">
              <a-textarea v-model="batchAuditRejectReason" :rows="3" :maxLength="500" placeholder="请填写审核不通过原因（必填）" />
            </a-form-item>
            <template v-if="batchAuditDecision === '1'">
            <a-form-item label="入库仓库" :required="true">
              <a-select
                placeholder="请选择入库仓库"
                showSearch
                optionFilterProp="children"
                v-model="batchAuditDepotId"
                style="width: 100%;">
                <a-select-option v-for="(depot, index) in localDepotList" :key="index" :value="depot.id">
                  {{ depot.depotName }}
                </a-select-option>
              </a-select>
            </a-form-item>
            <a-form-item label="收货方式" :required="true">
              <a-radio-group v-model="batchAuditDeliveryMethod" buttonStyle="solid">
                <a-radio-button value="EXPRESS">快递物流</a-radio-button>
                <a-radio-button value="SELF_DELIVERY">供应商送货上门</a-radio-button>
              </a-radio-group>
            </a-form-item>
            <a-form-item v-if="batchAuditDeliveryMethod !== 'SELF_DELIVERY'" label="实收快递单号">
              <a-input
                v-model="batchAuditTrackingNo"
                allowClear
                placeholder="选填：同包多件可扫码统一登记实收快递单号" />
            </a-form-item>
            <a-alert
              type="info"
              show-icon
              style="margin: 0 24px 0 36px;"
              message="确认后将批量审核选中的未审核采购入库单，按所选仓库更新实时库存并同步上游采购订单执行状态。" />
            </template>
          </a-form>
        </a-modal>
        <!-- 批量登记物流/快递弹窗 -->
        <a-modal
          :title="'批量登记物流/快递 — 共 ' + selectedUnauditIds.length + ' 条'"
          :visible="batchTrackingModalVisible"
          :confirmLoading="batchTrackingSaving"
          @ok="confirmBatchTracking"
          @cancel="batchTrackingModalVisible = false"
          okText="保存物流信息"
          cancelText="取消"
          :width="500">
          <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 16 }">
            <a-form-item label="配送方式" :required="true">
              <a-radio-group v-model="batchTrackingForm.deliveryMethod">
                <a-radio-button value="EXPRESS">快递物流</a-radio-button>
                <a-radio-button value="SELF_DELIVERY">供应商送货上门</a-radio-button>
              </a-radio-group>
            </a-form-item>
            <template v-if="batchTrackingForm.deliveryMethod === 'EXPRESS'">
              <a-form-item label="物流/快递公司">
                <a-select
                  placeholder="请选择或搜索物流/快递公司（选填）"
                  showSearch
                  allow-clear
                  optionFilterProp="children"
                  v-model="batchTrackingForm.expressCompany"
                  style="width: 100%;">
                  <a-select-option v-for="opt in expressCompanyOptions" :key="opt" :value="opt">{{ opt }}</a-select-option>
                </a-select>
              </a-form-item>
              <a-form-item label="快递单号">
                <a-input
                  v-model="batchTrackingForm.trackingNo"
                  allowClear
                  placeholder="请扫码或输入快递单号" />
              </a-form-item>
            </template>
          </a-form>
        </a-modal>
      </a-card>
    </a-col>
  </a-row>
</template>
<!-- by ji sheng hua-->
<script>
  import Vue from 'vue'
  import { getAction, postAction } from '@/api/manage'
  import { bomHttp } from '@/utils/bomHttp'
  import PurchaseInModal from './modules/PurchaseInModal'
  import PurchaseBackModal from './modules/PurchaseBackModal'
  import BillDetail from './dialog/BillDetail'
  import BillExcelIframe from '@/components/tools/BillExcelIframe'
  import { JeecgListMixin } from '@/mixins/JeecgListMixin'
  import { BillListMixin } from './mixins/BillListMixin'
  import JEllipsis from '@/components/jeecg/JEllipsis'
  import JDate from '@/components/jeecg/JDate'
  export default {
    name: "PurchaseInList",
    mixins:[JeecgListMixin,BillListMixin],
    components: {
      PurchaseInModal,
      PurchaseBackModal,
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
          trackingNo: "",
          materialParam: "",
          type: "入库",
          subType: "采购",
          organId: undefined,
          depotId: undefined,
          creator: undefined,
          linkApply: "",
          linkNumber: "",
          accountId: undefined,
          hasDebt: undefined,
          hasLastDebt: undefined,
          status: undefined,
          isValid: '0',
          dateField: 'createTime',
          remark: ""
        },
        prefixNo: 'CGRK',
        urlPath: '/bill/purchase_in',
        //出入库管理开关，适合独立仓管场景
        inOutManageFlag: false,
        labelCol: {
          span: 5
        },
        wrapperCol: {
          span: 18,
          offset: 1
        },
        // 默认索引（供应商排在采购商品左侧，操作列固定在最右侧）
        defDataIndex:['number','status','depotName','trackingNo','organName','materialsList','materialCount',
          'userName','createTimeStr','updateTimeStr','action'],
        // 默认列
        defColumns: [
          { title: '入库 / 采购 / 请购单号', dataIndex: 'number', width: 195,
            scopedSlots: { customRender: 'customRenderNumber' }
          },
          { title: '状态', dataIndex: 'status', width: 82, align: "center",
            scopedSlots: { customRender: 'customRenderStatus' }
          },
          { title: '仓库 / 货架', dataIndex: 'depotName', width: 145,
            scopedSlots: { customRender: 'customRenderDepot' }
          },
          { title: '物流/快递', dataIndex: 'trackingNo', width: 155, ellipsis: true,
            scopedSlots: { customRender: 'customRenderTracking' }
          },
          { title: '供应商', dataIndex: 'organName', width: 110, ellipsis: true },
          { title: '采购商品', dataIndex: 'materialsList', width: 195, ellipsis: true },
          { title: '数量', dataIndex: 'materialCount', width: 110,
            scopedSlots: { customRender: 'customRenderQty' }
          },
          { title: '操作员', dataIndex: 'userName',width:85, ellipsis:true},
          { title: '创建时间', dataIndex: 'createTimeStr',width:155},
          { title: '更新时间', dataIndex: 'updateTimeStr',width:155},
          { title: '金额合计', dataIndex: 'totalPrice',width:85},
          { title: '本次付款', dataIndex: 'changeAmount',width:85},
          { title: '本次欠款', dataIndex: 'debt',width:85,
            scopedSlots: { customRender: 'customRenderDebt' }
          },
          { title: '备注', dataIndex: 'remark',width:180, ellipsis:true},
          { title: '含税合计', dataIndex: 'totalTaxLastMoney',width:80,
            customRender:function (text,record,index) {
              return (record.discountMoney + record.discountLastMoney).toFixed(2);
            }
          },
          { title: '优惠率', dataIndex: 'discount',width:60,
            customRender:function (text,record,index) {
              return text? text + '%':''
            }
          },
          { title: '付款优惠', dataIndex: 'discountMoney',width:80},
          { title: '其它费用', dataIndex: 'otherMoney',width:80},
          { title: '待付金额', dataIndex: 'needInMoney',width:80,
            customRender:function (text,record,index) {
              let needInMoney = record.discountLastMoney + record.otherMoney - record.deposit
              return needInMoney? needInMoney.toFixed(2):0
            }
          },
          { title: '结算账户', dataIndex: 'accountName',width:80},
          { title: '扣除订金', dataIndex: 'deposit',width:80},
          { title: '最终欠款', dataIndex: 'lastDebt',width:80},
          { title: '失效状态', dataIndex: 'deleteFlag', width: 85, align: "center",
            scopedSlots: { customRender: 'customRenderValid' }
          },
          {
            title: '操作',
            dataIndex: 'action',
            align:"center", width: 225, fixed: 'right',
            scopedSlots: { customRender: 'action' },
          }
        ],
        url: {
          list: "/depotHead/list",
          delete: "/depotHead/delete",
          deleteBatch: "/depotHead/deleteBatch",
          forceCloseBatch: "/depotHead/forceCloseBatch",
          batchSetLastDebtUrl: "/depotHead/batchSetLastDebt",
          batchSetStatusUrl: "/depotHead/batchSetStatus"
        },
        auditModalVisible: false,
        auditSaving: false,
        auditRecord: null,
        auditDecision: '1',
        auditRejectReason: '',
        auditDeliveryMethod: 'EXPRESS',
        auditDepotId: undefined,
        auditActualTrackingNo: '',
        auditTrackingDiffRemark: '',
        auditItems: [],
        auditItemsLoading: false,
        auditDepotLocations: [],
        batchAuditModalVisible: false,
        batchAuditSaving: false,
        batchAuditDecision: '1',
        batchAuditRejectReason: '',
        batchAuditDeliveryMethod: 'EXPRESS',
        batchAuditDepotId: undefined,
        batchAuditTrackingNo: '',
        batchTrackingModalVisible: false,
        batchTrackingSaving: false,
        expressCompanyOptions: [],
        batchTrackingForm: {
          deliveryMethod: 'EXPRESS',
          expressCompany: undefined,
          trackingNo: ''
        }
      }
    },
    computed: {
      selectedUnauditIds () {
        const keySet = new Set((this.selectedRowKeys || []).map(k => String(k)))
        const rows = (this.dataSource || []).length > 0
          ? (this.dataSource || []).filter(r => r && keySet.has(String(r.id)))
          : (this.selectionRows || [])
        return rows.filter(r => r && String(r.status) === '0' && r.deleteFlag !== '1').map(r => r.id)
      },
      localDepotList () {
        const list = this.depotList || []
        const rawList = list.filter(d => {
          const dt = d.depotType || 'GENERAL'
          return dt === 'RAW' || dt === 'GENERAL'
        })
        if (rawList.length > 0) return rawList
        return list.filter(d => (d.depotType || 'GENERAL') !== 'PLATFORM')
      },
      auditExpectedTrackingNo () {
        if (!this.auditRecord) return ''
        return (this.auditRecord.linkTrackingNo || '').trim()
      },
      isTrackingMismatch () {
        const exp = this.auditExpectedTrackingNo
        const act = (this.auditActualTrackingNo || '').trim()
        return Boolean(exp && act && exp !== act)
      }
    },
    created () {
      if (!Vue.ls.get('CGRK_UI_V12')) {
        Vue.ls.remove(this.prefixNo)
        Vue.ls.set('CGRK_UI_V12', 1)
        this.initColumnsSetting()
      }
      this.initSystemConfig()
      this.initSupplier()
      this.getDepotData()
      this.initUser()
      this.initAccount()
      this.initQuickBtn()
      this.getDepotByCurrentUser()
      this.loadExpressCompanyOptions()
    },
    watch: {
      dataSource: {
        handler (list) {
          this.loadPoProgressForInList(list)
        }
      }
    },
    methods: {
      loadPoProgressForInList (list) {
        if (!Array.isArray(list) || list.length === 0) return
        const poNos = list.map(r => r && r.linkNumber).filter(Boolean)
        if (!poNos.length) return
        bomHttp.post('/api/erp-v2/purchase-orders/progress-batch', { po_nos: poNos }).then(res => {
          const prog = (res && res.data && res.data.progress) || {}
          list.forEach(row => {
            const p = row && row.linkNumber ? prog[row.linkNumber] : null
            if (p) {
              this.$set(row, '_poOrderedQty', Number(p.ordered_qty || 0))
              this.$set(row, '_poReceivedQty', Number(p.received_qty || 0))
              this.$set(row, '_poPendingQty', Number(p.pending_qty || 0))
            }
          })
        }).catch(() => {})
      },
      loadExpressCompanyOptions () {
        getAction('/platformConfig/getInfoByKey', { platformKey: 'express_company_list' }).then(res => {
          if (res && res.code === 200 && res.data && res.data.platformValue) {
            this.expressCompanyOptions = res.data.platformValue.split(',').map(s => s.trim()).filter(Boolean)
          }
        }).catch(() => {})
      },
      getAuditCheckboxProps (record) {
        return {
          props: {
            disabled: record.deleteFlag === '1' || String(record.status) === '1'
          }
        }
      },
      openBatchTrackingModal () {
        if (!this.selectedUnauditIds || this.selectedUnauditIds.length === 0) {
          this.$message.warning('请先勾选未审核的采购入库单（已审核单据不可覆盖物流）！')
          return
        }
        const first = (this.selectionRows && this.selectionRows.find(r => r && String(r.status) === '0')) || {}
        this.batchTrackingForm = {
          deliveryMethod: first.deliveryMethod || first.linkDeliveryMethod || 'EXPRESS',
          expressCompany: first.expressCompany || first.linkExpressCompany || undefined,
          trackingNo: first.trackingNo || first.linkTrackingNo || ''
        }
        this.batchTrackingModalVisible = true
      },
      confirmBatchTracking () {
        const targetIds = this.selectedUnauditIds
        if (!targetIds || targetIds.length === 0) return
        this.batchTrackingSaving = true
        postAction('/depotHead/batchUpdateInTracking', {
          ids: targetIds.join(','),
          deliveryMethod: this.batchTrackingForm.deliveryMethod || 'EXPRESS',
          expressCompany: this.batchTrackingForm.deliveryMethod === 'SELF_DELIVERY' ? '' : (this.batchTrackingForm.expressCompany || ''),
          trackingNo: this.batchTrackingForm.deliveryMethod === 'SELF_DELIVERY' ? '' : (this.batchTrackingForm.trackingNo || '')
        }).then(res => {
          if (res && res.code === 200) {
            this.$message.success(`已批量登记 ${targetIds.length} 条未审核采购入库单的物流信息`)
            this.batchTrackingModalVisible = false
            this.onClearSelected()
            this.loadData()
          } else {
            this.$message.warning((res && res.data && res.data.message) || '批量登记物流失败')
          }
        }).catch(() => this.$message.error('批量登记物流异常'))
          .finally(() => { this.batchTrackingSaving = false })
      },
      openBatchAuditModal () {
        if (!this.selectedUnauditIds || this.selectedUnauditIds.length === 0) {
          this.$message.warning('请先勾选未审核的采购入库单！')
          return
        }
        const validDepots = this.localDepotList
        let defaultId = undefined
        if (validDepots.length > 0) {
          const def = validDepots.find(d => d.isDefault)
          defaultId = def ? def.id : validDepots[0].id
        }
        this.batchAuditDecision = '1'
        this.batchAuditRejectReason = ''
        this.batchAuditDeliveryMethod = 'EXPRESS'
        this.batchAuditDepotId = defaultId
        this.batchAuditTrackingNo = ''
        this.batchAuditModalVisible = true
      },
      confirmBatchAudit () {
        const targetIds = this.selectedUnauditIds
        if (!targetIds || targetIds.length === 0) return
        const decision = this.batchAuditDecision || '1'
        const rejectReason = (this.batchAuditRejectReason || '').trim()
        if (decision === '4') {
          if (!rejectReason) {
            this.$message.warning('审核不通过时必须填写不通过原因！')
            return
          }
        } else if (!this.batchAuditDepotId) {
          this.$message.warning('请选择入库仓库！')
          return
        }
        const count = targetIds.length
        this.batchAuditSaving = true
        postAction(this.url.batchSetStatusUrl, {
          status: decision,
          ids: targetIds.join(','),
          auditRemark: decision === '4' ? rejectReason : '',
          deliveryMethod: decision === '1' ? this.batchAuditDeliveryMethod : undefined,
          depotId: decision === '1' ? this.batchAuditDepotId : undefined,
          actualTrackingNo: decision === '1' && this.batchAuditDeliveryMethod !== 'SELF_DELIVERY' ? (this.batchAuditTrackingNo || '').trim() : ''
        }).then(res => {
          if (res && res.code === 200) {
            this.$message.success(decision === '4' ? `已批量标记 ${count} 条采购入库单为审核不通过` : `已批量审核入库 ${count} 条单据并同步库存与上游采购订单状态`)
            this.batchAuditModalVisible = false
            this.onClearSelected()
            this.loadData()
          } else {
            this.$message.warning((res && res.data && res.data.message) || '批量审核入库失败')
          }
        }).catch(() => this.$message.error('批量审核入库异常'))
          .finally(() => { this.batchAuditSaving = false })
      },
      handleRowReturn (record) {
        if (!record || !record.id) return
        if (record.status !== '1') {
          this.$message.warning('仅已审核入库的单据支持发起退货！')
          return
        }
        getAction('/depotItem/getDetailList', {
          headerId: record.id,
          mpList: '',
          linkType: 'basic'
        }).then(res => {
          if (res && res.code === 200) {
            const transferParam = {
              list: (res.data && res.data.rows) || [],
              number: record.number,
              organId: record.organId,
              discount: record.discount != null ? record.discount : 0,
              discountMoney: record.discountMoney != null ? record.discountMoney : 0,
              deposit: 0,
              remark: record.remark,
              accountId: record.accountId
            }
            this.$refs.transferModalForm.action = 'add'
            this.$refs.transferModalForm.transferParam = transferParam
            this.$refs.transferModalForm.defaultDepotId = this.defaultDepotId
            this.$refs.transferModalForm.materialPriceTaxFlag = this.materialPriceTaxFlag
            this.$refs.transferModalForm.add()
            this.$refs.transferModalForm.title = '采购退货'
          } else {
            this.$message.warning((res && res.data && res.data.message) || '获取入库明细失败')
          }
        }).catch(() => this.$message.error('发起退货失败'))
      },
      openAuditModalFromDetail (record) {
        if (this.$refs.modalDetail) {
          this.$refs.modalDetail.close()
        }
        this.openAuditModal(record)
      },
      openAuditModal (record) {
        this.auditRecord = record
        let defaultId = record && record.depotId ? record.depotId : undefined
        const validDepots = this.localDepotList
        if (defaultId && !validDepots.some(d => d.id === defaultId)) {
          defaultId = undefined
        }
        if (!defaultId && validDepots.length > 0) {
          const def = validDepots.find(d => d.isDefault)
          defaultId = def ? def.id : validDepots[0].id
        }
        this.auditDecision = '1'
        this.auditRejectReason = ''
        this.auditDeliveryMethod = (record && (record.deliveryMethod || record.linkDeliveryMethod)) === 'SELF_DELIVERY' ? 'SELF_DELIVERY' : 'EXPRESS'
        this.auditDepotId = defaultId
        this.auditActualTrackingNo = (record && (record.trackingNo || record.linkTrackingNo)) ? String(record.trackingNo || record.linkTrackingNo) : ''
        this.auditTrackingDiffRemark = ''
        this.auditItems = []
        this.auditModalVisible = true
        this.loadAuditDepotLocations(defaultId)
        if (record && record.id) {
          this.auditItemsLoading = true
          getAction('/depotItem/getDetailList', { headerId: record.id, mpList: '', linkType: 'basic', isReadOnly: '1' })
            .then(res => {
              const rows = (res && res.code === 200 && res.data && res.data.rows) ? res.data.rows : []
              this.auditItems = rows
                .filter(r => r && r.id && r.barCode)
                .map(r => {
                  const qty = Math.max(1, Math.round(Number(r.operNumber || 0)))
                  return {
                    id: r.id,
                    materialId: r.materialId,
                    name: r.name || r.barCode,
                    standard: r.standard || '',
                    unit: r.unit || '',
                    planQty: qty,
                    actualQty: qty,
                    shelfPosition: r.position || undefined
                  }
                })
            })
            .finally(() => { this.auditItemsLoading = false })
        }
      },
      loadAuditDepotLocations (depotId) {
        if (!depotId) {
          this.auditDepotLocations = []
          return
        }
        bomHttp.get('/api/erp-v2/depot-locations', { params: { depot_id: depotId, enabled: '1' } })
          .then(r => { this.auditDepotLocations = (r && r.data && r.data.items) || [] })
          .catch(() => { this.auditDepotLocations = [] })
      },
      onAuditDepotChange (depotId) {
        this.loadAuditDepotLocations(depotId)
        ;(this.auditItems || []).forEach(it => {
          this.$set(it, 'shelfPosition', undefined)
        })
      },
      goLocationManage () {
        this.auditModalVisible = false
        this.$router.push({ path: '/warehouse/locations' })
      },
      confirmRowAudit () {
        if (!this.auditRecord || !this.auditRecord.id) return
        const decision = this.auditDecision || '1'
        const rejectReason = (this.auditRejectReason || '').trim()
        if (decision === '4') {
          if (!rejectReason) {
            this.$message.warning('审核不通过时必须填写不通过原因！')
            return
          }
        } else {
          if (!this.auditDepotId) {
            this.$message.warning('请选择入库仓库！')
            return
          }
          for (let i = 0; i < this.auditItems.length; i++) {
            const q = Number(this.auditItems[i].actualQty)
            if (!q || q <= 0) {
              this.$message.warning(`请填写「${this.auditItems[i].name}」有效的实收入仓数量！`)
              return
            }
          }
        }
        const itemQuantities = decision === '1'
          ? this.auditItems.map(it => ({ id: it.id, operNumber: Math.round(Number(it.actualQty)) }))
          : undefined
        this.auditSaving = true
        postAction(this.url.batchSetStatusUrl, {
          status: decision,
          ids: String(this.auditRecord.id),
          auditRemark: decision === '4' ? rejectReason : '',
          deliveryMethod: decision === '1' ? this.auditDeliveryMethod : undefined,
          depotId: decision === '1' ? this.auditDepotId : undefined,
          actualTrackingNo: decision === '1' && this.auditDeliveryMethod !== 'SELF_DELIVERY' ? (this.auditActualTrackingNo || '').trim() : '',
          trackingDiffRemark: decision === '1' && this.auditDeliveryMethod !== 'SELF_DELIVERY' && this.isTrackingMismatch ? (this.auditTrackingDiffRemark || '').trim() : '',
          itemQuantities: itemQuantities
        }).then(async res => {
          if (res && res.code === 200) {
            const shelfErrors = []
            if (decision === '1') {
              const tasks = (this.auditItems || [])
                .filter(it => (it.shelfPosition || '').trim() && it.materialId)
                .map(it => bomHttp.put('/api/erp-v2/materials/' + it.materialId + '/position', {
                  shelf_position: (it.shelfPosition || '').trim(),
                  depot_id: this.auditDepotId
                }).catch(err => {
                  const detail = (err && err.response && err.response.data && (err.response.data.detail || err.response.data.message)) || '货架绑定失败'
                  shelfErrors.push(`${it.name}: ${detail}`)
                }))
              if (tasks.length > 0) {
                await Promise.all(tasks)
              }
            }
            if (shelfErrors.length > 0) {
              this.$message.warning('入库已审核，但部分货架绑定失败：' + shelfErrors.join('；'))
            } else {
              this.$message.success(decision === '4' ? '已标记为审核不通过' : '已审核入库并同步仓库库存、货架位与上游采购订单状态')
            }
            this.auditModalVisible = false
            this.loadData()
          } else {
            this.$message.warning((res && res.data && res.data.message) || '操作失败')
          }
        }).catch(() => this.$message.error('审核入库异常'))
          .finally(() => { this.auditSaving = false })
      }
    }
  }
</script>
<style scoped>
  @import '~@assets/less/common.less'
</style>