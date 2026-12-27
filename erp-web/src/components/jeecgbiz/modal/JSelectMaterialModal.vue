<template>
  <a-modal
    :width="modalWidth"
    :visible="visible"
    :title="title"
    :wrapClassName="wrapClassNameInfo()"
    @ok="handleSubmit"
    @cancel="close"
    cancelText="关闭(ESC)"
    style="top:20px;height: 95%;"
  >
    <a-row :gutter="10" style="padding: 10px; margin: -10px">
      <a-col :md="24" :sm="24">
        <!-- 查询区域 -->
        <div class="table-page-search-wrapper">
          <a-form layout="inline" @keyup.enter.native="onSearch">
            <a-row :gutter="24">
              <a-col :md="5" :sm="8">
                <a-form-item label="关键词" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input ref="material" placeholder="条码、名称、助记码等" v-model="queryParam.q" allowClear></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="5" :sm="8">
                <a-form-item label="规格型号" :labelCol="labelCol" :wrapperCol="wrapperCol">
                  <a-input placeholder="请输入规格、型号" v-model="queryParam.standardOrModel" allowClear></a-input>
                </a-form-item>
              </a-col>
              <a-col :md="4" :sm="8">
                <a-form-item label="类型" :labelCol="{span: 6}" :wrapperCol="{span: 18}">
                  <a-select v-model="queryParam.materialType" placeholder="全部" @change="loadMaterialData(1)">
                    <a-select-option value="ALL">全部</a-select-option>
                    <a-select-option value="MATERIAL">原材料</a-select-option>
                    <a-select-option value="PRODUCT">成品</a-select-option>
                    <a-select-option value="SEMI">半成品</a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
              <a-col :md="4" :sm="8">
                <a-form-item :labelCol="{span: 6}" :wrapperCol="{span: 18}" label="仓库">
                  <a-select placeholder="选择仓库" v-model="queryParam.depotId" @change="onDepotChange"
                    :dropdownMatchSelectWidth="false" showSearch optionFilterProp="children" allow-clear>
                    <a-select-option v-for="(item,index) in depotList" :key="index" :value="item.id">
                      {{ item.depotName }}
                    </a-select-option>
                  </a-select>
                </a-form-item>
              </a-col>
              <span style="float: left;overflow: hidden;" class="table-page-search-submitButtons">
                <a-col :md="6" :sm="8">
                  <a-button type="primary" @click="loadMaterialData(1)">查询</a-button>
                  <a-button style="margin-left: 8px" @click="searchReset(1)">重置</a-button>
                  <a-tooltip title="没查询到，直接新增商品">
                    <a-button style="margin-left: 8px" @click="addMaterial">新增</a-button>
                  </a-tooltip>
                  <a @click="handleToggleSearch" style="margin-left: 8px">
                    {{ toggleSearchStatus ? '收起' : '展开' }}
                    <a-icon :type="toggleSearchStatus ? 'up' : 'down'"/>
                  </a>
                </a-col>
              </span>
            </a-row>
            <template v-if="toggleSearchStatus">
              <a-row :gutter="24">
                <a-col :md="6" :sm="8">
                  <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="类别">
                    <a-tree-select style="width:100%" :dropdownStyle="{maxHeight:'200px',overflow:'auto'}" allow-clear
                      :treeData="categoryTree" v-model="queryParam.categoryId" placeholder="请选择类别">
                    </a-tree-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="8">
                  <a-form-item :labelCol="labelCol" :wrapperCol="wrapperCol" label="供应商">
                    <a-select
                      placeholder="请选择默认供应商"
                      v-model="queryParam.defaultSupplierId"
                      showSearch
                      allowClear
                      optionFilterProp="children"
                      :dropdownMatchSelectWidth="false"
                      @change="loadMaterialData(1)"
                    >
                      <a-select-option v-for="sup in supplierList" :key="sup.id" :value="sup.id">
                        {{ sup.supplier }}
                      </a-select-option>
                    </a-select>
                  </a-form-item>
                </a-col>
                <a-col :md="6" :sm="8">
                  <a-form-item label="品牌" :labelCol="labelCol" :wrapperCol="wrapperCol">
                    <a-input placeholder="请输入品牌" v-model="queryParam.brand" allowClear></a-input>
                  </a-form-item>
                </a-col>
              </a-row>
            </template>
          </a-form>
          <a-table
            ref="table"
            :scroll="scrollTrigger"
            size="middle"
            rowKey="id"
            :columns="columns"
            :dataSource="dataSource"
            :pagination="ipagination"
            :rowSelection="{selectedRowKeys: selectedRowKeys, onChange: onSelectChange, type: getType}"
            :loading="loading"
            :customRow="rowAction"
            @change="handleTableChange">
            <template slot="customBarCode" slot-scope="text, record">
              <div :style="record.imgName ? 'float:left;line-height:30px' : 'float:left;'">{{ record.mBarCode }}</div>
              <a-popover placement="right" trigger="click">
                <template slot="content">
                  <img :src="getImgUrl(record.imgName, record.imgLarge)" width="500px" />
                </template>
                <div class="item-info" v-if="record.imgName">
                  <img :src="getImgUrl(record.imgName, record.imgSmall)" class="item-img" title="查看大图" />
                </div>
              </a-popover>
            </template>
          </a-table>
        </div>
      </a-col>
    </a-row>
    <material-modal ref="materialModalForm" @ok="modalFormOk"></material-modal>
  </a-modal>
