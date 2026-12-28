<template>
  <j-modal
    :title="title"
    :width="width"
    :visible="visible"
    :confirmLoading="confirmLoading"
    v-bind:prefixNo="prefixNo"
    fullscreen
    switchFullscreen
    @cancel="handleCancel"
    :id="prefixNo"
    :style="modalStyle">
    <template slot="footer">
      <a-button key="back" @click="handleCancel">取消</a-button>
      <a-button type="primary" v-if="showOkFlag" :loading="confirmLoading" @click="handleOk">保存（Ctrl+S）</a-button>
    </template>
    <a-spin :spinning="confirmLoading">
      <a-form :form="form">
        <a-tabs v-model:activeKey="activeKey" size="small">
          <a-tab-pane key="1" tab="基本信息" id="materialHeadModal" forceRender>
            <a-row class="form-row" :gutter="24">
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="名称">
                  <a-input placeholder="请输入名称" v-decorator.trim="[ 'name', validatorRules.name ]" @change="handleNameChange" />
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="规格">
                  <a-input placeholder="请输入规格" v-decorator.trim="[ 'standard', validatorRules.standard ]" />
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="型号">
                  <a-input placeholder="请输入型号" v-decorator.trim="[ 'model', validatorRules.model ]" />
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="单位">
                  <div style="display:flex; align-items:center; gap:8px;">
                    <div style="flex:1; min-width:0;">
                      <a-select
                        v-if="!unitChecked"
                        placeholder="请选择单位"
                        showSearch
                        allowClear
                        optionFilterProp="children"
                        :dropdownMatchSelectWidth="false"
                        v-decorator="[ 'unit', validatorRules.unit ]"
                        @change="onlyUnitOnChange"
                      >
                        <div slot="dropdownRender" slot-scope="menu">
                          <v-nodes :vnodes="menu" />
                          <a-divider style="margin: 4px 0;" />
                          <div style="display:flex; padding: 4px 8px; gap: 4px;" @mousedown="e => e.preventDefault()">
                            <a-input size="small" v-model="customUnitInput" placeholder="自定义单位" @pressEnter="addCustomSingleUnit" />
                            <a-button size="small" type="primary" @click="addCustomSingleUnit">添加</a-button>
                          </div>
                        </div>
                        <a-select-option v-for="u in singleUnitOptions" :key="u" :value="u">
                          {{ u }}
                        </a-select-option>
                      </a-select>
                      <a-select
                        v-if="unitChecked"
                        placeholder="选择多单位"
                        v-decorator="[ 'unitId', validatorRules.unitId ]"
                        @change="manyUnitOnChange"
                        showSearch
                        optionFilterProp="children"
                        :dropdownMatchSelectWidth="false"
                      >
                        <div slot="dropdownRender" slot-scope="menu">
                          <v-nodes :vnodes="menu" />
                          <a-divider style="margin: 4px 0;" />
                          <div style="padding: 4px 8px; cursor: pointer;" @mousedown="e => e.preventDefault()" @click="addUnit">
                            <a-icon type="plus" /> 新增多单位
                          </div>
                        </div>
                        <a-select-option v-for="(item,index) in unitList" :key="index" :value="item.id">
                          {{ item.name }}
                        </a-select-option>
                      </a-select>
                    </div>
                    <a-checkbox style="white-space:nowrap; flex-shrink:0;" :checked="unitChecked" @change="unitOnChange">多单位</a-checkbox>
                  </div>
                </a-form-item>
              </a-col>
            </a-row>
            <a-row class="form-row" :gutter="24">
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="类型">
                  <a-select placeholder="请选择类型" v-decorator="[ 'materialType', { initialValue: 'PRODUCT' } ]" @change="onMaterialTypeChange">
                    <a-select-option value="PRODUCT">成品</a-select-option>
                    <a-select-option value="MATERIAL">原材料</a-select-option>
                    <a-select-option value="SEMI">半成品</a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="类别">
                  <a-tree-select
                    style="width:100%"
                    :dropdownStyle="{maxHeight:'200px',overflow:'auto'}"
                    allow-clear
                    :treeData="categoryTree"
                    v-decorator="[ 'categoryId' ]"
                    placeholder="请选择类别"
                  />
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="品牌">
                  <a-input placeholder="请输入品牌" v-decorator.trim="[ 'brand' ]" />
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="默认供应商">
                  <a-select
                    placeholder="请选择默认供应商"
                    showSearch
                    allowClear
                    optionFilterProp="children"
                    :dropdownMatchSelectWidth="false"
                    v-decorator="[ 'defaultSupplierId' ]"
                  >
                    <a-select-option v-for="sup in supplierList" :key="sup.id" :value="sup.id">
                      {{ sup.supplier }}
                    </a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
            </a-row>
            <a-row class="form-row" :gutter="24">
              <a-col :md="6" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="多属性">
                  <a-tooltip title="多属性商品仅支持单个单位，请勿勾选多单位；颜色、尺寸等变体维度均在此维护">
                    <a-select
                      mode="multiple"
                      v-decorator="[ 'manySku' ]"
                      showSearch
                      optionFilterProp="children"
                      placeholder="请选择多属性（可多选，最多3项）"
                      @change="onManySkuChange"
                      :disabled="attributeStatus"
                    >
                      <div slot="dropdownRender" slot-scope="menu">
                        <v-nodes :vnodes="menu" />
                        <a-divider style="margin: 4px 0;" />
                        <div style="display:flex; justify-content:space-between; align-items:center; padding: 4px 8px;" @mousedown="e => e.preventDefault()">
                          <a style="color:#1890ff; cursor:pointer;" @click="openQuickAddAttribute">
                            <a-icon type="plus" /> 快速新增属性
                          </a>
                          <a style="color:#64748b; cursor:pointer;" @click="initMaterialAttribute">
                            <a-icon type="reload" /> 刷新
                          </a>
                        </div>
                      </div>
                      <a-select-option v-for="(item,index) in materialAttributeList" :key="index" :value="item.value" :disabled="item.disabled">
                        {{ item.name }}
                      </a-select-option>
                    </a-select>
                  </a-tooltip>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24" v-if="manySkuSelected>=1">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" :label="skuOneTitle">
                  <a-select mode="multiple" v-decorator="[ 'skuOne' ]" showSearch optionFilterProp="children"
                    placeholder="请选择（可多选）" @select="onSkuChange" @deselect="onSkuOneDeSelect">
                    <div slot="dropdownRender" slot-scope="menu">
                      <v-nodes :vnodes="menu" />
                      <a-divider style="margin: 4px 0;" />
                      <div style="display:flex; padding: 4px 8px; gap: 4px;" @mousedown="e => e.preventDefault()">
                        <a-input size="small" v-model="quickSkuValue.skuOne" placeholder="补充新属性值" @pressEnter="quickAppendSkuValue(0)" />
                        <a-button size="small" type="primary" @click="quickAppendSkuValue(0)">添加</a-button>
                      </div>
                    </div>
                    <a-select-option v-for="(item,index) in skuOneList" :key="index" :value="item.value">
                      {{ item.name }}
                    </a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24" v-if="manySkuSelected>=2">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" :label="skuTwoTitle">
                  <a-select mode="multiple" v-decorator="[ 'skuTwo' ]" showSearch optionFilterProp="children"
                    placeholder="请选择（可多选）" @select="onSkuChange" @deselect="onSkuTwoDeSelect">
                    <div slot="dropdownRender" slot-scope="menu">
                      <v-nodes :vnodes="menu" />
                      <a-divider style="margin: 4px 0;" />
                      <div style="display:flex; padding: 4px 8px; gap: 4px;" @mousedown="e => e.preventDefault()">
                        <a-input size="small" v-model="quickSkuValue.skuTwo" placeholder="补充新属性值" @pressEnter="quickAppendSkuValue(1)" />
                        <a-button size="small" type="primary" @click="quickAppendSkuValue(1)">添加</a-button>
                      </div>
                    </div>
                    <a-select-option v-for="(item,index) in skuTwoList" :key="index" :value="item.value">
                      {{ item.name }}
                    </a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
              <a-col :md="6" :sm="24" v-if="manySkuSelected>=3">
                <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" :label="skuThreeTitle">
                  <a-select mode="multiple" v-decorator="[ 'skuThree' ]" showSearch optionFilterProp="children"
                    placeholder="请选择（可多选）" @select="onSkuChange" @deselect="onSkuThreeDeSelect">
                    <div slot="dropdownRender" slot-scope="menu">
                      <v-nodes :vnodes="menu" />
                      <a-divider style="margin: 4px 0;" />
                      <div style="display:flex; padding: 4px 8px; gap: 4px;" @mousedown="e => e.preventDefault()">
                        <a-input size="small" v-model="quickSkuValue.skuThree" placeholder="补充新属性值" @pressEnter="quickAppendSkuValue(2)" />
                        <a-button size="small" type="primary" @click="quickAppendSkuValue(2)">添加</a-button>
                      </div>
                    </div>
                    <a-select-option v-for="(item,index) in skuThreeList" :key="index" :value="item.value">
                      {{ item.name }}
                    </a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
            </a-row>
            <div style="margin-top:8px;" id="materialDetailModal">
              <j-editable-table
                ref="editableMeTable"
                :loading="meTable.loading"
                :columns="meTable.columns"
                :dataSource="meTable.dataSource"
                :height="300"
                :minWidth="900"
                :maxHeight="300"
                :rowNumber="true"
                :rowSelection="true"
                :actionButton="true"
                @valueChange="onValueChange"
                @added="onAdded"
                @deleted="onDeleted">
                <template #buttonAfter v-if="manySkuSelected > 0">
                  <a-button @click="batchSetPrice('purchase')">成本价-批量</a-button>
                  <a-button style="margin-left: 8px" @click="batchSetPrice('wholesale')">销售价-批量</a-button>
                  <a-button style="margin-left: 8px" @click="batchSetPrice('commodity')">零售价-批量</a-button>
                  <a-button style="margin-left: 8px" @click="batchSetPrice('low')">最低售价-批量</a-button>
                </template>
                <template v-slot:skuImgSlot="props">
                  <div style="display:flex; align-items:center; justify-content:center; gap:6px;">
                    <a-popover v-if="props.value" placement="right" trigger="hover">
                      <template slot="content">
                        <img :src="getSkuImgUrl(props.value)" style="max-width:260px; max-height:260px; border-radius:4px;" />
                      </template>
                      <img :src="getSkuImgUrl(props.value)" style="width:28px; height:28px; object-fit:cover; border-radius:4px; border:1px solid #e2e8f0; cursor:pointer;" />
                    </a-popover>
                    <a-upload
                      name="file"
                      :action="skuUploadAction"
                      :headers="skuUploadHeaders"
                      :data="{ biz: 'material' }"
                      :showUploadList="false"
                      :beforeUpload="beforeSkuImgUpload"
                      @change="info => onSkuImgUploadChange(info, props)"
                    >
                      <a style="font-size:12px;">{{ props.value ? '换图' : '上传' }}</a>
                    </a-upload>
                    <a v-if="props.value" style="font-size:12px; color:#ff4d4f;" @click="props.handleChange('')">删</a>
                  </div>
                </template>
              </j-editable-table>
              <batch-set-price-modal ref="priceModalForm" @ok="batchSetPriceModalFormOk"></batch-set-price-modal>
            </div>
            <a-row class="form-row" :gutter="24">
              <a-col :lg="24" :md="24" :sm="24">
                <a-form-item :labelCol="labelCol" :wrapperCol="{xs: { span: 24 },sm: { span: 24 }}" label="">
                  <a-textarea :rows="2" placeholder="请输入备注" v-decorator="[ 'remark' ]" style="margin-top:8px;" />
                </a-form-item>
              </a-col>
            </a-row>
          </a-tab-pane>
          <a-tab-pane key="2" tab="库存数量" forceRender>
            <div v-if="model && model.id" style="margin-bottom: 14px; padding: 12px 14px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px;">
              <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom: 8px;">
                <span style="font-weight: 600; color: #1e293b;">当前实时库存分布（商品ID: #{{ model.id }}）</span>
                <span style="font-size: 13px; color: #475569;">全仓合计实时库存：<b style="color:#1890ff; font-size:15px;">{{ Math.round(Number(liveStockBreakdown.total_stock || 0)) }}</b></span>
              </div>
              <a-row :gutter="12">
                <a-col :span="8">
                  <div style="font-size:12px; color:#64748b; margin-bottom:4px;">按仓库分布</div>
                  <div v-if="(liveStockBreakdown.by_depot || []).filter(d => Number(d.current_number || 0) !== 0).length">
                    <div v-for="d in liveStockBreakdown.by_depot.filter(x => Number(x.current_number || 0) !== 0)" :key="d.depot_id" style="display:flex; justify-content:space-between; padding:3px 0; border-bottom:1px dashed #e2e8f0; font-size:12px;">
                      <span>{{ d.depot_name }}</span>
                      <b style="color:#16a34a;">{{ Math.round(Number(d.current_number || 0)) }}</b>
                    </div>
                  </div>
                  <div v-else style="font-size:12px; color:#94a3b8;">暂无各仓实时库存</div>
                </a-col>
                <a-col :span="8">
                  <div style="font-size:12px; color:#64748b; margin-bottom:4px;">按货架分布</div>
                  <div v-if="(liveStockBreakdown.by_shelf || []).length">
                    <div v-for="s in liveStockBreakdown.by_shelf" :key="s.id" style="display:flex; justify-content:space-between; padding:3px 0; border-bottom:1px dashed #e2e8f0; font-size:12px;">
                      <span>
                        <a-tag color="blue" style="margin-right:4px; font-family:Consolas,monospace; font-size:11px;">{{ s.location_code }}</a-tag>
                        <span style="color:#64748b;">{{ s.depot_name }}</span>
                      </span>
                      <b>{{ Math.round(Number(s.qty || 0)) }}</b>
                    </div>
                  </div>
                  <div v-else style="font-size:12px; color:#94a3b8;">暂未登记分货架明细</div>
                </a-col>
                <a-col :span="8">
                  <div style="font-size:12px; color:#64748b; margin-bottom:4px;">按 SKU 分布</div>
                  <div v-if="(liveStockBreakdown.by_sku || []).length">
                    <div v-for="sk in liveStockBreakdown.by_sku" :key="sk.me_id" style="display:flex; justify-content:space-between; padding:3px 0; border-bottom:1px dashed #e2e8f0; font-size:12px;">
                      <span>{{ sk.bar_code }}<span v-if="sk.sku" style="color:#64748b; margin-left:4px;">({{ sk.sku }})</span></span>
                      <b>{{ Math.round(Number(sk.sku_stock || 0)) }}</b>
                    </div>
                  </div>
                  <div v-else style="font-size:12px; color:#94a3b8;">-</div>
                </a-col>
              </a-row>
            </div>
            <div style="font-size:12px; color:#64748b; margin-bottom:6px;">期初库存与安全库存设置（入库业务请走「入库记录」或「采购入库」）</div>
            <j-editable-table
              ref="editableDepotTable"
              :loading="depotTable.loading"
              :columns="depotTable.columns"
              :dataSource="depotTable.dataSource"
              :minWidth="800"
              :maxHeight="240"
              :rowNumber="true"
              :rowSelection="false"
              :actionButton="false"
            />
          </a-tab-pane>
          <a-tab-pane key="3" tab="图片信息" forceRender>
            <a-row class="form-row" :gutter="24" style="padding-top:20px">
              <a-col :lg="18" :md="18" :sm="24">
                <a-form-item :labelCol="{xs: { span: 24 },sm: { span: 3 }}" :wrapperCol="{xs: { span: 24 },sm: { span: 20 }}" label="图片信息">
                  <j-image-upload v-model="fileList" bizPath="material" text="上传" isMultiple :maxCount="10"></j-image-upload>
                </a-form-item>
              </a-col>
            </a-row>
            <a-row class="form-row" :gutter="24">
              <a-col :lg="18" :md="18" :sm="24">
                <a-form-item :labelCol="{xs: { span: 24 },sm: { span: 3 }}" :wrapperCol="{xs: { span: 24 },sm: { span: 20 }}" label="上传提示">
                  图片最多10张，且单张大小不超过10M
                </a-form-item>
              </a-col>
            </a-row>
          </a-tab-pane>
        </a-tabs>
      </a-form>
    </a-spin>
    <unit-modal ref="unitModalForm" @ok="unitModalFormOk"></unit-modal>
    <material-attribute-modal ref="attrModalForm" @ok="attrModalFormOk"></material-attribute-modal>
  </j-modal>
