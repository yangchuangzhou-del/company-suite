<template>
  <a-row :gutter="24">
    <a-col :md="24">
      <a-card :style="cardStyle" :bordered="false">
        <!-- 查询区域 -->
        <div class="table-page-search-wrapper">
          <a-form layout="inline" @keyup.enter.native="searchQuery">
            <a-row :gutter="24">
              <a-col :md="5" :sm="24">
                <a-form-item label="类型" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-select v-model="queryParam.materialType" placeholder="请选择类型" @change="searchQuery">
                    <a-select-option value="PRODUCT">成品</a-select-option>
                    <a-select-option value="MATERIAL">原材料</a-select-option>
                    <a-select-option value="SEMI">半成品</a-select-option>
                    <a-select-option value="ALL">全部</a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
              <a-col :md="5" :sm="24">
                <a-form-item label="类别" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-tree-select
                    style="width:100%"
                    :dropdownStyle="{maxHeight:'200px',overflow:'auto'}"
                    allow-clear
                    :treeData="categoryTree"
                    v-model="queryParam.categoryId"
                    placeholder="请选择类别"
                  />
                </a-form-item>
              </a-col>
              <a-col :md="5" :sm="24">
                <a-form-item label="关键词" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="条码 / 名称 / 助记码" v-model="queryParam.materialParam" allowClear />
                </a-form-item>
              </a-col>
              <a-col :md="4" :sm="24">
                <a-form-item label="状态" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-select placeholder="全部状态" v-model="queryParam.enabled" allowClear @change="searchQuery">
                    <a-select-option value="1">启用</a-select-option>
                    <a-select-option value="0">禁用</a-select-option>
                  </a-select>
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
                  <a-form-item label="规格" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入规格" v-model="queryParam.standard" allowClear />
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="型号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入型号" v-model="queryParam.model" allowClear />
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="24">
                  <a-form-item label="品牌" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入品牌" v-model="queryParam.brand" allowClear />
                  </a-form-item>
                </a-col>
              </a-row>
            </template>
          </a-form>
        </div>
        <!-- 操作按钮区域 -->
        <div class="table-operator" style="margin-top: 5px">
          <a-button v-if="btnEnableList.indexOf(1)>-1" @click="handleAdd" type="primary" icon="plus">新增</a-button>
          <a-button v-if="btnEnableList.indexOf(3)>-1" @click="handleExportXls('商品信息')" icon="download">导出</a-button>
          <a-popover trigger="click" placement="right">
            <template slot="content">
              <a-checkbox-group @change="onColChange" v-model="settingDataIndex" :defaultValue="settingDataIndex">
                <a-row style="width: 420px">
                  <template v-for="item in defColumns">
                    <a-col :span="8" :key="item.dataIndex">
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
              <a @click="handleEdit(record)">编辑</a>
              <template v-if="btnEnableList.indexOf(1)>-1">
                <a-divider type="vertical" />
                <a @click="handleCopyAdd(record)">复制</a>
                <a-divider type="vertical" />
                <a @click="handleToggleEnabled(record)">{{ record.enabled ? '禁用' : '启用' }}</a>
                <a-divider type="vertical" />
                <a-popconfirm title="确定将此商品设为失效吗？" @confirm="() => handleDelete(record.id)">
                  <a style="color: #ff4d4f">失效</a>
                </a-popconfirm>
              </template>
            </span>
            <template slot="customPic" slot-scope="text, record">
              <a-popover placement="right" trigger="click">
                <template slot="content">
                  <img :src="getImgUrl(record.imgName, record.imgLarge)" width="500px" />
                </template>
                <div class="item-info" v-if="record.imgName">
                  <img :src="getImgUrl(record.imgName, record.imgSmall)" class="item-img" title="查看大图" />
                </div>
              </a-popover>
            </template>
            <template slot="customRenderStock" slot-scope="text, record">
              <a-tooltip :title="record.bigUnitStock">
                {{ text }}
              </a-tooltip>
            </template>
            <template slot="customRenderEnabled" slot-scope="enabled">
              <a-tag v-if="enabled" color="green">启用</a-tag>
              <a-tag v-else color="orange">禁用</a-tag>
            </template>
            <template slot="customRenderMaterialType" slot-scope="text">
              <a-tag v-if="text === 'MATERIAL'" color="blue">原材料</a-tag>
              <a-tag v-else-if="text === 'SEMI'" color="purple">半成品</a-tag>
              <a-tag v-else color="green">成品</a-tag>
            </template>
          </a-table>
        </div>
        <!-- table区域-end -->
        <material-modal ref="modalForm" @ok="modalFormOk"></material-modal>
      </a-card>
    </a-col>
  </a-row>
