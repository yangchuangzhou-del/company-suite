<template>
  <a-row :gutter="16">
    <!-- 左侧：物料中心列表 -->
    <a-col :md="12" :sm="24">
      <a-card :bordered="false" title="物料中心">
        <div style="display: flex; gap: 8px; margin-bottom: 10px; align-items: center; flex-wrap: wrap;">
          <a-input-search
            v-model="matQuery"
            placeholder="搜名称 / 规格 / 供应商 / 品牌 / 货架位"
            allowClear
            style="flex: 1; min-width: 180px;"
            @search="loadMaterials"
          />
          <span style="font-size: 12px; color: #94a3b8;">仓库与货架由「仓库管理」统一维护</span>
        </div>

        <a-table
          :columns="matCols"
          :dataSource="materials"
          :loading="matsLoading"
          rowKey="id"
          size="small"
          bordered
          :scroll="{ x: 580 }"
          :customRow="customMatRow"
          :rowClassName="r => (activeDetail && activeDetail.material.id === r.id ? 'mat-row-active' : '')"
          :pagination="{ pageSize: 10, showSizeChanger: true, pageSizeOptions: ['10', '20', '50', '100'], size: 'small', showTotal: t => '共 ' + t + ' 条' }"
        >
          <div slot="specSlot" slot-scope="t, r">
            <div style="font-weight: 500; color: #1e293b;">{{ r.spec || r.part_name || '-' }}</div>
            <div style="font-size: 11px; color: #64748b;">
              <span v-if="r.part_name && r.spec && r.part_name !== r.spec" style="margin-right: 6px;">{{ r.part_name }}</span>
              <a-tag v-if="Number(r.pack_qty || 1) > 1" color="purple" style="font-size: 10px; line-height: 16px; margin-right: 0;">
                {{ Number(r.pack_qty) }}{{ r.unit || 'PCS' }}/{{ r.pack_unit || '盘' }}
              </a-tag>
            </div>
          </div>
          <span slot="supSlot" slot-scope="t">
            <span v-if="t">{{ t }}</span>
            <span v-else style="color: #94a3b8;">-</span>
          </span>
          <span slot="posSlot" slot-scope="t">
            <a-tag v-if="t" color="geekblue" style="margin-right: 0;">{{ t }}</a-tag>
            <span v-else style="color: #cbd5e1;">-</span>
          </span>
          <div slot="stkSlot" slot-scope="t, r" style="font-size: 12px;">
            <b style="color: #1d4ed8;">{{ fmt(r.factory_stock, 0) }}</b>
            <div v-if="r.default_depot_name" style="font-size: 11px; color: #64748b;">{{ r.default_depot_name }}</div>
          </div>
          <div slot="priceSlot" slot-scope="t, r">
            <b>¥{{ fmt(r.std_price, 6) }}</b>
          </div>
        </a-table>
      </a-card>
    </a-col>

    <!-- 右侧：极简物料详情与供应商报价 -->
    <a-col :md="12" :sm="24">
      <a-card :bordered="false" :loading="detailLoading">
        <template slot="title">
          <span v-if="activeDetail">
            物料详情 — {{ activeDetail.material.spec || activeDetail.material.part_name }}
          </span>
          <span v-else>物料详情</span>
        </template>

        <div v-if="activeDetail">
          <!-- 统一精简信息卡片（严格DDD：只维护物料价格/供应商/最小采购包装，货架与库存只读展示） -->
          <div class="compact-card">
            <a-row :gutter="10">
              <a-col :md="5" :sm="12">
                <div class="mini-lbl">核定单价 (¥)</div>
                <a-input-number v-model="editStdPrice" :min="0" :step="0.01" :precision="6" size="small" style="width: 100%;" />
              </a-col>
              <a-col :md="6" :sm="12">
                <div class="mini-lbl">默认供应商</div>
                <a-auto-complete
                  v-model="metaForm.default_supplier"
                  :dataSource="erpSuppliers"
                  size="small"
                  placeholder="选择或输入供应商"
                  style="width: 100%;"
                />
              </a-col>
              <a-col :md="4" :sm="12">
                <div class="mini-lbl">基本单位</div>
                <a-input v-model="metaForm.unit" size="small" placeholder="PCS" />
              </a-col>
              <a-col :md="5" :sm="12">
                <div class="mini-lbl">最小采购包装(MPQ)</div>
                <a-input-number v-model="metaForm.pack_qty" :min="1" :precision="0" size="small" style="width: 100%;" placeholder="如 1000" />
              </a-col>
              <a-col :md="4" :sm="12">
                <div class="mini-lbl">包装单位</div>
                <a-select v-model="metaForm.pack_unit" size="small" style="width: 100%;">
                  <a-select-option value="盘">盘</a-select-option>
                  <a-select-option value="盒">盒</a-select-option>
                  <a-select-option value="卷">卷</a-select-option>
                  <a-select-option value="袋">袋</a-select-option>
                  <a-select-option value="箱">箱</a-select-option>
                  <a-select-option value="个">个</a-select-option>
                </a-select>
              </a-col>
            </a-row>

            <div class="compact-footer">
              <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                <span style="font-size: 13px; color: #334155;">
                  全厂库存：<b style="color: #1d4ed8; font-size: 15px;">{{ fmt(activeDetail.material.factory_stock, 0) }}</b> {{ activeDetail.material.unit || 'PCS' }}
                </span>
                <span style="font-size: 12px; color: #64748b;">
                  当前货架(只读)：
                  <a-tag v-if="activeDetail.material.shelf_position" color="geekblue" style="margin: 0;">{{ activeDetail.material.shelf_position }}</a-tag>
                  <span v-else style="color: #94a3b8;">未上架（由仓管维护）</span>
                </span>
                <a-button size="small" icon="printer" @click="printCurrentLabel">打印货架标签</a-button>
              </div>
              <a-button type="primary" size="small" icon="save" :loading="savingAll" @click="saveAllAndSync">
                保存{{ (activeDetail.used_in_boms || []).length ? '并同步 BOM (' + activeDetail.used_in_boms.length + ')' : '' }}
              </a-button>
            </div>
          </div>

          <a-alert
            v-if="lastRecalcDiffs.length > 0"
            type="success"
            show-icon
            closable
            style="margin-bottom: 10px;"
            :message="'已联动更新 ' + lastRecalcDiffs.length + ' 个 BOM：' + lastRecalcDiffs.map(d => d.bom_name + '(¥' + d.old_total_cost + '→¥' + d.new_total_cost + ')').join('、')"
            @close="lastRecalcDiffs = []"
          />

          <a-tabs defaultActiveKey="quotes" size="small">
            <a-tab-pane key="quotes" :tab="'供应商报价 (' + (activeDetail.quotes || []).length + ')'">
              <div style="margin-bottom: 8px; display: flex; justify-content: flex-end;">
                <a-button size="small" type="primary" ghost :icon="showManualQuote ? 'up' : 'plus'" @click="toggleQuoteForm">
                  {{ showManualQuote ? '收起' : '新增报价' }}
                </a-button>
              </div>

              <div v-if="showManualQuote" class="quote-box" style="margin-bottom: 10px;">
                <a-row :gutter="8">
                  <a-col :md="6" :sm="12">
                    <div class="mini-lbl">供应商 *</div>
                    <a-auto-complete v-model="quoteForm.supplier_name" :dataSource="erpSuppliers" size="small" placeholder="供应商名称" style="width: 100%;" />
                  </a-col>
                  <a-col :md="5" :sm="12">
                    <div class="mini-lbl">品牌</div>
                    <a-input v-model="quoteForm.brand" size="small" placeholder="选填" />
                  </a-col>
                  <a-col :md="5" :sm="12">
                    <div class="mini-lbl">单价 (¥) *</div>
                    <a-input-number v-model="quoteForm.raw_price" :min="0" :step="0.01" :precision="6" size="small" style="width: 100%;" />
                  </a-col>
                  <a-col :md="4" :sm="12">
                    <div class="mini-lbl">税率</div>
                    <a-select v-model="quoteForm.tax_included" size="small" style="width: 100%;">
                      <a-select-option :value="true">含税</a-select-option>
                      <a-select-option :value="false">未税+13%</a-select-option>
                    </a-select>
                  </a-col>
                  <a-col :md="4" :sm="12">
                    <div class="mini-lbl">最小包装(MPQ)</div>
                    <a-input-number v-model="quoteForm.pack_qty" :min="1" :step="100" :precision="0" size="small" style="width: 100%;" placeholder="如1000" />
                  </a-col>
                </a-row>
                <a-row :gutter="8" style="margin-top: 8px;">
                  <a-col :md="6" :sm="12">
                    <div class="mini-lbl">包装单位</div>
                    <a-select v-model="quoteForm.pack_unit" size="small" style="width: 100%;">
                      <a-select-option value="盘">盘</a-select-option>
                      <a-select-option value="盒">盒</a-select-option>
                      <a-select-option value="卷">卷</a-select-option>
                      <a-select-option value="袋">袋</a-select-option>
                      <a-select-option value="箱">箱</a-select-option>
                      <a-select-option value="个">个</a-select-option>
                    </a-select>
                  </a-col>
                  <a-col :md="6" :sm="12">
                    <div class="mini-lbl">起订量(MOQ)</div>
                    <a-input-number v-model="quoteForm.moq" :min="1" :step="100" :precision="0" size="small" style="width: 100%;" />
                  </a-col>
                  <a-col :md="12" :sm="24" style="display:flex; align-items:flex-end; padding-bottom:2px;">
                    <span style="font-size:11px; color:#64748b;">不同供应商最小包装独立维护，设为首选后自动同步为生产计划请购口径</span>
                  </a-col>
                </a-row>
                <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 8px;">
                  <a-checkbox v-model="quoteForm.is_preferred">设为默认供应商与核定单价</a-checkbox>
                  <div>
                    <a-button v-if="quoteForm.id" size="small" style="margin-right: 6px;" @click="resetQuoteForm">取消</a-button>
                    <a-button type="primary" size="small" :loading="savingQuote" @click="saveQuote">
                      {{ quoteForm.id ? '保存修改' : '确认添加' }}
                    </a-button>
                  </div>
                </div>
              </div>

              <a-table
                :dataSource="activeDetail.quotes || []"
                rowKey="id"
                size="small"
                bordered
                :pagination="false"
              >
                <a-table-column title="供应商 / 品牌">
                  <template slot-scope="t, r">
                    <div style="font-weight: 500;">
                      {{ r.supplier_name || '-' }}
                      <a-tag v-if="r.is_preferred" color="blue" style="margin-left: 4px; font-size: 11px;">首选</a-tag>
                    </div>
                    <div v-if="r.brand" style="font-size: 11px; color: #64748b;">品牌：{{ r.brand }}</div>
                  </template>
                </a-table-column>
                <a-table-column title="含税单价" dataIndex="effective_unit_price" width="130">
                  <template slot-scope="t, r">
                    <b style="color: #15803d;">¥{{ fmt(t, 6) }}</b>
                    <div v-if="Number(r.prev_price || 0) > 0 && Number(r.price_change_pct || 0) !== 0" style="font-size: 11px;" :style="{ color: Number(r.price_change_pct) > 0 ? '#dc2626' : '#15803d' }">
                      {{ Number(r.price_change_pct) > 0 ? '↑+' : '↓' }}{{ r.price_change_pct }}%
                    </div>
                  </template>
                </a-table-column>
                <a-table-column title="最小包装(MPQ)" width="120" align="center">
                  <template slot-scope="t, r">
                    <a-tag v-if="Number(r.pack_qty || 1) > 1" color="purple" style="margin: 0; font-size: 11px;">
                      {{ Number(r.pack_qty) }}/{{ r.pack_unit || '盘' }}
                    </a-tag>
                    <span v-else style="color: #94a3b8; font-size: 12px;">1/{{ activeDetail.material.unit || 'PCS' }}</span>
                  </template>
                </a-table-column>
                <a-table-column title="更新时间" dataIndex="update_time" width="135" />
                <a-table-column title="操作" width="135" align="center">
                  <template slot-scope="t, r">
                    <a v-if="!r.is_preferred" @click="setPreferred(r)">设为首选</a>
                    <a-divider v-if="!r.is_preferred" type="vertical" />
                    <a @click="editQuote(r)">改</a>
                    <a-divider type="vertical" />
                    <a-popconfirm title="删除此条报价？" @confirm="deleteQuote(r.id)">
                      <a style="color: #dc2626;">删</a>
                    </a-popconfirm>
                  </template>
                </a-table-column>
              </a-table>
            </a-tab-pane>

            <a-tab-pane key="history" :tab="'价格走势 (' + (activeDetail.price_history || []).length + ')'">
              <a-table :dataSource="activeDetail.price_history || []" rowKey="id" size="small" bordered :pagination="{ pageSize: 10 }">
                <a-table-column title="时间" dataIndex="create_time" width="145" />
                <a-table-column title="供应商/品牌" dataIndex="brand" width="120" />
                <a-table-column title="原单价" dataIndex="old_price" width="95">
                  <template slot-scope="t">{{ Number(t || 0) > 0 ? ('¥' + fmt(t, 6)) : '建档' }}</template>
                </a-table-column>
                <a-table-column title="最新单价" dataIndex="new_price" width="95">
                  <template slot-scope="t"><b>¥{{ fmt(t, 6) }}</b></template>
                </a-table-column>
                <a-table-column title="涨跌" width="95">
                  <template slot-scope="t, h">
                    <a-tag v-if="Number(h.delta_pct || 0) > 0" color="red">+{{ h.delta_pct }}%</a-tag>
                    <a-tag v-else-if="Number(h.delta_pct || 0) < 0" color="green">{{ h.delta_pct }}%</a-tag>
                    <span v-else style="color: #94a3b8;">-</span>
                  </template>
                </a-table-column>
              </a-table>
            </a-tab-pane>

            <a-tab-pane key="where" :tab="'关联 BOM (' + (activeDetail.used_in_boms || []).length + ')'">
              <a-table :dataSource="activeDetail.used_in_boms || []" :rowKey="(r, i) => r.item_id || i" size="small" bordered :pagination="{ pageSize: 10 }">
                <a-table-column title="产品 BOM" dataIndex="bom_name" />
                <a-table-column title="单套用量" dataIndex="unit_qty" width="75" />
                <a-table-column title="单价" dataIndex="unit_price" width="95"><template slot-scope="t">¥{{ fmt(t, 6) }}</template></a-table-column>
                <a-table-column title="BOM总成本" dataIndex="bom_total_cost" width="95"><template slot-scope="t"><b>¥{{ fmt(t, 4) }}</b></template></a-table-column>
              </a-table>
            </a-tab-pane>

            <a-tab-pane key="stockLogs" :tab="'库存流水 (' + stockLogs.length + ')'">
              <a-table :dataSource="stockLogs" rowKey="id" size="small" bordered :pagination="{ pageSize: 10 }">
                <a-table-column title="时间" dataIndex="created_at" width="145" />
                <a-table-column title="变动" dataIndex="delta_qty" width="85">
                  <template slot-scope="t">
                    <b :style="{ color: Number(t) >= 0 ? '#15803d' : '#dc2626' }">{{ Number(t) >= 0 ? '+' : '' }}{{ fmt(t, 0) }}</b>
                  </template>
                </a-table-column>
                <a-table-column title="结存" dataIndex="after_qty" width="85">
                  <template slot-scope="t"><b>{{ fmt(t, 0) }}</b></template>
                </a-table-column>
                <a-table-column title="说明" dataIndex="remark" />
              </a-table>
            </a-tab-pane>
          </a-tabs>
        </div>

        <a-empty v-else description="请从左侧点击任意物料查看详情" style="padding: 60px 0;" />
      </a-card>
    </a-col>

    <!-- 库存调整弹窗 -->
    <a-modal
      v-model="stockModalVisible"
      title="库存调整"
      :width="360"
      :confirmLoading="savingStock"
      @ok="submitStockAdjust"
    >
      <a-form :label-col="{ span: 5 }" :wrapper-col="{ span: 19 }">
        <a-form-item label="方式" style="margin-bottom: 12px;">
          <a-radio-group v-model="stockForm.mode" size="small">
            <a-radio-button value="DELTA">增减</a-radio-button>
            <a-radio-button value="SET">盘点</a-radio-button>
          </a-radio-group>
        </a-form-item>
        <a-form-item label="数量" style="margin-bottom: 12px;">
          <div style="display: flex; align-items: center; gap: 6px;">
            <a-input-number v-model="stockForm.inputQty" :step="1" :precision="0" style="flex: 1;" />
            <span style="color: #64748b; font-size: 12px;">{{ metaForm.unit || 'PCS' }}</span>
          </div>
        </a-form-item>
        <a-form-item label="备注" style="margin-bottom: 0;">
          <a-input v-model="stockForm.remark" placeholder="选填" />
        </a-form-item>
      </a-form>
    </a-modal>
  </a-row>