</template>

<script>
  import { getAction, postAction, getFileAccessHttpUrl } from '@/api/manage'
  import { filterObj } from '@/utils/util'
  import { getMaterialBySelect, queryMaterialCategoryTreeList } from '@/api/api'
  import { JeecgListMixin } from '@/mixins/JeecgListMixin'
  import { mixinDevice } from '@/utils/mixin'

  export default {
    name: 'JSelectMaterialModal',
    mixins: [JeecgListMixin, mixinDevice],
    components: {
      MaterialModal: () => import('@/views/material/modules/MaterialModal')
    },
    props: ['rows', 'multi', 'barCode', 'defaultMaterialType'],
    data() {
      return {
        modalWidth: 1240,
        queryParam: {
          q: '',
          standardOrModel: '',
          materialType: 'ALL',
          depotId: undefined,
          categoryId: undefined,
          defaultSupplierId: undefined,
          brand: ''
        },
        labelCol: { xs: { span: 24 }, sm: { span: 5 } },
        wrapperCol: { xs: { span: 24 }, sm: { span: 18 } },
        categoryTree: [],
        supplierList: [],
        columns: [
          { dataIndex: 'mBarCode', title: '条码', width: 125, scopedSlots: { customRender: 'customBarCode' } },
          { dataIndex: 'name', title: '名称', width: 150, ellipsis: true },
          { dataIndex: 'standard', title: '规格', width: 150, ellipsis: true },
          { dataIndex: 'model', title: '型号', width: 100, ellipsis: true },
          { dataIndex: 'categoryName', title: '类别', width: 95, ellipsis: true },
          { dataIndex: 'defaultSupplierName', title: '默认供应商', width: 125, ellipsis: true },
          { dataIndex: 'brand', title: '品牌', width: 90, ellipsis: true },
          { dataIndex: 'unit', title: '单位', width: 70 },
          { dataIndex: 'sku', title: '多属性', width: 90, ellipsis: true },
          { dataIndex: 'stock', title: '库存', width: 75 },
          { dataIndex: 'purchaseDecimal', title: '成本价', width: 85 },
          { dataIndex: 'wholesaleDecimal', title: '销售价', width: 85 }
        ],
        scrollTrigger: {},
        dataSource: [],
        selectedRowKeys: [],
        selectMaterialRows: [],
        selectMaterialIds: [],
        title: '选择商品',
        ipagination: {
          current: 1,
          pageSize: 10,
          pageSizeOptions: ['10', '20', '30'],
          showTotal: (total, range) => range[0] + '-' + range[1] + ' 共' + total + '条',
          showQuickJumper: true,
          showSizeChanger: true,
          total: 0
        },
        isorter: {
          column: 'createTime',
          order: 'desc'
        },
        depotList: [],
        visible: false,
        form: this.$form.createForm(this),
        loading: false,
        disableMixinCreated: true
      }
    },
    computed: {
      getType: function () {
        return this.multi == true ? 'checkbox' : 'radio'
      }
    },
    watch: {
      barCode: {
        immediate: true,
        handler() {
          this.initBarCode()
        }
      }
    },
    created() {
      this.resetScreenSize()
    },
    methods: {
      initBarCode() {
        if (this.barCode) {
          this.$emit('initComp', this.barCode)
        } else {
          this.$emit('initComp', '')
        }
      },
      loadMaterialData(arg) {
        if (arg === 1) {
          this.ipagination.current = 1
        }
        this.loading = true
        const params = this.getQueryParams()
        getMaterialBySelect(params).then((res) => {
          if (res) {
            this.dataSource = res.rows || []
            this.ipagination.total = res.total || 0
            if (res.total === 1) {
              const row = this.dataSource[0]
              if (this.queryParam.q === row.mBarCode || this.queryParam.q === row.name || this.queryParam.q === row.mnemonic) {
                this.title = '选择商品【再次回车可以直接选中】'
                this.$nextTick(() => this.$refs.material && this.$refs.material.focus())
              } else {
                this.title = this.defaultMaterialType === 'MATERIAL' ? '选择原材料' : '选择商品'
              }
            } else {
              this.title = this.defaultMaterialType === 'MATERIAL' ? '选择原材料' : '选择商品'
            }
          }
          this.loading = false
          this.onClearSelected()
        })
      },
      loadTreeData() {
        queryMaterialCategoryTreeList({ id: '' }).then((res) => {
          if (res) this.categoryTree = res
        })
      },
      loadSupplierListData() {
        postAction('/supplier/findBySelect_sup', { limit: 500 }).then((res) => {
          if (Array.isArray(res)) this.supplierList = res
        })
      },
      resetScreenSize() {
        const viewWidth = document.documentElement.clientWidth || document.body.clientWidth || 1200
        const safeWidth = Math.min(Math.max(viewWidth - 48, 720), 1240)
        this.modalWidth = safeWidth + 'px'
        this.scrollTrigger = { x: 1180 }
      },
      showModal(barCode) {
        this.visible = true
        this.title = this.defaultMaterialType === 'MATERIAL' ? '选择原材料' : '选择商品'
        this.queryParam.q = barCode
        this.$set(this.queryParam, 'materialType', this.defaultMaterialType || 'ALL')
        this.$nextTick(() => this.$refs.material && this.$refs.material.focus())
        this.loadTreeData()
        this.loadSupplierListData()
        this.getDepotList()
        this.initDepotSelect()
        this.loadMaterialData(1)
        this.form.resetFields()
      },
      getQueryParams() {
        const param = Object.assign({}, this.queryParam, this.isorter)
        param.page = this.ipagination.current
        param.rows = this.ipagination.pageSize
        return filterObj(param)
      },
      searchReset(num) {
        if (num !== 0) {
          this.queryParam = {
            q: '',
            standardOrModel: '',
            materialType: this.defaultMaterialType || 'ALL',
            depotId: undefined,
            categoryId: undefined,
            defaultSupplierId: undefined,
            brand: ''
          }
          this.loadMaterialData(1)
        }
        this.selectedRowKeys = []
        this.selectMaterialIds = []
      },
      addMaterial() {
        this.$refs.materialModalForm.add()
        this.$refs.materialModalForm.title = '新增商品'
      },
      getImgUrl(imgName, type) {
        if (imgName && imgName.split(',')) {
          const prefix = type ? type + '/' : ''
          return getFileAccessHttpUrl('systemConfig/static/' + prefix + imgName.split(',')[0])
        }
        return ''
      },
      close() {
        this.searchReset(0)
        this.visible = false
      },
      handleTableChange(pagination, filters, sorter) {
        if (Object.keys(sorter).length > 0) {
          this.isorter.column = sorter.field
          this.isorter.order = sorter.order === 'ascend' ? 'asc' : 'desc'
        }
        this.ipagination = pagination
        this.loadMaterialData()
      },
      handleSubmit() {
        this.getSelectMaterialRows()
        if (this.selectMaterialRows.length > 0) {
          window.__jSelectMaterialDepotId = this.queryParam.depotId ? String(this.queryParam.depotId) : ''
          this.$emit('ok', this.selectMaterialRows, this.selectMaterialIds)
          this.searchReset(0)
          this.close()
        } else {
          this.$message.warning('请选择商品！')
        }
      },
      getSelectMaterialRows() {
        const dataSource = this.dataSource
        let materialIds = ''
        this.selectMaterialRows = []
        for (let i = 0, len = dataSource.length; i < len; i++) {
          if (this.selectedRowKeys.includes(dataSource[i].id)) {
            this.selectMaterialRows.push(dataSource[i])
            materialIds = materialIds + ',' + dataSource[i].mBarCode
          }
        }
        this.selectMaterialIds = materialIds.substring(1)
      },
      getDepotList() {
        getAction('/depot/findDepotByCurrentUser').then((res) => {
          if (res.code === 200) this.depotList = res.data || []
        })
      },
      initDepotSelect() {
        if (this.rows) {
          const parsed = JSON.parse(this.rows)
          if (parsed && parsed.depotId) {
            this.queryParam.depotId = parsed.depotId - 0
          }
        }
      },
      onDepotChange(value) {
        this.queryParam.depotId = value
      },
      onSelectChange(selectedRowKeys, selectionRows) {
        this.selectedRowKeys = selectedRowKeys
        this.selectionRows = selectionRows
      },
      onSearch() {
        if (this.dataSource && this.dataSource.length === 1) {
          const row = this.dataSource[0]
          if (this.queryParam.q === row.mBarCode || this.queryParam.q === row.name || this.queryParam.q === row.mnemonic) {
            this.selectedRowKeys = [row.id]
            this.handleSubmit()
            return
          }
        }
        this.loadMaterialData(1)
      },
      modalFormOk() {
        this.loadMaterialData()
      },
      rowAction(record) {
        return {
          on: {
            dblclick: () => {
              this.selectedRowKeys = [record.id]
              this.handleSubmit()
            }
          }
        }
      }
    }
  }
</script>

<style scoped>
  .ant-table-tbody .ant-table-row td {
    padding-top: 10px;
    padding-bottom: 10px;
  }
  .item-info {
    float: left;
    width: 30px;
    height: 30px;
    margin-left: 8px;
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