</template>
<script>
  import MaterialModal from './modules/MaterialModal'
  import { queryMaterialCategoryTreeList } from '@/api/api'
  import { postAction, getFileAccessHttpUrl } from '@/api/manage'
  import { JeecgListMixin } from '@/mixins/JeecgListMixin'
  import JEllipsis from '@/components/jeecg/JEllipsis'
  import Vue from 'vue'

  const COLUMNS_STORAGE_KEY = 'materialColumns_v3'

  export default {
    name: 'MaterialList',
    mixins: [JeecgListMixin],
    components: {
      MaterialModal,
      JEllipsis
    },
    data () {
      return {
        categoryTree: [],
        labelCol: { span: 5 },
        wrapperCol: { span: 18, offset: 1 },
        queryParam: {
          materialType: 'PRODUCT',
          categoryId: undefined,
          materialParam: '',
          standard: '',
          model: '',
          brand: '',
          enabled: undefined
        },
        urlPath: '/material/material',
        ipagination: {
          pageSizeOptions: ['10', '20', '30', '50', '100', '200']
        },
        settingDataIndex: [],
        columns: [],
        defDataIndex: [
          'mBarCode', 'materialType', 'name', 'standard', 'model',
          'categoryName', 'defaultSupplierName', 'unit', 'stock', 'purchaseDecimal', 'wholesaleDecimal',
          'enabled', 'action'
        ],
        defColumns: [
          { title: '图片', dataIndex: 'pic', width: 60, scopedSlots: { customRender: 'customPic' } },
          { title: '条码', dataIndex: 'mBarCode', width: 130 },
          { title: '类型', dataIndex: 'materialType', width: 80, align: 'center', scopedSlots: { customRender: 'customRenderMaterialType' } },
          { title: '名称', dataIndex: 'name', width: 180, ellipsis: true },
          { title: '规格', dataIndex: 'standard', width: 120, ellipsis: true },
          { title: '型号', dataIndex: 'model', width: 110, ellipsis: true },
          { title: '颜色', dataIndex: 'color', width: 70, ellipsis: true },
          { title: '品牌', dataIndex: 'brand', width: 100, ellipsis: true },
          { title: '类别', dataIndex: 'categoryName', width: 100, ellipsis: true },
          { title: '默认供应商', dataIndex: 'defaultSupplierName', width: 130, ellipsis: true },
          {
            title: '单位', dataIndex: 'unit', width: 85, ellipsis: true,
            customRender: function (t, r) {
              if (!r) return ''
              const name = t || r.unitName || ''
              return r.sku ? name + '[SKU]' : name
            }
          },
          { title: '库存', dataIndex: 'stock', width: 80, scopedSlots: { customRender: 'customRenderStock' } },
          { title: '成本价', dataIndex: 'purchaseDecimal', width: 85 },
          { title: '销售价', dataIndex: 'wholesaleDecimal', width: 85 },
          { title: '零售价', dataIndex: 'commodityDecimal', width: 85 },
          { title: '最低售价', dataIndex: 'lowDecimal', width: 85 },
          { title: '备注', dataIndex: 'remark', width: 120, ellipsis: true },
          { title: '状态', dataIndex: 'enabled', align: 'center', width: 70, scopedSlots: { customRender: 'customRenderEnabled' } },
          { title: '操作', dataIndex: 'action', align: 'center', width: 175, scopedSlots: { customRender: 'action' } }
        ],
        url: {
          list: '/material/list',
          delete: '/material/delete',
          exportXlsUrl: '/material/exportExcel',
          batchSetStatusUrl: '/material/batchSetStatus'
        }
      }
    },
    created() {
      this.initColumnsSetting()
      this.loadTreeData()
    },
    methods: {
      initColumnsSetting() {
        const columnsStr = Vue.ls.get(COLUMNS_STORAGE_KEY)
        if (columnsStr && columnsStr.indexOf(',') > -1) {
          this.settingDataIndex = columnsStr.split(',')
        } else {
          this.settingDataIndex = this.defDataIndex
        }
        this.columns = this.defColumns.filter(item => this.settingDataIndex.includes(item.dataIndex))
        this.pinActionColumnRight()
      },
      onColChange(checkedValues) {
        this.columns = this.defColumns.filter(item => checkedValues.includes(item.dataIndex))
        this.pinActionColumnRight()
        Vue.ls.set(COLUMNS_STORAGE_KEY, checkedValues.join())
      },
      handleRestDefault() {
        Vue.ls.remove(COLUMNS_STORAGE_KEY)
        this.initColumnsSetting()
      },
      loadTreeData() {
        queryMaterialCategoryTreeList({ id: '' }).then((res) => {
          if (res) {
            this.categoryTree = res
          }
        })
      },
      handleToggleEnabled(record) {
        const nextStatus = !record.enabled
        this.loading = true
        postAction(this.url.batchSetStatusUrl, { status: nextStatus, ids: String(record.id) }).then((res) => {
          if (res.code === 200) {
            this.$message.success(nextStatus ? '已启用' : '已禁用')
            this.loadData()
          } else {
            this.$message.warning((res.data && res.data.message) || '操作失败')
          }
        }).finally(() => {
          this.loading = false
        })
      },
      handleAdd() {
        this.$refs.modalForm.action = 'add'
        this.$refs.modalForm.add()
        this.$refs.modalForm.title = '新增'
        this.$refs.modalForm.disableSubmit = false
      },
      handleEdit(record) {
        this.$refs.modalForm.action = 'edit'
        this.$refs.modalForm.edit(record)
        this.$refs.modalForm.title = '编辑'
        this.$refs.modalForm.disableSubmit = false
        if (this.btnEnableList.indexOf(1) === -1) {
          this.$refs.modalForm.showOkFlag = false
        }
      },
      handleCopyAdd(record) {
        this.$refs.modalForm.action = 'copyAdd'
        this.$refs.modalForm.edit(record)
        this.$refs.modalForm.title = '复制新增'
        this.$refs.modalForm.disableSubmit = false
      },
      getImgUrl(imgName, type) {
        if (imgName && imgName.split(',')) {
          const prefix = type ? type + '/' : ''
          return getFileAccessHttpUrl('systemConfig/static/' + prefix + imgName.split(',')[0])
        }
        return ''
      },
      searchReset() {
        this.queryParam = {
          materialType: 'PRODUCT',
          categoryId: undefined,
          materialParam: '',
          standard: '',
          model: '',
          brand: '',
          enabled: undefined
        }
        this.loadData(1)
      }
    }
  }
</script>
<style scoped>
  @import '~@assets/less/common.less'
</style>
<style>
  .item-info {
    float: left;
    width: 38px;
    height: 38px;
    margin-left: 6px;
  }
  .item-img {
    cursor: pointer;
    position: static;
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
</style>