</template>

<script>
import { bomErrMsg, bomHttp, fmtBomNum } from '@/utils/bomHttp'
import { printMaterialLabels } from '@/utils/labelPrint'

export default {
  name: 'BomMaterialPool',
  data () {
    return {
      matQuery: '',
      matsLoading: false,
      materials: [],
      erpSuppliers: [],
      erpDepots: [],
      globalDefaultDepotId: undefined,
      savingDefaultDepot: false,

      detailLoading: false,
      activeDetail: null,
      editStdPrice: 0,
      origStdPrice: 0,
      savingAll: false,
      lastRecalcDiffs: [],

      metaForm: { unit: 'PCS', default_supplier: '', default_depot_id: undefined, shelf_position: undefined },
      depotLocations: [],
      stockLogs: [],
      stockModalVisible: false,
      savingStock: false,
      stockForm: { warehouse_type: 'FACTORY', mode: 'DELTA', inputQty: 1, remark: '' },

      showManualQuote: false,
      savingQuote: false,
      quoteForm: {
        id: null,
        brand: '',
        supplier_name: '',
        moq: 1,
        raw_price: 0,
        tax_included: true,
        tax_rate_pct: 13,
        lead_time_days: 1,
        valid_until: '',
        is_preferred: false
      },

      matCols: [
        { title: '序号', key: 'seq', width: 45, align: 'center', customRender: (t, r, i) => i + 1 },
        { title: '规格 / 名称', key: 'spec', width: 155, scopedSlots: { customRender: 'specSlot' } },
        { title: '仓位货架', dataIndex: 'shelf_position', width: 92, align: 'center', scopedSlots: { customRender: 'posSlot' } },
        { title: '供应商', dataIndex: 'default_supplier', width: 95, ellipsis: true, scopedSlots: { customRender: 'supSlot' } },
        { title: '库存', key: 'stk', width: 75, scopedSlots: { customRender: 'stkSlot' } },
        { title: '单价', key: 'price', width: 85, align: 'right', scopedSlots: { customRender: 'priceSlot' } }
      ]
    }
  },
  created () {
    this.loadSuppliers()
    this.loadDepots()
    this.loadMaterials().then(() => {
      const qid = this.$route && this.$route.query && this.$route.query.materialId
      if (qid) {
        this.loadDetail(Number(qid))
      } else if (this.materials.length > 0) {
        this.loadDetail(this.materials[0].id)
      }
    })
  },
  methods: {
    fmt (v, d) { return fmtBomNum(v, d) },
    loadSuppliers () {
      bomHttp.get('/api/erp-bom/suppliers').then(r => {
        this.erpSuppliers = ((r.data && r.data.items) || []).map(x => x.supplier).filter(Boolean)
      }).catch(() => {})
    },
    loadDepots () {
      bomHttp.get('/api/erp-bom/depots').then(r => {
        const list = (r.data && r.data.items) || []
        this.erpDepots = list
        const def = list.find(d => d.is_default) || list[0]
        if (def) this.globalDefaultDepotId = def.id
      }).catch(() => {})
    },
    saveGlobalDefaultDepot () {
      if (!this.globalDefaultDepotId) return
      this.savingDefaultDepot = true
      bomHttp.put('/api/erp-bom/depots/' + this.globalDefaultDepotId + '/default')
        .then(r => {
          this.erpDepots = (r.data && r.data.items) || []
          this.$message.success('已更新默认仓库')
          this.loadMaterials()
          if (this.activeDetail) this.loadDetail(this.activeDetail.material.id)
        })
        .catch(e => this.$message.error(bomErrMsg(e, '设置默认仓库失败')))
        .finally(() => { this.savingDefaultDepot = false })
    },
    loadMaterials () {
      this.matsLoading = true
      return bomHttp.get('/api/erp-bom/master-materials', {
        params: { q: this.matQuery || '' }
      }).then(r => {
        this.materials = (r.data && r.data.items) || []
      }).catch(e => this.$message.error(bomErrMsg(e, '加载物料中心失败'))).finally(() => {
        this.matsLoading = false
      })
    },
    customMatRow (record) {
      return {
        on: {
          click: () => { this.loadDetail(record.id) }
        }
      }
    },
    loadDetail (matId) {
      this.detailLoading = true
      this.lastRecalcDiffs = []
      this.resetQuoteForm()
      bomHttp.get('/api/erp-bom/master-materials/' + matId)
        .then(r => {
          this.activeDetail = r.data
          const mat = (r.data && r.data.material) || {}
          this.editStdPrice = Number(mat.std_price || 0)
          this.origStdPrice = Number(mat.std_price || 0)
          this.metaForm = {
            unit: mat.unit || 'PCS',
            pack_qty: Math.max(1, Math.round(Number(mat.pack_qty || 1))),
            pack_unit: mat.pack_unit || '盘',
            default_supplier: mat.default_supplier || ''
          }
          this.loadStockLogs(matId)
        })
        .catch(e => this.$message.error(bomErrMsg(e, '加载详情失败')))
        .finally(() => { this.detailLoading = false })
    },
    loadDepotLocations (depotId) {
      if (!depotId) {
        this.depotLocations = []
        return
      }
      bomHttp.get('/api/erp-v2/depot-locations', { params: { depot_id: depotId, enabled: '1' } })
        .then(r => { this.depotLocations = (r && r.data && r.data.items) || [] })
        .catch(() => { this.depotLocations = [] })
    },
    onMetaDepotChange (depotId) {
      this.metaForm.shelf_position = undefined
      this.loadDepotLocations(depotId)
    },
    loadStockLogs (matId) {
      bomHttp.get('/api/erp-bom/master-materials/' + matId + '/stock-logs')
        .then(r => { this.stockLogs = (r.data && r.data.items) || [] })
        .catch(() => { this.stockLogs = [] })
    },
    async saveAllAndSync () {
      if (!this.activeDetail) return
      const mid = this.activeDetail.material.id
      this.savingAll = true
      try {
        await bomHttp.put('/api/erp-bom/master-materials/' + mid, {
          unit: this.metaForm.unit || 'PCS',
          pack_unit: this.metaForm.pack_unit || '盘',
          pack_qty: Math.max(1, Number(this.metaForm.pack_qty || 1)),
          default_supplier: this.metaForm.default_supplier || ''
        })
        const newPrice = Number(this.editStdPrice || 0)
        const priceChanged = Math.abs(newPrice - Number(this.origStdPrice || 0)) > 1e-7
        if (priceChanged) {
          const r = await bomHttp.post('/api/erp-bom/master-materials/' + mid + '/recalc-boms', {
            new_price: newPrice
          })
          const d = r.data || {}
          this.lastRecalcDiffs = d.boms || []
          this.$message.success('已保存并联动重算 ' + (d.affected_count || 0) + ' 个关联 BOM')
        } else {
          this.$message.success('已保存物料信息')
        }
        this.loadDetail(mid)
        this.loadMaterials()
      } catch (e) {
        this.$message.error(bomErrMsg(e, '保存失败'))
      } finally {
        this.savingAll = false
      }
    },
    openStockModal () {
      this.stockForm = { warehouse_type: 'FACTORY', mode: 'DELTA', inputQty: 1, remark: '' }
      this.stockModalVisible = true
    },
    printCurrentLabel () {
      if (!this.activeDetail || !this.activeDetail.material) return
      const m = this.activeDetail.material
      const ok = printMaterialLabels([{
        bar_code: m.material_code || '',
        material_name: m.part_name || '',
        spec: m.spec || '',
        shelf_position: (this.metaForm.shelf_position || m.shelf_position || '').trim(),
        qty: m.factory_stock,
        unit: this.metaForm.unit || m.unit || 'PCS',
        depot_name: m.default_depot_name || ''
      }])
      if (!ok) this.$message.warning('浏览器拦截了打印窗口，请允许弹窗后重试')
    },
    submitStockAdjust () {
      if (!this.activeDetail) return
      const mid = this.activeDetail.material.id
      this.savingStock = true
      bomHttp.post('/api/erp-bom/master-materials/' + mid + '/stock', {
        warehouse_type: this.stockForm.warehouse_type,
        mode: this.stockForm.mode,
        qty: Math.round(Number(this.stockForm.inputQty || 0)),
        remark: this.stockForm.remark
      }).then(r => {
        this.activeDetail = r.data
        this.stockModalVisible = false
        this.$message.success('库存已更新')
        this.loadStockLogs(mid)
        this.loadMaterials()
      }).catch(e => this.$message.error(bomErrMsg(e, '调整库存失败'))).finally(() => {
        this.savingStock = false
      })
    },
    toggleQuoteForm () {
      if (this.showManualQuote) {
        this.resetQuoteForm()
        this.showManualQuote = false
      } else {
        this.showManualQuote = true
      }
    },
    resetQuoteForm () {
      this.quoteForm = {
        id: null,
        brand: '',
        supplier_name: '',
        moq: 1,
        pack_qty: 1,
        pack_unit: '盘',
        raw_price: 0,
        tax_included: true,
        tax_rate_pct: 13,
        lead_time_days: 1,
        valid_until: '',
        is_preferred: false
      }
    },
    editQuote (q) {
      this.showManualQuote = true
      this.quoteForm = {
        id: q.id,
        brand: q.brand || '',
        supplier_name: q.supplier_name || '',
        moq: Number(q.moq || 1),
        pack_qty: Math.max(1, Math.round(Number(q.pack_qty || 1))),
        pack_unit: q.pack_unit || '盘',
        raw_price: Number(q.raw_price || 0),
        tax_included: Boolean(q.tax_included),
        tax_rate_pct: Number(q.tax_rate_pct || 13),
        lead_time_days: Number(q.lead_time_days || 1),
        valid_until: q.valid_until || '',
        is_preferred: Boolean(q.is_preferred)
      }
    },
    saveQuote () {
      if (!this.activeDetail || (!this.quoteForm.brand && !this.quoteForm.supplier_name)) {
        this.$message.warning('请填写供应商或品牌名称')
        return
      }
      const payload = {
        ...this.quoteForm,
        supplier_name: (this.quoteForm.supplier_name || this.quoteForm.brand || '').trim()
      }
      const mid = this.activeDetail.material.id
      this.savingQuote = true
      bomHttp.post('/api/erp-bom/master-materials/' + mid + '/quotes', payload)
        .then(r => {
          this.activeDetail = r.data
          this.editStdPrice = Number((r.data && r.data.material && r.data.material.std_price) || 0)
          this.origStdPrice = this.editStdPrice
          this.resetQuoteForm()
          this.showManualQuote = false
          this.$message.success('报价已保存')
          this.loadMaterials()
          const sug = r.data && r.data.lower_price_suggestion
          if (sug && sug.quote_id) {
            const targetQuote = ((r.data && r.data.quotes) || []).find(item => item.id === sug.quote_id)
            if (targetQuote) {
              this.$confirm({
                title: '发现更低报价，是否切换默认供应商？',
                content: `新报价「${sug.supplier_name}」（¥${sug.new_price}）低于当前默认供应商「${sug.current_supplier}」（¥${sug.current_price}），降幅 ${sug.drop_pct}%。是否将其设为新的默认/首选供应商并同步成本价？`,
                okText: '设为默认供应商',
                cancelText: '暂不切换',
                onOk: () => this.setPreferred(targetQuote)
              })
            }
          }
        })
        .catch(e => this.$message.error(bomErrMsg(e, '保存报价失败')))
        .finally(() => { this.savingQuote = false })
    },
    setPreferred (q) {
      const mid = this.activeDetail.material.id
      bomHttp.post('/api/erp-bom/master-materials/' + mid + '/quotes', { ...q, is_preferred: true })
        .then(r => {
          this.activeDetail = r.data
          const mat = (r.data && r.data.material) || {}
          this.editStdPrice = Number(mat.std_price || 0)
          this.origStdPrice = this.editStdPrice
          this.metaForm.default_supplier = mat.default_supplier || ''
          this.metaForm.pack_qty = Math.max(1, Math.round(Number(mat.pack_qty || 1)))
          this.metaForm.pack_unit = mat.pack_unit || '盘'
          this.$message.success('已设为默认供应商并同步核定单价与最小采购包装')
          this.loadMaterials()
        })
        .catch(e => this.$message.error(bomErrMsg(e, '切换失败')))
    },
    deleteQuote (qid) {
      bomHttp.delete('/api/erp-bom/master-materials/quotes/' + qid)
        .then(r => {
          this.activeDetail = r.data
          this.$message.success('已删除报价')
          this.loadMaterials()
        })
        .catch(e => this.$message.error(bomErrMsg(e, '删除失败')))
    }
  }
}
</script>

<style scoped>
.compact-card {
  padding: 12px 14px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  margin-bottom: 12px;
}
.compact-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed #e2e8f0;
  flex-wrap: wrap;
  gap: 8px;
}
.quote-box {
  padding: 10px 12px;
  background: #fafafa;
  border: 1px dashed #cbd5e1;
  border-radius: 6px;
}
.mini-lbl {
  font-size: 11px;
  color: #64748b;
  margin-bottom: 3px;
}
>>> .mat-row-active td {
  background-color: #e6f7ff !important;
}
</style>