</template>
<script>
  import pick from 'lodash.pick'
  import BatchSetPriceModal from './BatchSetPriceModal'
  import MaterialAttributeModal from './MaterialAttributeModal'
  import UnitModal from '../../system/modules/UnitModal'
  import JEditableTable from '@/components/jeecg/JEditableTable'
  import { FormTypes, getRefPromise, VALIDATE_NO_PASSED, validateFormAndTables } from '@/utils/JEditableTableUtil'
  import {
    changeNameToPinYin,
    checkMaterial,
    checkMaterialBarCode,
    getMaterialAttributeNameList,
    getMaterialAttributeValueListById,
    getMaxBarCode,
    queryMaterialCategoryTreeList
  } from '@/api/api'
  import { autoJumpNextInput, removeByVal, addBigNumbers } from '@/utils/util'
  import { getAction, postAction, httpAction, getFileAccessHttpUrl } from '@/api/manage'
  import { ACCESS_TOKEN } from '@/store/mutation-types'
  import { bomHttp } from '@/utils/bomHttp'
  import JImageUpload from '@/components/jeecg/JImageUpload'
  import Vue from 'vue'

  export default {
    name: 'MaterialModal',
    components: {
      BatchSetPriceModal,
      MaterialAttributeModal,
      UnitModal,
      JImageUpload,
      JEditableTable,
      VNodes: {
        functional: true,
        render: (h, ctx) => ctx.props.vnodes
      }
    },
    data () {
      return {
        title: '操作',
        width: '1300px',
        visible: false,
        modalStyle: '',
        action: '',
        activeKey: '1',
        categoryTree: [],
        supplierList: [],
        unitList: [],
        customUnitInput: '',
        customSingleUnits: [],
        defaultSingleUnits: ['个', '套', '件', '只', '台', 'PCS', '盒', '箱', '包', '盘', '卷', '米', '千克', '克', '瓶', '支', '块', '张', '根', '条', '对', '组'],
        fileList: [],
        unitChecked: false,
        maxBarCodeInfo: '',
        meDeleteIdList: [],
        prefixNo: 'material',
        attributeStatus: false,
        materialAttributeList: [],
        skuOneTitle: '属性1',
        skuTwoTitle: '属性2',
        skuThreeTitle: '属性3',
        skuOneList: [],
        skuTwoList: [],
        skuThreeList: [],
        quickSkuValue: { skuOne: '', skuTwo: '', skuThree: '' },
        skuUploadAction: window._CONFIG['domianURL'] + '/systemConfig/upload',
        skuUploadHeaders: {},
        liveStockBreakdown: { total_stock: 0, by_depot: [], by_shelf: [], by_sku: [] },
        meOldDataSource: [],
        manySkuSelected: 0,
        model: {},
        showOkFlag: true,
        setTimeFlag: null,
        labelCol: { xs: { span: 24 }, sm: { span: 8 } },
        wrapperCol: { xs: { span: 24 }, sm: { span: 16 } },
        meTable: {
          loading: false,
          dataSource: [],
          columns: [
            {
              title: '条码', key: 'barCode', width: '16%', type: FormTypes.input, defaultValue: '', placeholder: '请输入${title}',
              validateRules: [
                { required: true, message: '${title}不能为空' },
                { pattern: /^.{4,40}$/, message: '长度为4到40位' },
                { handler: this.validateBarCode }
              ]
            },
            {
              title: '单位', key: 'commodityUnit', width: '10%', type: FormTypes.input, defaultValue: '', placeholder: '请输入${title}',
              validateRules: [{ required: true, message: '${title}不能为空' }]
            },
            {
              title: '多属性', key: 'sku', width: '18%', type: FormTypes.input, defaultValue: '', readonly: true, placeholder: '请输入${title}'
            },
            {
              title: 'SKU图片', key: 'skuImg', width: '12%', type: FormTypes.slot, slotName: 'skuImgSlot', defaultValue: ''
            },
            {
              title: '成本价', key: 'purchaseDecimal', width: '11%', type: FormTypes.inputNumber, defaultValue: '', placeholder: '请输入${title}'
            },
            {
              title: '销售价', key: 'wholesaleDecimal', width: '11%', type: FormTypes.inputNumber, defaultValue: '', placeholder: '请输入${title}'
            },
            {
              title: '零售价', key: 'commodityDecimal', width: '11%', type: FormTypes.inputNumber, defaultValue: '', placeholder: '请输入${title}'
            },
            {
              title: '最低售价', key: 'lowDecimal', width: '11%', type: FormTypes.inputNumber, defaultValue: '', placeholder: '请输入${title}'
            }
          ]
        },
        depotTable: {
          loading: false,
          dataSource: [],
          columns: [
            { title: '仓库', key: 'name', width: '25%', type: FormTypes.normal },
            { title: '期初库存数量', key: 'initStock', width: '25%', type: FormTypes.inputNumber, defaultValue: '', placeholder: '请输入${title}' },
            { title: '最低安全库存', key: 'lowSafeStock', width: '25%', type: FormTypes.inputNumber, defaultValue: '', placeholder: '请输入${title}' },
            { title: '最高安全库存', key: 'highSafeStock', width: '25%', type: FormTypes.inputNumber, defaultValue: '', placeholder: '请输入${title}' }
          ]
        },
        confirmLoading: false,
        form: this.$form.createForm(this),
        validatorRules: {
          name: {
            rules: [
              { required: true, message: '请输入名称!' },
              { max: 100, message: '长度请小于100个字符', trigger: 'blur' }
            ]
          },
          standard: {
            rules: [{ max: 100, message: '长度请小于100个字符', trigger: 'blur' }]
          },
          model: {
            rules: [{ max: 100, message: '长度请小于100个字符', trigger: 'blur' }]
          },
          unit: {
            rules: [{ required: true, message: '请选择单位!' }]
          },
          unitId: {
            rules: [{ required: true, message: '请选择多单位!' }]
          }
        },
        url: {
          add: '/material/add',
          edit: '/material/update',
          materialsExtendList: '/materialsExtend/getDetailList',
          depotWithStock: '/depot/getAllListWithStock'
        }
      }
    },
    computed: {
      singleUnitOptions () {
        const set = new Set(this.defaultSingleUnits)
        ;(this.customSingleUnits || []).forEach(u => { if (u) set.add(u) })
        ;(this.unitList || []).forEach(item => {
          if (item && item.basicUnit) set.add(String(item.basicUnit).trim())
          if (item && item.otherUnit && String(item.otherUnit).trim() !== '1') set.add(String(item.otherUnit).trim())
        })
        if (this.model && this.model.unit) {
          set.add(String(this.model.unit).trim())
        }
        return Array.from(set).filter(Boolean)
      }
    },
    created () {
      const realScreenWidth = window.screen.width
      this.width = realScreenWidth < 1500 ? '1150px' : '1300px'
      this.skuUploadHeaders = { 'X-Access-Token': Vue.ls.get(ACCESS_TOKEN) }
    },
    mounted() {
      document.getElementById(this.prefixNo).addEventListener('keydown', this.handleOkKey)
    },
    beforeDestroy() {
      const el = document.getElementById(this.prefixNo)
      if (el) el.removeEventListener('keydown', this.handleOkKey)
    },
    methods: {
      handleOkKey(e) {
        const key = window.event.keyCode ? window.event.keyCode : window.event.which
        if (key === 83 && e.ctrlKey) {
          this.handleOk()
          e.preventDefault()
        }
      },
      getAllTable() {
        return Promise.all([
          getRefPromise(this, 'editableMeTable'),
          getRefPromise(this, 'editableDepotTable')
        ])
      },
      add () {
        this.meTable.columns[2].type = FormTypes.hidden
        this.getAllTable().then(editableTables => {
          editableTables[0].add()
        })
        this.edit({})
      },
      edit (record) {
        const that = this
        this.form.resetFields()
        this.model = Object.assign({}, record)
        if (record.attribute) {
          const attrObj = JSON.parse(record.attribute)
          this.model.manySku = attrObj.manySku
          this.model.skuOne = attrObj.skuOne
          this.model.skuTwo = attrObj.skuTwo
          this.model.skuThree = attrObj.skuThree
        }
        this.activeKey = '1'
        this.manySkuSelected = 0
        this.maxBarCodeInfo = ''
        this.visible = true
        this.meDeleteIdList = []
        this.modalStyle = ''
        if (JSON.stringify(record) === '{}') {
          this.fileList = []
        } else if (this.action === 'edit') {
          setTimeout(() => { this.fileList = record.imgName }, 5)
        }
        this.$nextTick(() => {
          this.form.setFieldsValue(pick(
            this.model,
            'name', 'standard', 'unit', 'unitId', 'model', 'brand',
            'categoryId', 'materialType', 'defaultSupplierId', 'remark', 'manySku', 'skuOne', 'skuTwo', 'skuThree'
          ))
          autoJumpNextInput('materialHeadModal')
          autoJumpNextInput('materialDetailModal')
        })
        this.initMaterialAttribute()
        this.loadTreeData()
        this.loadSupplierListData()
        this.loadUnitListData()
        if (this.model.id) {
          this.unitChecked = !this.model.unit
          if (this.model.manySku) {
            this.attributeStatus = true
            setTimeout(() => { that.loadSkuList(that.model.manySku) }, 500)
          } else {
            this.attributeStatus = false
          }
          this.requestMeTableData(this.url.materialsExtendList, { materialId: this.model.id }, this.meTable)
          this.requestDepotTableData(this.url.depotWithStock, { mId: this.model.id }, this.depotTable)
          this.loadLiveStockBreakdown(this.model.id)
        } else {
          this.attributeStatus = false
          this.meTable.columns[2].readonly = true
          this.liveStockBreakdown = { total_stock: 0, by_depot: [], by_shelf: [], by_sku: [] }
          this.requestDepotTableData(this.url.depotWithStock, { mId: 0 }, this.depotTable)
        }
      },
      requestMeTableData(url, params, tab) {
        tab.loading = true
        getAction(url, params).then(res => {
          const rows = (res.data && res.data.rows) || []
          const hasSku = rows.some(r => r.sku)
          this.meTable.columns[2].type = hasSku ? FormTypes.input : FormTypes.hidden
          tab.dataSource = rows
          this.meOldDataSource = rows
          if (this.action === 'copyAdd') {
            getMaxBarCode({}).then((barRes) => {
              if (barRes && barRes.code === 200) {
                const maxBarCode = barRes.data.barCode
                tab.dataSource = rows.map((meInfo, i) => ({
                  ...meInfo,
                  barCode: addBigNumbers(maxBarCode, i + 1)
                }))
              }
            })
          }
        }).finally(() => {
          tab.loading = false
        })
      },
      requestDepotTableData(url, params, tab) {
        tab.loading = true
        getAction(url, params).then(res => {
          this._allDepotRows = res.data || []
          this.applyDepotFilterByMaterialType()
        }).finally(() => {
          tab.loading = false
        })
      },
      onMaterialTypeChange(val) {
        this.applyDepotFilterByMaterialType(val)
      },
      applyDepotFilterByMaterialType(explicitType) {
        const all = this._allDepotRows || []
        const mType = explicitType || (this.form ? this.form.getFieldValue('materialType') : null) || (this.model && this.model.materialType) || 'PRODUCT'
        if (mType === 'PRODUCT') {
          const finished = all.filter(d => {
            const dt = String(d.depotType || d.depot_type || '').toUpperCase()
            const nm = String(d.name || '')
            if (dt) return dt === 'FINISHED' || dt === 'PLATFORM'
            return nm.indexOf('成品') >= 0 || nm.indexOf('托管') >= 0
          })
          this.depotTable.dataSource = finished.length > 0 ? finished : all
        } else {
          this.depotTable.dataSource = all
        }
      },
      close () {
        this.$emit('close')
        this.visible = false
        this.modalStyle = ''
        this.unitChecked = false
        this.getAllTable().then(editableTables => {
          editableTables[0].initialize()
          editableTables[1].initialize()
        })
      },
      handleOk () {
        this.validateFields()
      },
      handleCancel () {
        this.close()
      },
      validateFields() {
        this.getAllTable().then(tables => {
          return validateFormAndTables(this.form, tables)
        }).then(allValues => {
          const formData = this.classifyIntoFormData(allValues)
          formData.sortList = []
          if (formData.unit === undefined) formData.unit = ''
          if (formData.unitId === undefined) formData.unitId = ''
          if (this.unitChecked) { formData.unit = '' } else { formData.unitId = '' }
          return this.requestAddOrEdit(formData)
        }).catch(e => {
          if (e.error === VALIDATE_NO_PASSED) {
            this.activeKey = e.index == null ? this.activeKey : (e.index + 1).toString()
          } else {
            console.error(e)
          }
        })
      },
      classifyIntoFormData(allValues) {
        const materialMain = Object.assign(this.model, allValues.formValue)
        return {
          ...materialMain,
          meList: allValues.tablesValue[0].values,
          stock: allValues.tablesValue[1].values
        }
      },
      requestAddOrEdit(formData) {
        if (this.action === 'copyAdd') {
          this.model.id = ''
          this.model.tenantId = ''
          formData.id = ''
          formData.tenantId = ''
        }
        if (formData.meList.length === 0) {
          this.$message.warning('抱歉，请输入条码信息！')
          return
        }
        if (formData.manySku && formData.manySku.length > 0 && formData.unitId) {
          this.$message.warning('抱歉，多属性商品不能勾选多单位，请切换为单个单位！')
          return
        }
        const param = {
          id: this.model.id ? this.model.id : 0,
          name: this.model.name,
          model: this.parseParam(this.model.model),
          color: this.parseParam(this.model.color),
          standard: this.parseParam(this.model.standard),
          mfrs: this.parseParam(this.model.mfrs),
          otherField1: this.parseParam(this.model.otherField1),
          otherField2: this.parseParam(this.model.otherField2),
          otherField3: this.parseParam(this.model.otherField3),
          unit: this.parseParam(this.model.unit),
          unitId: this.parseParam(this.model.unitId)
        }
        checkMaterial(param).then((res) => {
          if (res && res.code === 200) {
            if (res.data.status) {
              this.$message.warning('抱歉，该商品已存在！')
              return
            }
            let basicUnit = '', otherUnit = '', otherUnitTwo = '', otherUnitThree = ''
            if (formData.unitId) {
              const matched = this.unitList.find(u => u.id == formData.unitId)
              if (matched) {
                basicUnit = matched.basicUnit || ''
                otherUnit = matched.otherUnit || ''
                otherUnitTwo = matched.otherUnitTwo || ''
                otherUnitThree = matched.otherUnitThree || ''
              }
            }
            if (!formData.unit) {
              if (formData.meList.length < 2) {
                this.$message.warning('多单位的商品条码行数至少要有两行，请再新增一行条码信息！')
                return
              }
              if (formData.meList[0].commodityUnit != basicUnit) {
                this.$message.warning(`条码之后的单位填写有误，单位【${formData.meList[0].commodityUnit}】请修改为【${basicUnit}】！`)
                return
              }
              if (formData.meList[1].commodityUnit != otherUnit) {
                this.$message.warning(`条码之后的单位填写有误，单位【${formData.meList[1].commodityUnit}】请修改为【${otherUnit}】！`)
                return
              }
            }
            let skuCount = 0
            for (let i = 0; i < formData.meList.length; i++) {
              const commodityUnit = formData.meList[i].commodityUnit
              if (formData.unit) {
                if (commodityUnit != formData.unit) {
                  this.$message.warning(`条码之后的单位填写有误，单位【${commodityUnit}】请修改为【${formData.unit}】！`)
                  return
                }
              } else if (formData.unitId) {
                const allowed = [basicUnit, otherUnit, otherUnitTwo, otherUnitThree].filter(Boolean)
                if (!allowed.includes(commodityUnit)) {
                  this.$message.warning(`条码之后的单位填写有误，单位【${commodityUnit}】请修改为【${allowed.join('】或【')}】！`)
                  return
                }
              }
              if (formData.meList[i].sku) {
                skuCount++
              }
            }
            for (let i = 0; i < formData.stock.length; i++) {
              const depotStockObj = formData.stock[i]
              if (skuCount && depotStockObj.initStock && depotStockObj.initStock - 0) {
                this.$message.warning('抱歉，多属性商品不能录入期初库存，建议进行入库单据录入！')
                return
              }
              if (depotStockObj.lowSafeStock && depotStockObj.highSafeStock) {
                if (depotStockObj.lowSafeStock - 0 > depotStockObj.highSafeStock - 0) {
                  this.$message.warning(`抱歉，${depotStockObj.name}的最低安全库存大于最高安全库存！`)
                  return
                }
              }
            }
            if (this.fileList && this.fileList.length > 0) {
              formData.imgName = this.fileList
              if (this.fileList.split(',').length > 10) {
                this.$message.warning('抱歉，商品图片不能超过10张！')
                return
              }
            } else {
              formData.imgName = ''
            }
            formData.meDeleteIdList = this.meDeleteIdList
            const url = this.model.id ? this.url.edit : this.url.add
            const method = this.model.id ? 'put' : 'post'
            this.confirmLoading = true
            httpAction(url, formData, method).then((saveRes) => {
              if (saveRes.code === 200) {
                this.$emit('ok')
                this.confirmLoading = false
                this.close()
              } else {
                this.$message.warning((saveRes.data && saveRes.data.message) || '保存失败')
                this.confirmLoading = false
              }
            })
          }
        })
      },
      parseParam(param) {
        return param ? param : ''
      },
      validateBarCode(type, value, row, column, callback) {
        const params = {
          barCode: value,
          id: row.id.length >= 20 ? 0 : row.id
        }
        checkMaterialBarCode(params).then((res) => {
          if (res && res.code === 200) {
            if (!res.data.status) {
              callback(true)
            } else {
              callback(false, '该条码已经存在')
            }
          } else {
            callback(false, res.data)
          }
        })
      },
      loadTreeData() {
        queryMaterialCategoryTreeList({ id: '' }).then((res) => {
          if (res) this.categoryTree = res
        })
      },
      loadSupplierListData() {
        postAction('/supplier/findBySelect_sup', { limit: 500 }).then((res) => {
          if (Array.isArray(res)) {
            this.supplierList = res
          }
        })
      },
      loadUnitListData() {
        getAction('/unit/getAllList', { currentPage: 1, pageSize: 100 }).then((res) => {
          if (res) this.unitList = res.data || []
        })
      },
      onManySkuChange(value) {
        this.manySkuSelected = value.length
        this.materialAttributeList.forEach((item, index, array) => {
          const disabled = value.length >= 3 && value.indexOf(item.value) === -1
          Vue.set(array[index], 'disabled', disabled)
        })
        if (value.length <= 3) {
          const [skuOneId, skuTwoId, skuThreeId] = value
          this.materialAttributeList.forEach(item => {
            if (item.value === skuOneId) this.skuOneTitle = item.name
            if (item.value === skuTwoId) this.skuTwoTitle = item.name
            if (item.value === skuThreeId) this.skuThreeTitle = item.name
          })
          if (skuOneId) getMaterialAttributeValueListById({ id: skuOneId }).then(res => { this.skuOneList = res || [] })
          if (skuTwoId) getMaterialAttributeValueListById({ id: skuTwoId }).then(res => { this.skuTwoList = res || [] })
          if (skuThreeId) getMaterialAttributeValueListById({ id: skuThreeId }).then(res => { this.skuThreeList = res || [] })
        }
        this.meTable.columns[2].type = value.length > 0 ? FormTypes.input : FormTypes.hidden
        this.meTable.dataSource = []
      },
      loadSkuList(value) {
        this.manySkuSelected = value.length
        if (value.length <= 3) {
          const [skuOneId, skuTwoId, skuThreeId] = value
          this.materialAttributeList.forEach(item => {
            if (item.value === skuOneId) this.skuOneTitle = item.name
            if (item.value === skuTwoId) this.skuTwoTitle = item.name
            if (item.value === skuThreeId) this.skuThreeTitle = item.name
          })
          if (skuOneId) {
            getMaterialAttributeValueListById({ id: skuOneId }).then(res => {
              this.skuOneList = res || []
              this.form.setFieldsValue(pick(this.model, 'skuOne'))
            })
          }
          if (skuTwoId) {
            getMaterialAttributeValueListById({ id: skuTwoId }).then(res => {
              this.skuTwoList = res || []
              this.form.setFieldsValue(pick(this.model, 'skuTwo'))
            })
          }
          if (skuThreeId) {
            getMaterialAttributeValueListById({ id: skuThreeId }).then(res => {
              this.skuThreeList = res || []
              this.form.setFieldsValue(pick(this.model, 'skuThree'))
            })
          }
        }
      },
      onSkuChange() {
        this.autoSkuList(
          this.form.getFieldValue('skuOne'),
          this.form.getFieldValue('skuTwo'),
          this.form.getFieldValue('skuThree')
        )
      },
      onSkuOneDeSelect(value) {
        const skuOneData = this.form.getFieldValue('skuOne')
        removeByVal(skuOneData, value)
        this.autoSkuList(skuOneData, this.form.getFieldValue('skuTwo'), this.form.getFieldValue('skuThree'))
      },
      onSkuTwoDeSelect(value) {
        const skuTwoData = this.form.getFieldValue('skuTwo')
        removeByVal(skuTwoData, value)
        this.autoSkuList(this.form.getFieldValue('skuOne'), skuTwoData, this.form.getFieldValue('skuThree'))
      },
      onSkuThreeDeSelect(value) {
        const skuThreeData = this.form.getFieldValue('skuThree')
        removeByVal(skuThreeData, value)
        this.autoSkuList(this.form.getFieldValue('skuOne'), this.form.getFieldValue('skuTwo'), skuThreeData)
      },
      autoSkuList(skuOneData, skuTwoData, skuThreeData) {
        const unit = this.form.getFieldValue('unit')
        const skuArr = [skuOneData, skuTwoData, skuThreeData].filter(arr => arr && arr.length > 0)
        const barCodeSku = []
        if (skuArr.length === 1) {
          skuArr[0].forEach(a => barCodeSku.push(a))
        } else if (skuArr.length === 2) {
          skuArr[0].forEach(a => skuArr[1].forEach(b => barCodeSku.push(`${a}/${b}`)))
        } else if (skuArr.length === 3) {
          skuArr[0].forEach(a => skuArr[1].forEach(b => skuArr[2].forEach(c => barCodeSku.push(`${a}/${b}/${c}`))))
        }
        getMaxBarCode({}).then((res) => {
          if (res && res.code === 200) {
            let k = 0
            const maxBarCode = res.data.barCode
            this.meTable.dataSource = barCodeSku.map(sku => {
              const old = this.meOldDataSource.find(item => item.sku === sku)
              if (old) {
                return {
                  id: old.id,
                  barCode: old.barCode,
                  commodityUnit: unit,
                  sku,
                  skuImg: old.skuImg || '',
                  purchaseDecimal: old.purchaseDecimal,
                  commodityDecimal: old.commodityDecimal,
                  wholesaleDecimal: old.wholesaleDecimal,
                  lowDecimal: old.lowDecimal
                }
              }
              k += 1
              return { barCode: addBigNumbers(maxBarCode, k), commodityUnit: unit, sku, skuImg: '' }
            })
          }
        })
      },
      onAdded(event) {
        const { row, target } = event
        const unit = this.unitChecked ? '' : (this.form.getFieldValue('unit') || '')
        if (this.maxBarCodeInfo === '') {
          getMaxBarCode({}).then((res) => {
            if (res && res.code === 200) {
              this.maxBarCodeInfo = addBigNumbers(res.data.barCode, 1)
              target.setValues([{ rowKey: row.id, values: { barCode: this.maxBarCodeInfo, commodityUnit: unit } }])
            }
          })
        } else {
          this.maxBarCodeInfo = addBigNumbers(this.maxBarCodeInfo, 1)
          target.setValues([{ rowKey: row.id, values: { barCode: this.maxBarCodeInfo, commodityUnit: unit } }])
        }
      },
      onDeleted(value) {
        this.meDeleteIdList = value
      },
      onValueChange(event) {
        const { row, column } = event
        if (['purchaseDecimal', 'commodityDecimal', 'wholesaleDecimal', 'lowDecimal'].includes(column.key)) {
          this.changeDecimalByValue(row)
        }
      },
      changeDecimalByValue(row) {
        const matched = this.unitList.find(u => u.id === this.form.getFieldValue('unitId'))
        if (!matched || row.commodityUnit !== matched.basicUnit) return
        const { ratio = 1, otherUnitTwo, ratioTwo = 1, otherUnitThree, ratioThree = 1 } = matched
        this.$refs.editableMeTable.getValues((error, values) => {
          if (!values || !values.length) return
          const base = values[0]
          const fields = ['purchaseDecimal', 'commodityDecimal', 'wholesaleDecimal', 'lowDecimal']
          for (let i = 1; i < values.length; i++) {
            const curRatio = (otherUnitTwo && i === 2) ? ratioTwo : ((otherUnitThree && i === 3) ? ratioThree : ratio)
            fields.forEach(f => {
              if (base[f]) values[i][f] = (base[f] * curRatio).toFixed(2)
            })
          }
          this.meTable.dataSource = values
        })
      },
      batchSetPrice(type) {
        this.$refs.priceModalForm.add(type)
        this.$refs.priceModalForm.disableSubmit = false
      },
      batchSetPriceModalFormOk(price, batchType) {
        const arr = this.meTable.dataSource
        if (arr.length === 0) {
          this.$message.warning('请先录入条码、单位等信息！')
          return
        }
        const fieldMap = {
          purchase: 'purchaseDecimal',
          commodity: 'commodityDecimal',
          wholesale: 'wholesaleDecimal',
          low: 'lowDecimal'
        }
        const field = fieldMap[batchType]
        this.meTable.dataSource = arr.map(item => ({
          ...item,
          ...(field ? { [field]: price - 0 } : {})
        }))
      },
      initMaterialAttribute() {
        return getMaterialAttributeNameList().then((res) => {
          if (res) {
            const cur = this.form.getFieldValue('manySku') || []
            this.materialAttributeList = res.map(item => ({
              ...item,
              disabled: cur.length >= 3 && cur.indexOf(item.value) === -1
            }))
          }
          return this.materialAttributeList
        })
      },
      openQuickAddAttribute() {
        this.$refs.attrModalForm.add()
        this.$refs.attrModalForm.title = '快速新增多属性'
        this.$refs.attrModalForm.isReadOnly = false
      },
      attrModalFormOk(createdData) {
        const createdName = createdData && createdData.attributeName ? String(createdData.attributeName).trim() : ''
        this.initMaterialAttribute().then((list) => {
          if (!createdName || !Array.isArray(list)) return
          const matched = list.find(item => item.name === createdName)
          if (!matched) return
          const cur = Array.isArray(this.form.getFieldValue('manySku')) ? [...this.form.getFieldValue('manySku')] : []
          if (!this.attributeStatus && cur.length < 3 && cur.indexOf(matched.value) === -1) {
            cur.push(matched.value)
            this.form.setFieldsValue({ manySku: cur })
            this.onManySkuChange(cur)
          }
          this.$message.success(`已新增并加载属性「${createdName}」`)
        })
      },
      quickAppendSkuValue(slotIdx) {
        const fieldKeys = ['skuOne', 'skuTwo', 'skuThree']
        const listKeys = ['skuOneList', 'skuTwoList', 'skuThreeList']
        const fieldKey = fieldKeys[slotIdx]
        const listKey = listKeys[slotIdx]
        const rawVal = (this.quickSkuValue[fieldKey] || '').trim()
        if (!rawVal) return
        const manySku = this.form.getFieldValue('manySku') || []
        const attrId = manySku[slotIdx]
        if (!attrId) return
        postAction('/materialAttribute/appendValue', { id: Number(attrId), value: rawVal }).then((res) => {
          if (res && res.code === 200) {
            const rows = (res.data && res.data.rows) || []
            this[listKey] = rows
            this.quickSkuValue[fieldKey] = ''
            const curSelected = Array.isArray(this.form.getFieldValue(fieldKey)) ? [...this.form.getFieldValue(fieldKey)] : []
            if (curSelected.indexOf(rawVal) === -1) {
              curSelected.push(rawVal)
              this.form.setFieldsValue({ [fieldKey]: curSelected })
              this.onSkuChange()
            }
            this.$message.success(`已补充属性值「${rawVal}」`)
          } else {
            this.$message.warning((res && res.data && res.data.message) || '补充属性值失败')
          }
        })
      },
      handleNameChange(e) {
        const val = e.target.value
        if (val) {
          if (this.setTimeFlag != null) clearTimeout(this.setTimeFlag)
          this.setTimeFlag = setTimeout(() => {
            changeNameToPinYin({ name: val }).then((res) => {
              if (res && res.code === 200) {
                this.model.mnemonic = res.data
              }
            })
          }, 500)
        } else {
          this.model.mnemonic = ''
        }
      },
      onlyUnitOnChange(val) {
        const unitVal = (val && val.target) ? val.target.value : (val || '')
        this.$refs.editableMeTable.getValues((error, values) => {
          this.meTable.dataSource = (values || []).map(m => ({ ...m, commodityUnit: unitVal }))
        })
      },
      addCustomSingleUnit() {
        const val = (this.customUnitInput || '').trim()
        if (!val) return
        if (this.customSingleUnits.indexOf(val) === -1 && this.defaultSingleUnits.indexOf(val) === -1) {
          this.customSingleUnits.push(val)
        }
        this.form.setFieldsValue({ unit: val })
        this.onlyUnitOnChange(val)
        this.customUnitInput = ''
      },
      manyUnitOnChange(value) {
        const matched = this.unitList.find(u => u.id === value)
        if (!matched) return
        const { basicUnit, otherUnit, ratio = 1, otherUnitTwo, ratioTwo = 1, otherUnitThree, ratioThree = 1 } = matched
        this.$refs.editableMeTable.getValues((error, values) => {
          if (!values || !values.length) return
          const base = values[0]
          base.commodityUnit = basicUnit
          const fields = ['purchaseDecimal', 'commodityDecimal', 'wholesaleDecimal', 'lowDecimal']
          for (let i = 1; i < values.length; i++) {
            const curRatio = (otherUnitTwo && i === 2) ? ratioTwo : ((otherUnitThree && i === 3) ? ratioThree : ratio)
            values[i].commodityUnit = (otherUnitTwo && i === 2) ? otherUnitTwo : ((otherUnitThree && i === 3) ? otherUnitThree : otherUnit)
            fields.forEach(f => {
              if (base[f]) values[i][f] = (base[f] * curRatio).toFixed(2)
            })
          }
          this.meTable.dataSource = values
        })
      },
      unitOnChange(e) {
        this.unitChecked = e.target.checked
      },
      addUnit() {
        this.$refs.unitModalForm.add()
        this.$refs.unitModalForm.title = '新增多单位'
        this.$refs.unitModalForm.disableSubmit = false
      },
      unitModalFormOk() {
        this.loadUnitListData()
      },
      async loadLiveStockBreakdown(materialId) {
        try {
          const res = await bomHttp.get(`/api/erp-v2/materials/${materialId}/stock-breakdown`)
          this.liveStockBreakdown = (res && res.data) || { total_stock: 0, by_depot: [], by_shelf: [], by_sku: [] }
        } catch (e) {
          this.liveStockBreakdown = { total_stock: 0, by_depot: [], by_shelf: [], by_sku: [] }
        }
      },
      getSkuImgUrl(path) {
        if (!path) return ''
        return getFileAccessHttpUrl('systemConfig/static/' + String(path).split(',')[0])
      },
      beforeSkuImgUpload(file) {
        if (!file || !file.type || file.type.indexOf('image') < 0) {
          this.$message.warning('请上传图片文件')
          return false
        }
        if (file.size > 10 * 1024 * 1024) {
          this.$message.warning('SKU图片大小不能超过10M')
          return false
        }
        return true
      },
      onSkuImgUploadChange(info, slotProps) {
        if (info && info.file && info.file.status === 'done') {
          const resp = info.file.response
          if (resp && resp.code === 200 && resp.data) {
            slotProps.handleChange(resp.data)
            this.$message.success('SKU图片上传成功')
          } else {
            this.$message.warning((resp && resp.data) || 'SKU图片上传失败')
          }
        } else if (info && info.file && info.file.status === 'error') {
          this.$message.error('SKU图片上传异常')
        }
      }
    }
  }
</script>
<style scoped>
  .input-table {
    width: 100%;
    max-width: 100%;
  }
</style>
