<template>
  <a-row :gutter="24">
    <a-col :md="24">
      <a-card
        :bordered="false"
        style="height: calc(100vh - 96px); display: flex; flex-direction: column;"
        :bodyStyle="{ flex: 1, display: 'flex', flexDirection: 'column', padding: '14px 18px', overflow: 'hidden' }"
      >
        <!-- 筛选与操作栏 -->
        <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 10px; flex-shrink: 0;">
          <div style="display: flex; flex-wrap: wrap; gap: 8px; align-items: center;">
            <a-select v-model="filters.depot_id" allowClear placeholder="所属仓库（全部）" style="width: 175px;" @change="loadList">
              <a-select-option value="">全部仓库</a-select-option>
              <a-select-option v-for="d in depots" :key="d.id" :value="d.id">
                {{ d.name }}{{ d.depot_code ? (' [' + d.depot_code + ']') : '' }}
              </a-select-option>
            </a-select>
            <a-select v-model="filters.zone" allowClear showSearch placeholder="所属库区（全部）" style="width: 145px;" @change="loadList">
              <a-select-option value="">全部库区</a-select-option>
              <a-select-option v-for="z in zoneOptions" :key="z" :value="z">{{ z }}</a-select-option>
            </a-select>
            <a-select v-model="filters.enabled" allowClear placeholder="状态（全部）" style="width: 110px;" @change="loadList">
              <a-select-option value="">全部状态</a-select-option>
              <a-select-option value="1">启用</a-select-option>
              <a-select-option value="0">停用</a-select-option>
            </a-select>
            <a-input-search
              v-model="filters.q"
              placeholder="搜货架编码 / 备注"
              allowClear
              style="width: 200px;"
              @search="loadList"
            />
            <a-button icon="reload" @click="loadList">刷新</a-button>
          </div>
          <div style="display: flex; gap: 8px; flex-wrap: wrap;">
            <a-button type="primary" icon="plus" @click="openSingleModal(null)">新增货架</a-button>
            <a-button type="primary" ghost icon="appstore" @click="openBatchModal">批量生成货架</a-button>
            <a-button icon="tags" @click="openZoneManager">库区维护</a-button>
            <a-button icon="printer" @click="printSelectedLabels">
              打印货架贴纸{{ selectedRowKeys.length ? ' (' + selectedRowKeys.length + ')' : '' }}
            </a-button>
          </div>
        </div>

        <div class="loc-table-wrap" style="flex: 1; min-height: 0; overflow: hidden;">
          <a-table
            :columns="columns"
            :dataSource="locList"
            :loading="loading"
            rowKey="id"
            size="middle"
            bordered
            :rowSelection="{ selectedRowKeys: selectedRowKeys, onChange: onSelectChange }"
            :scroll="{ x: 1120, y: tableScrollY }"
            :pagination="{ pageSize: 20, showSizeChanger: true, pageSizeOptions: ['20', '50', '100', '200'], showTotal: t => '共 ' + t + ' 个货架位' }"
          >
            <span slot="depotSlot" slot-scope="t, r">
              <span>{{ t }}</span>
              <a-tag v-if="r.depot_code" style="margin-left: 4px; font-size: 11px;">{{ r.depot_code }}</a-tag>
            </span>
            <span slot="codeSlot" slot-scope="t">
              <a-tag color="geekblue" style="font-weight: 600; font-size: 13px;">{{ t }}</a-tag>
            </span>
            <span slot="structSlot" slot-scope="t, r">
              <span v-if="r.rack_no || r.level_no || r.slot_no">
                {{ [r.rack_no ? (r.rack_no + '架') : '', r.level_no ? (r.level_no + '层') : '', r.slot_no ? (r.slot_no + '位') : ''].filter(Boolean).join(' / ') }}
              </span>
              <span v-else style="color: #94a3b8;">-</span>
            </span>
            <span slot="usageSlot" slot-scope="t">
              <a-tag v-if="t === 'RECEIVING'" color="orange">待检暂存</a-tag>
              <a-tag v-else-if="t === 'DEFECTIVE'" color="red">不良品位</a-tag>
              <a-tag v-else color="blue">常规储位</a-tag>
            </span>
            <span slot="matCntSlot" slot-scope="t, r">
              <a v-if="Number(t || 0) > 0" style="font-weight: 600;" @click="openMaterialsDrawer(r)">{{ t }} 种（查看）</a>
              <span v-else style="color: #94a3b8;">空闲</span>
            </span>
            <span slot="stkSlot" slot-scope="t">
              <b>{{ Math.round(Number(t || 0)) }}</b>
            </span>
            <span slot="enSlot" slot-scope="t">
              <a-tag v-if="Number(t) === 1" color="green">启用</a-tag>
              <a-tag v-else>停用</a-tag>
            </span>
            <span slot="opSlot" slot-scope="t, r" style="white-space: nowrap;">
              <a @click="openMaterialsDrawer(r)">物料</a>
              <a-divider type="vertical" />
              <a @click="openSingleModal(r)">编辑</a>
              <a-divider type="vertical" />
              <a @click="printOneLabel(r)">贴纸</a>
              <a-divider type="vertical" />
              <a-popconfirm title="确定删除（失效）该货架位吗？" @confirm="() => removeLocation(r.id)">
                <a style="color: #ff4d4f;">删除</a>
              </a-popconfirm>
            </span>
          </a-table>
        </div>
      </a-card>
    </a-col>

    <!-- 新增 / 编辑单个货架弹窗 -->
    <a-modal
      :title="singleForm.id ? ('编辑货架 — ' + singleForm.location_code) : '新增货架 / 仓位'"
      :visible="singleVisible"
      :confirmLoading="saving"
      @ok="submitSingle"
      @cancel="singleVisible = false"
      okText="保存"
      cancelText="取消"
      :width="540"
    >
      <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 16 }">
        <a-form-item label="所属仓库" :required="true">
          <a-select v-model="singleForm.depot_id" :disabled="Boolean(singleForm.id)" placeholder="请选择所属仓库" @change="onSingleDepotChange">
            <a-select-option v-for="d in depots" :key="d.id" :value="d.id">
              {{ d.name }}{{ d.depot_code ? (' [' + d.depot_code + ']') : '' }}
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="所属库区" :required="true">
          <a-select v-model="singleForm.zone" showSearch placeholder="请选择标准库区">
            <div slot="dropdownRender" slot-scope="menu">
              <v-nodes :vnodes="menu" />
              <a-divider style="margin: 4px 0;" />
              <div style="padding: 4px 10px; cursor: pointer; color: #1890ff;" @mousedown="e => e.preventDefault()" @click="openZoneManager">
                <a-icon type="plus" /> 维护标准库区字典
              </div>
            </div>
            <a-select-option v-for="z in zoneOptions" :key="z" :value="z">{{ z }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="货架编码" :required="true">
          <a-input
            v-model="singleForm.location_code"
            :disabled="Boolean(singleForm.id)"
            :placeholder="'如 ' + (selectedSingleDepotCode || 'R01') + '-A01-1-01（同仓库唯一）'"
          />
        </a-form-item>
        <a-form-item label="架 / 层 / 位">
          <div style="display: flex; gap: 6px;">
            <a-input v-model="singleForm.rack_no" placeholder="架号 如A01" style="flex: 1;" />
            <a-input v-model="singleForm.level_no" placeholder="层号 如1" style="width: 82px;" />
            <a-input v-model="singleForm.slot_no" placeholder="位号 如01" style="width: 82px;" />
          </div>
        </a-form-item>
        <a-form-item label="货架用途">
          <a-radio-group v-model="singleForm.usage_type">
            <a-radio-button value="NORMAL">常规储位</a-radio-button>
            <a-radio-button value="RECEIVING">待检暂存</a-radio-button>
            <a-radio-button value="DEFECTIVE">不良品位</a-radio-button>
          </a-radio-group>
        </a-form-item>
        <a-form-item label="启用状态">
          <a-switch v-model="singleForm.enabledBool" checkedChildren="启用" unCheckedChildren="停用" />
        </a-form-item>
        <a-form-item label="备注">
          <a-input v-model="singleForm.remark" placeholder="选填" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 批量按规则生成货架弹窗 -->
    <a-modal
      title="批量按规则生成标准货架"
      :visible="batchVisible"
      :confirmLoading="saving"
      @ok="submitBatch"
      @cancel="batchVisible = false"
      okText="立即生成"
      cancelText="取消"
      :width="560"
    >
      <a-form :label-col="{ span: 6 }" :wrapper-col="{ span: 16 }">
        <a-form-item label="所属仓库" :required="true">
          <a-select v-model="batchForm.depot_id" placeholder="请选择所属仓库" @change="onBatchDepotChange">
            <a-select-option v-for="d in depots" :key="d.id" :value="d.id">
              {{ d.name }}{{ d.depot_code ? (' [' + d.depot_code + ']') : '' }}
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="仓库编码">
          <a-tag color="blue" style="font-size: 13px; font-weight: 600;">{{ selectedBatchDepotCode || '未设置' }}</a-tag>
          <span style="font-size: 12px; color: #64748b; margin-left: 6px;">自动取自「仓库列表」仓库编码作为货架前缀</span>
        </a-form-item>
        <a-form-item label="所属库区" :required="true">
          <a-select v-model="batchForm.zone" showSearch placeholder="请选择标准库区">
            <div slot="dropdownRender" slot-scope="menu">
              <v-nodes :vnodes="menu" />
              <a-divider style="margin: 4px 0;" />
              <div style="padding: 4px 10px; cursor: pointer; color: #1890ff;" @mousedown="e => e.preventDefault()" @click="openZoneManager">
                <a-icon type="plus" /> 维护标准库区字典
              </div>
            </div>
            <a-select-option v-for="z in zoneOptions" :key="z" :value="z">{{ z }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="货架号范围" :required="true">
          <div style="display: flex; gap: 8px; align-items: center;">
            <a-input v-model="batchForm.rack_prefix" placeholder="字母 如A" style="width: 72px;" />
            <a-input-number v-model="batchForm.rack_start" :min="1" :max="99" :precision="0" style="width: 82px;" />
            <span>至</span>
            <a-input-number v-model="batchForm.rack_end" :min="batchForm.rack_start || 1" :max="99" :precision="0" style="width: 82px;" />
          </div>
        </a-form-item>
        <a-form-item label="层数与位数" :required="true">
          <a-row :gutter="12">
            <a-col :span="12">
              <div style="display: flex; align-items: center; gap: 6px;">
                <span style="white-space: nowrap; color: #475569;">每架</span>
                <a-input-number v-model="batchForm.level_count" :min="1" :max="20" :precision="0" style="flex: 1;" />
                <span style="white-space: nowrap; color: #475569;">层</span>
              </div>
            </a-col>
            <a-col :span="12">
              <div style="display: flex; align-items: center; gap: 6px;">
                <span style="white-space: nowrap; color: #475569;">每层</span>
                <a-input-number v-model="batchForm.slot_count" :min="1" :max="50" :precision="0" style="flex: 1;" />
                <span style="white-space: nowrap; color: #475569;">位</span>
              </div>
            </a-col>
          </a-row>
        </a-form-item>
        <a-form-item label="货架用途">
          <a-radio-group v-model="batchForm.usage_type">
            <a-radio-button value="NORMAL">常规储位</a-radio-button>
            <a-radio-button value="RECEIVING">待检暂存</a-radio-button>
            <a-radio-button value="DEFECTIVE">不良品位</a-radio-button>
          </a-radio-group>
        </a-form-item>
        <a-alert
          type="info"
          show-icon
          style="margin: 0 24px 0 42px;"
          :message="'本次预计生成 ' + batchPreview.count + ' 个标准货架编码，示例：' + batchPreview.sample"
        />
      </a-form>
    </a-modal>

    <!-- 标准库区字典维护弹窗 -->
    <a-modal
      title="标准库区字典维护"
      :visible="zoneModalVisible"
      :zIndex="1200"
      :footer="null"
      @cancel="zoneModalVisible = false"
      :width="460"
    >
      <div style="display: flex; gap: 8px; margin-bottom: 14px;">
        <a-input v-model="newZoneName" placeholder="输入新库区名称（如：包材区 / 辅料区）" @keyup.enter.native="addZoneOption" />
        <a-button type="primary" :loading="zoneSaving" @click="addZoneOption">添加库区</a-button>
      </div>
      <div style="display: flex; flex-wrap: wrap; gap: 8px;">
        <a-tag
          v-for="z in zoneOptions"
          :key="z"
          closable
          color="blue"
          style="padding: 4px 10px; font-size: 13px;"
          @close="e => { e.preventDefault(); removeZoneOption(z) }"
        >
          {{ z }}
        </a-tag>
      </div>
      <div style="margin-top: 12px; font-size: 12px; color: #64748b;">
        说明：此处维护的标准库区会同步应用到所有仓库的货架建档与筛选下拉框。
      </div>
    </a-modal>

    <!-- 货架内物料详情抽屉 -->
    <a-drawer
      :title="drawerLoc ? ('货架物料明细 — ' + drawerLoc.location_code + '（' + drawerLoc.depot_name + '）') : '货架物料明细'"
      :visible="drawerVisible"
      :width="680"
      @close="drawerVisible = false"
    >
      <a-table
        :columns="matCols"
        :dataSource="drawerMaterials"
        :loading="drawerLoading"
        rowKey="id"
        size="small"
        bordered
        :pagination="{ pageSize: 20 }"
      >
        <span slot="depStkSlot" slot-scope="t"><b style="color: #1890ff;">{{ Math.round(Number(t || 0)) }}</b></span>
        <span slot="totStkSlot" slot-scope="t">{{ Math.round(Number(t || 0)) }}</span>
      </a-table>
    </a-drawer>
  </a-row>
</template>

<script>
import { getAction, postAction } from '@/api/manage'
import { bomErrMsg, bomHttp } from '@/utils/bomHttp'
import { printLocationLabels } from '@/utils/labelPrint'

const DEFAULT_ZONES = ['电子料区', '贴片料区', '结构包材区', '半成品区', '成品区', '待检区', '不良品区', '通用区']

export default {
  name: 'DepotLocationList',
  components: {
    VNodes: {
      functional: true,
      render: (h, ctx) => ctx.props.vnodes
    }
  },
  data () {
    return {
      loading: false,
      saving: false,
      depots: [],
      zoneOptions: DEFAULT_ZONES.slice(),
      zoneModalVisible: false,
      zoneSaving: false,
      newZoneName: '',
      locList: [],
      selectedRowKeys: [],
      selectedRows: [],
      filters: {
        depot_id: '',
        zone: '',
        enabled: '',
        q: ''
      },
      tableScrollY: 540,
      singleVisible: false,
      singleForm: {
        id: null,
        depot_id: undefined,
        location_code: '',
        zone: undefined,
        rack_no: '',
        level_no: '',
        slot_no: '',
        usage_type: 'NORMAL',
        enabledBool: true,
        remark: ''
      },
      batchVisible: false,
      batchForm: {
        depot_id: undefined,
        zone: undefined,
        rack_prefix: 'A',
        rack_start: 1,
        rack_end: 2,
        level_count: 4,
        slot_count: 5,
        usage_type: 'NORMAL'
      },
      drawerVisible: false,
      drawerLoading: false,
      drawerLoc: null,
      drawerMaterials: [],
      columns: [
        { title: '所属仓库', dataIndex: 'depot_name', width: 145, ellipsis: true, scopedSlots: { customRender: 'depotSlot' } },
        { title: '货架编码', dataIndex: 'location_code', width: 155, scopedSlots: { customRender: 'codeSlot' } },
        { title: '库区', dataIndex: 'zone', width: 110, ellipsis: true },
        { title: '架 / 层 / 位', key: 'struct', width: 140, scopedSlots: { customRender: 'structSlot' } },
        { title: '用途', dataIndex: 'usage_type', width: 95, align: 'center', scopedSlots: { customRender: 'usageSlot' } },
        { title: '存放物料', dataIndex: 'material_count', width: 105, align: 'center', scopedSlots: { customRender: 'matCntSlot' } },
        { title: '本仓在库总数', dataIndex: 'total_stock', width: 110, align: 'right', scopedSlots: { customRender: 'stkSlot' } },
        { title: '状态', dataIndex: 'enabled', width: 70, align: 'center', scopedSlots: { customRender: 'enSlot' } },
        { title: '备注', dataIndex: 'remark', width: 140, ellipsis: true },
        { title: '操作', key: 'op', width: 190, align: 'center', fixed: 'right', scopedSlots: { customRender: 'opSlot' } }
      ],
      matCols: [
        { title: '商品ID', dataIndex: 'id', width: 72, align: 'center', customRender: t => (t ? '#' + t : '-') },
        { title: '条码', dataIndex: 'bar_code', width: 120 },
        { title: '名称', dataIndex: 'name', width: 145, ellipsis: true },
        { title: '规格', dataIndex: 'standard', width: 140, ellipsis: true },
        { title: '单位', dataIndex: 'unit', width: 55, align: 'center' },
        { title: '本仓库存', dataIndex: 'depot_stock', width: 85, align: 'right', scopedSlots: { customRender: 'depStkSlot' } },
        { title: '总库存', dataIndex: 'total_stock', width: 80, align: 'right', scopedSlots: { customRender: 'totStkSlot' } }
      ]
    }
  },
  computed: {
    selectedBatchDepot () {
      return (this.depots || []).find(d => Number(d.id) === Number(this.batchForm.depot_id)) || null
    },
    selectedBatchDepotCode () {
      const d = this.selectedBatchDepot
      if (!d) return ''
      return (d.depot_code || '').trim().toUpperCase()
    },
    selectedSingleDepotCode () {
      const d = (this.depots || []).find(x => Number(x.id) === Number(this.singleForm.depot_id))
      return d ? (d.depot_code || '').trim().toUpperCase() : ''
    },
    batchPreview () {
      const s = Math.max(1, Number(this.batchForm.rack_start || 1))
      const e = Math.max(s, Number(this.batchForm.rack_end || s))
      const lv = Math.max(1, Number(this.batchForm.level_count || 1))
      const sl = Math.max(1, Number(this.batchForm.slot_count || 1))
      const count = (e - s + 1) * lv * sl
      const pfx = this.selectedBatchDepotCode || 'R01'
      const rp = (this.batchForm.rack_prefix || 'A').trim().toUpperCase()
      const mk = (r, l, k) => [pfx, `${rp}${String(r).padStart(2, '0')}`, String(l), String(k).padStart(2, '0')].filter(Boolean).join('-')
      return { count, sample: `${mk(s, 1, 1)} ~ ${mk(e, lv, sl)}` }
    }
  },
  created () {
    this.updateScrollY()
    this.loadDepots()
    this.loadZoneOptions()
    this.loadList()
  },
  mounted () {
    window.addEventListener('resize', this.updateScrollY)
  },
  beforeDestroy () {
    window.removeEventListener('resize', this.updateScrollY)
  },
  methods: {
    updateScrollY () {
      this.tableScrollY = Math.max(360, document.documentElement.clientHeight - 235)
    },
    onSelectChange (keys, rows) {
      this.selectedRowKeys = keys
      this.selectedRows = rows
    },
    suggestZoneByDepot (depotId) {
      const d = (this.depots || []).find(x => Number(x.id) === Number(depotId))
      const dt = (d && d.depot_type) || 'GENERAL'
      const map = { RAW: '电子料区', SEMI: '半成品区', FINISHED: '成品区', GENERAL: '通用区' }
      const target = map[dt] || '通用区'
      return this.zoneOptions.indexOf(target) > -1 ? target : (this.zoneOptions[0] || target)
    },
    loadDepots () {
      bomHttp.get('/api/erp-bom/depots').then(r => {
        const list = ((r && r.data && r.data.items) || []).filter(d => d.depot_type !== 'PLATFORM')
        this.depots = list
      }).catch(() => {})
    },
    loadZoneOptions () {
      getAction('/platformConfig/getInfoByKey', { platformKey: 'depot_zone_list' }).then(res => {
        if (res && res.code === 200 && res.data && res.data.platformValue) {
          const parsed = res.data.platformValue.split(',').map(s => s.trim()).filter(Boolean)
          if (parsed.length) this.zoneOptions = parsed
        }
      }).catch(() => {})
    },
    openZoneManager () {
      this.newZoneName = ''
      this.zoneModalVisible = true
    },
    saveZoneOptions (nextList) {
      this.zoneSaving = true
      return postAction('/platformConfig/updatePlatformConfigByKey', {
        platformKey: 'depot_zone_list',
        platformValue: nextList.join(',')
      }).then(res => {
        if (res && res.code === 200) {
          this.zoneOptions = nextList
          this.$message.success('库区字典已更新')
        } else {
          this.$message.warning((res && res.data && res.data.message) || '保存库区字典失败')
        }
      }).catch(() => this.$message.error('保存库区字典异常'))
        .finally(() => { this.zoneSaving = false })
    },
    addZoneOption () {
      const val = (this.newZoneName || '').trim()
      if (!val) return this.$message.warning('请输入库区名称')
      if (this.zoneOptions.indexOf(val) > -1) return this.$message.warning('该库区已存在')
      const nextList = [...this.zoneOptions, val]
      this.saveZoneOptions(nextList).then(() => { this.newZoneName = '' })
    },
    removeZoneOption (z) {
      if (this.zoneOptions.length <= 1) return this.$message.warning('至少保留一个标准库区')
      const nextList = this.zoneOptions.filter(x => x !== z)
      this.saveZoneOptions(nextList)
    },
    loadList () {
      this.loading = true
      const params = {}
      if (this.filters.depot_id) params.depot_id = this.filters.depot_id
      if (this.filters.zone) params.zone = this.filters.zone
      if (this.filters.enabled !== '' && this.filters.enabled !== undefined) params.enabled = this.filters.enabled
      if (this.filters.q) params.q = this.filters.q
      bomHttp.get('/api/erp-v2/depot-locations', { params })
        .then(r => {
          this.locList = (r && r.data && r.data.items) || []
        })
        .catch(e => this.$message.error(bomErrMsg(e, '加载货架列表失败')))
        .finally(() => { this.loading = false })
    },
    onSingleDepotChange (depotId) {
      if (!this.singleForm.id) {
        this.singleForm.zone = this.suggestZoneByDepot(depotId)
      }
    },
    onBatchDepotChange (depotId) {
      this.batchForm.zone = this.suggestZoneByDepot(depotId)
    },
    openSingleModal (row) {
      if (row) {
        this.singleForm = {
          id: row.id,
          depot_id: row.depot_id,
          location_code: row.location_code,
          zone: row.zone || undefined,
          rack_no: row.rack_no || '',
          level_no: row.level_no || '',
          slot_no: row.slot_no || '',
          usage_type: row.usage_type || 'NORMAL',
          enabledBool: Number(row.enabled) !== 0,
          remark: row.remark || ''
        }
      } else {
        const defDep = this.filters.depot_id || (this.depots[0] && this.depots[0].id) || undefined
        this.singleForm = {
          id: null,
          depot_id: defDep,
          location_code: '',
          zone: this.suggestZoneByDepot(defDep),
          rack_no: '',
          level_no: '',
          slot_no: '',
          usage_type: 'NORMAL',
          enabledBool: true,
          remark: ''
        }
      }
      this.singleVisible = true
    },
    submitSingle () {
      if (!this.singleForm.depot_id) return this.$message.warning('请选择所属仓库')
      if (!(this.singleForm.zone || '').trim()) return this.$message.warning('请选择所属库区')
      if (!(this.singleForm.location_code || '').trim()) return this.$message.warning('请输入货架编码')
      const payload = {
        depot_id: this.singleForm.depot_id,
        location_code: (this.singleForm.location_code || '').trim(),
        zone: (this.singleForm.zone || '').trim(),
        rack_no: (this.singleForm.rack_no || '').trim(),
        level_no: (this.singleForm.level_no || '').trim(),
        slot_no: (this.singleForm.slot_no || '').trim(),
        usage_type: this.singleForm.usage_type || 'NORMAL',
        enabled: this.singleForm.enabledBool ? 1 : 0,
        remark: (this.singleForm.remark || '').trim()
      }
      this.saving = true
      const req = this.singleForm.id
        ? bomHttp.put(`/api/erp-v2/depot-locations/${this.singleForm.id}`, payload)
        : bomHttp.post('/api/erp-v2/depot-locations', payload)
      req.then(() => {
        this.$message.success(this.singleForm.id ? '已更新货架信息' : '新增货架成功')
        this.singleVisible = false
        this.loadList()
      }).catch(e => {
        this.$message.error(bomErrMsg(e, '保存货架失败'))
      }).finally(() => {
        this.saving = false
      })
    },
    openBatchModal () {
      const defDep = this.filters.depot_id || (this.depots[0] && this.depots[0].id) || undefined
      this.batchForm.depot_id = defDep
      this.batchForm.zone = this.suggestZoneByDepot(defDep)
      this.batchVisible = true
    },
    submitBatch () {
      if (!this.batchForm.depot_id) return this.$message.warning('请选择所属仓库')
      if (!(this.batchForm.zone || '').trim()) return this.$message.warning('请选择所属库区')
      this.saving = true
      bomHttp.post('/api/erp-v2/depot-locations/batch-generate', this.batchForm)
        .then(r => {
          const d = (r && r.data) || {}
          this.$message.success(`批量生成完成：新增 ${d.created || 0} 个，已存在跳过 ${d.skipped || 0} 个`)
          this.batchVisible = false
          this.loadList()
        })
        .catch(e => this.$message.error(bomErrMsg(e, '批量生成失败')))
        .finally(() => { this.saving = false })
    },
    removeLocation (id) {
      bomHttp.delete(`/api/erp-v2/depot-locations/${id}`)
        .then(() => {
          this.$message.success('已删除（失效）该货架位')
          this.loadList()
        })
        .catch(e => this.$message.error(bomErrMsg(e, '删除失败')))
    },
    openMaterialsDrawer (row) {
      this.drawerLoc = row
      this.drawerMaterials = []
      this.drawerVisible = true
      this.drawerLoading = true
      bomHttp.get(`/api/erp-v2/depot-locations/${row.id}/materials`)
        .then(r => {
          this.drawerMaterials = (r && r.data && r.data.materials) || []
        })
        .catch(e => this.$message.error(bomErrMsg(e, '加载货架物料失败')))
        .finally(() => { this.drawerLoading = false })
    },
    printOneLabel (row) {
      if (!printLocationLabels([row])) {
        this.$message.warning('浏览器拦截了打印窗口，请允许弹窗后重试')
      }
    },
    printSelectedLabels () {
      const targets = this.selectedRows.length ? this.selectedRows : this.locList
      if (!targets.length) return this.$message.warning('没有可打印的货架数据')
      if (!printLocationLabels(targets)) {
        this.$message.warning('浏览器拦截了打印窗口，请允许弹窗后重试')
      }
    }
  }
}
</script>

<style scoped>
.loc-table-wrap >>> .ant-table-wrapper,
.loc-table-wrap >>> .ant-spin-nested-loading,
.loc-table-wrap >>> .ant-spin-container {
  height: 100%;
  display: flex;
  flex-direction: column;
}
.loc-table-wrap >>> .ant-table {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.loc-table-wrap >>> .ant-table-pagination.ant-pagination {
  margin: 10px 0 0 0;
  flex-shrink: 0;
}
</style>
