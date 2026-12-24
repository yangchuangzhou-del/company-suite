<template>
  <a-row :gutter="16">
    <!-- 左侧：物料中心主库 -->
    <a-col :md="12" :sm="24">
      <a-card :bordered="false" title="物料中心主库（关联仓库 · 实时库存 · 供应商比价）">
        <div style="display: flex; gap: 8px; margin-bottom: 10px; align-items: center; flex-wrap: wrap;">
          <a-input-search v-model="matQuery" placeholder="搜名称 / 规格 / 封装 / 品牌" allowClear style="flex: 1; min-width: 180px;" @search="loadMaterials" />
          <div style="display: flex; align-items: center; gap: 4px;">
            <span style="font-size: 12px; color: #64748b; white-space: nowrap;">默认仓库:</span>
            <a-select v-model="globalDefaultDepotId" size="small" style="width: 125px;" placeholder="选择默认仓库">
              <a-select-option v-for="d in erpDepots" :key="d.id" :value="d.id">
                {{ d.name }}{{ d.is_default ? ' (默认)' : '' }}
              </a-select-option>
            </a-select>
            <a-button size="small" type="primary" ghost :loading="savingDefaultDepot" @click="saveGlobalDefaultDepot">设为默认</a-button>
          </div>
        </div>

        <a-table
          :columns="matCols"
          :dataSource="materials"
          :loading="matsLoading"
          rowKey="id"
          size="small"
          bordered
          :scroll="{ x: 660 }"
          :customRow="customMatRow"
          :rowClassName="r => (activeDetail && activeDetail.material.id === r.id ? 'mat-row-active' : '')"
          :pagination="{ pageSize: 100, showSizeChanger: true, pageSizeOptions: ['50', '100', '200'], size: 'small' }"
        >
          <span slot="packSlot" slot-scope="t, r">{{ Number(r.pack_qty || 1) }} {{ r.unit || 'PCS' }}/{{ r.pack_unit || '盘' }}</span>
          <div slot="stkSlot" slot-scope="t, r" style="font-size: 11px;">
            <div style="color: #1d4ed8;"><b>{{ fmt(r.factory_stock, 0) }}</b></div>
            <div v-if="r.default_depot_name" style="color: #64748b;">{{ r.default_depot_name }}</div>
          </div>
          <div slot="priceSlot" slot-scope="t, r">
            <b>¥{{ fmt(r.std_price, 6) }}</b>
          </div>
        </a-table>
      </a-card>
    </a-col>

    <!-- 右侧：选中物料的多品牌自动对比 & Where-Used 反查 & 全量BOM联动改价 -->
    <a-col :md="12" :sm="24">
      <a-card :bordered="false" :loading="detailLoading">
        <template slot="title">
          <span v-if="activeDetail">
            物料详情与供应商比价 — {{ activeDetail.material.part_name }} {{ activeDetail.material.spec }}
          </span>
          <span v-else>请选择左侧物料查看其包装单位、实时库存与不同供应商价格</span>
        </template>

        <div v-if="activeDetail">
          <!-- 核定单价 + 一键联动全量BOM -->
          <div class="std-bar" style="flex-direction: column; align-items: stretch; gap: 10px;">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
              <div>
                <div style="font-size: 12px; color: #475569;">当前核定标准含税单价 (CNY)</div>
                <div style="display: flex; align-items: center; gap: 8px; margin-top: 4px;">
                  <a-input-number v-model="editStdPrice" :min="0" :step="0.01" :precision="6" style="width: 140px;" />
                  <a-button type="primary" icon="sync" :loading="recalcing" @click="applyPriceAndRecalcAll">
                    保存单价并重算全部关联 BOM ({{ (activeDetail.used_in_boms || []).length }})
                  </a-button>
                </div>
              </div>
              <div style="font-size: 12px; color: #475569; text-align: right;">
                <div>封装: <b>{{ activeDetail.material.footprint || '-' }}</b> · 品牌: <b>{{ activeDetail.material.brand || '-' }}</b></div>
                <div>默认损耗: <b>{{ activeDetail.material.default_loss_rate }}%</b> · 最小包装: <b>{{ Number(activeDetail.material.pack_qty || 1) }}{{ activeDetail.material.unit || 'PCS' }}/{{ activeDetail.material.pack_unit || '盘' }}</b></div>
              </div>
            </div>

            <!-- 包装单位、关联仓库、供应商与实时库存 -->
            <div style="border-top: 1px dashed #cbd5e1; padding-top: 10px;">
              <a-row :gutter="8" type="flex" align="bottom">
                <a-col :md="4" :sm="8">
                  <div class="mini-lbl">基础单位</div>
                  <a-input v-model="metaForm.unit" size="small" placeholder="PCS/个" />
                </a-col>
                <a-col :md="4" :sm="8">
                  <div class="mini-lbl">采购单位</div>
                  <a-input v-model="metaForm.pack_unit" size="small" placeholder="盘/卷/盒" />
                </a-col>
                <a-col :md="4" :sm="8">
                  <div class="mini-lbl">每{{ metaForm.pack_unit || '盘' }}数量</div>
                  <a-input-number v-model="metaForm.pack_qty" :min="1" :step="100" size="small" style="width: 100%;" />
                </a-col>
                <a-col :md="6" :sm="12">
                  <div class="mini-lbl">关联仓库</div>
                  <a-select v-model="metaForm.default_depot_id" size="small" style="width: 100%;" placeholder="选择仓库">
                    <a-select-option v-for="d in erpDepots" :key="d.id" :value="d.id">
                      {{ d.name }}{{ d.is_default ? ' (默认)' : '' }}
                    </a-select-option>
                  </a-select>
                </a-col>
                <a-col :md="6" :sm="12">
                  <div class="mini-lbl">默认供应商</div>
                  <a-auto-complete v-model="metaForm.default_supplier" :dataSource="erpSuppliers" size="small" placeholder="选填ERP供应商" style="width: 100%;" />
                </a-col>
              </a-row>
              <div style="margin-top: 8px; text-align: right;">
                <a-button size="small" type="primary" ghost :loading="savingMeta" @click="saveMaterialMeta">保存单位 / 仓库 / 供应商</a-button>
              </div>

              <a-row :gutter="10" style="margin-top: 10px;">
                <a-col :md="24" :sm="24">
                  <div style="background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; padding: 8px 10px; display: flex; justify-content: space-between; align-items: center;">
                    <div>
                      <div style="font-size: 11px; color: #1d4ed8;">
                        本厂仓库实时库存
                        <a-tag v-if="activeDetail.material.default_depot_name" color="blue" style="margin-left: 4px; font-size: 11px;">{{ activeDetail.material.default_depot_name }}</a-tag>
                      </div>
                      <div style="font-size: 16px; font-weight: 700; color: #1e3a8a;">
                        {{ fmt(activeDetail.material.factory_stock, 0) }} {{ activeDetail.material.unit || 'PCS' }}
                      </div>
                    </div>
                    <a-button size="small" type="primary" @click="openStockModal('FACTORY')">入库 / 盘点</a-button>
                  </div>
                </a-col>
              </a-row>
            </div>
          </div>

          <a-alert
            v-if="lastRecalcDiffs.length > 0"
            type="success"
            show-icon
            closable
            style="margin-bottom: 12px;"
            :message="'已联动更新 ' + lastRecalcDiffs.length + ' 个产品 BOM 成本：' + lastRecalcDiffs.map(d => d.bom_name + '(¥' + d.old_total_cost + '→¥' + d.new_total_cost + ')').join('、')"
            @close="lastRecalcDiffs = []"
          />

          <a-tabs defaultActiveKey="quotes">
            <a-tab-pane key="quotes" :tab="'按导入BOM品牌自动对比 (' + (activeDetail.quotes || []).length + '个)'">
              <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; flex-wrap: wrap; gap: 8px;">
                <span style="font-size: 12px; color: #64748b;">
                  导入 BOM 表时已自动按「品牌 / 来源」分档沉淀报价（无需人工逐条录入）；如需将某品牌设为默认标准价，点「★设为标准」即可。
                </span>
                <a-button size="small" :icon="showManualQuote ? 'up' : 'plus'" @click="showManualQuote = !showManualQuote">
                  {{ showManualQuote ? '收起手工补录' : '手工补录品牌报价' }}
                </a-button>
              </div>

              <!-- 可折叠的手工补充品牌报价表单（默认收起，避免日常维护负担） -->
              <div v-if="showManualQuote" class="quote-box" style="margin-bottom: 10px;">
                <div style="font-weight: 600; font-size: 12px; margin-bottom: 8px;">
                  {{ quoteForm.id ? '编辑品牌报价' : '手工补录其他品牌 / 供应商报价' }}
                </div>
                <a-row :gutter="8">
                  <a-col :md="5" :sm="12">
                    <div class="mini-lbl">品牌 *</div>
                    <a-input v-model="quoteForm.brand" size="small" placeholder="如：国巨 / 厚声 / 品牌A" />
                  </a-col>
                  <a-col :md="5" :sm="12">
                    <div class="mini-lbl">供应商 / 来源</div>
                    <a-auto-complete
                      v-model="quoteForm.supplier_name"
                      :dataSource="erpSuppliers"
                      size="small"
                      placeholder="可选，默认同品牌"
                      style="width: 100%;"
                    />
                  </a-col>
                  <a-col :md="4" :sm="12">
                    <div class="mini-lbl">原厂型号 / MPN</div>
                    <a-input v-model="quoteForm.alt_mpn" size="small" placeholder="替代型号" />
                  </a-col>
                  <a-col :md="3" :sm="12">
                    <div class="mini-lbl">MOQ起订</div>
                    <a-input-number v-model="quoteForm.moq" :min="1" :step="100" size="small" style="width: 100%;" />
                  </a-col>
                  <a-col :md="4" :sm="12">
                    <div class="mini-lbl">含税/未税单价 *</div>
                    <a-input-number v-model="quoteForm.raw_price" :min="0" :step="0.01" :precision="6" size="small" style="width: 100%;" />
                  </a-col>
                  <a-col :md="3" :sm="12">
                    <div class="mini-lbl">税率口径</div>
                    <a-select v-model="quoteForm.tax_included" size="small" style="width: 100%;">
                      <a-select-option :value="true">含税价</a-select-option>
                      <a-select-option :value="false">未税(+13%)</a-select-option>
                    </a-select>
                  </a-col>
                </a-row>
                <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 8px; flex-wrap: wrap; gap: 8px;">
                  <div style="display: flex; gap: 10px; align-items: center;">
                    <a-input v-model="quoteForm.valid_until" size="small" placeholder="有效期 YYYY-MM-DD (空=长期)" style="width: 190px;" />
                    <a-checkbox v-model="quoteForm.is_preferred">设为★当前标准价</a-checkbox>
                  </div>
                  <div>
                    <a-button v-if="quoteForm.id" size="small" style="margin-right: 6px;" @click="resetQuoteForm">取消编辑</a-button>
                    <a-button type="primary" size="small" :loading="savingQuote" @click="saveQuote">
                      {{ quoteForm.id ? '保存修改' : '添加品牌报价' }}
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
                <a-table-column title="品牌" width="150">
                  <template slot-scope="t, r">
                    <a-tag color="purple" v-if="r.brand">{{ r.brand }}</a-tag>
                    <span v-else style="color: #64748b;">{{ r.supplier_name || '未标品牌' }}</span>
                    <a-tag v-if="r.is_preferred" color="blue" style="margin-left: 2px;">★当前标准</a-tag>
                  </template>
                </a-table-column>
                <a-table-column title="来源BOM / 渠道" width="170">
                  <template slot-scope="t, r">
                    <div>{{ r.supplier_name || '-' }}</div>
                    <div v-if="r.remark" style="font-size: 11px; color: #64748b;">{{ r.remark }}</div>
                  </template>
                </a-table-column>
                <a-table-column title="型号 / 料号" width="130">
                  <template slot-scope="t, r">{{ r.alt_mpn || r.vendor_sku || '-' }}</template>
                </a-table-column>
                <a-table-column title="折算含税单价" dataIndex="effective_unit_price" width="165">
                  <template slot-scope="t, r">
                    <b style="color: #15803d;">¥{{ fmt(t, 6) }}</b>
                    <div v-if="Number(r.prev_price || 0) > 0 && Number(r.price_change_pct || 0) !== 0" style="margin-top: 2px;">
                      <a-tag :color="Number(r.price_change_pct) > 0 ? 'red' : 'green'" style="font-size: 10px;">
                        {{ Number(r.price_change_pct) > 0 ? '↑ +' : '↓ ' }}{{ r.price_change_pct }}% (原 ¥{{ fmt(r.prev_price, 4) }})
                      </a-tag>
                    </div>
                  </template>
                </a-table-column>
                <a-table-column title="更新时间" dataIndex="updated_at" width="145" />
                <a-table-column title="操作" width="140" align="center">
                  <template slot-scope="t, r">
                    <a v-if="!r.is_preferred" @click="setPreferred(r)">★设为标准</a>
                    <a-divider v-if="!r.is_preferred" type="vertical" />
                    <a @click="editQuote(r)">改</a>
                    <a-divider type="vertical" />
                    <a-popconfirm title="删除此条品牌报价？" @confirm="deleteQuote(r.id)">
                      <a style="color: #dc2626;">删</a>
                    </a-popconfirm>
                  </template>
                </a-table-column>
              </a-table>
            </a-tab-pane>

            <a-tab-pane key="history" :tab="'品牌涨跌走势 (' + (activeDetail.price_history || []).length + '条)'">
              <a-table :dataSource="activeDetail.price_history || []" rowKey="id" size="small" bordered :pagination="{ pageSize: 12 }">
                <a-table-column title="记录时间" dataIndex="recorded_at" width="155" />
                <a-table-column title="品牌" dataIndex="brand" width="125">
                  <template slot-scope="t"><a-tag v-if="t" color="purple">{{ t }}</a-tag><span v-else>-</span></template>
                </a-table-column>
                <a-table-column title="来源BOM" dataIndex="source_bom_name" width="150" />
                <a-table-column title="原单价" dataIndex="old_price" width="100">
                  <template slot-scope="t">{{ Number(t || 0) > 0 ? ('¥' + fmt(t, 6)) : '首次建档' }}</template>
                </a-table-column>
                <a-table-column title="最新单价" dataIndex="new_price" width="100">
                  <template slot-scope="t"><b>¥{{ fmt(t, 6) }}</b></template>
                </a-table-column>
                <a-table-column title="涨跌幅度" width="145">
                  <template slot-scope="t, h">
                    <a-tag v-if="Number(h.delta_pct || 0) > 0" color="red">↑ +¥{{ fmt(h.delta_amount, 4) }} (+{{ h.delta_pct }}%)</a-tag>
                    <a-tag v-else-if="Number(h.delta_pct || 0) < 0" color="green">↓ ¥{{ fmt(h.delta_amount, 4) }} ({{ h.delta_pct }}%)</a-tag>
                    <a-tag v-else color="blue">初始价格</a-tag>
                  </template>
                </a-table-column>
              </a-table>
            </a-tab-pane>

            <a-tab-pane key="where" :tab="'被哪些BOM引用 (' + (activeDetail.used_in_boms || []).length + ')'">
              <a-table :dataSource="activeDetail.used_in_boms || []" :rowKey="(r, i) => r.item_id || i" size="small" bordered :pagination="{ pageSize: 10 }">
                <a-table-column title="产品BOM名称" dataIndex="bom_name" />
                <a-table-column title="该BOM使用品牌" dataIndex="brand" width="130">
                  <template slot-scope="t"><a-tag v-if="t" color="purple">{{ t }}</a-tag><span v-else style="color:#94a3b8;">-</span></template>
                </a-table-column>
                <a-table-column title="关联成品条码" dataIndex="material_bar_code" width="110" />
                <a-table-column title="单套用量" dataIndex="unit_qty" width="75" />
                <a-table-column title="单价" dataIndex="unit_price" width="95"><template slot-scope="t">¥{{ fmt(t, 6) }}</template></a-table-column>
                <a-table-column title="行成本" dataIndex="line_cost" width="85"><template slot-scope="t">¥{{ fmt(t, 4) }}</template></a-table-column>
                <a-table-column title="BOM总成本" dataIndex="bom_total_cost" width="95"><template slot-scope="t"><b>¥{{ fmt(t, 4) }}</b></template></a-table-column>
              </a-table>
            </a-tab-pane>
            <a-tab-pane key="stockLogs" :tab="'库存变动流水 (' + stockLogs.length + ')'">
              <a-table :dataSource="stockLogs" rowKey="id" size="small" bordered :pagination="{ pageSize: 10 }">
                <a-table-column title="时间" dataIndex="created_at" width="150" />
                <a-table-column title="仓库" dataIndex="warehouse_type" width="95">
                  <template slot-scope="t">
                    <a-tag color="blue">本厂仓库</a-tag>
                  </template>
                </a-table-column>
                <a-table-column title="变动数量" dataIndex="delta_qty" width="95">
                  <template slot-scope="t">
                    <b :style="{ color: Number(t) >= 0 ? '#15803d' : '#dc2626' }">{{ Number(t) >= 0 ? '+' : '' }}{{ fmt(t, 0) }}</b>
                  </template>
                </a-table-column>
                <a-table-column title="变动后结存" dataIndex="after_qty" width="95">
                  <template slot-scope="t"><b>{{ fmt(t, 0) }}</b></template>
                </a-table-column>
                <a-table-column title="关联单号" dataIndex="ref_order_no" width="130" />
                <a-table-column title="说明" dataIndex="remark" />
              </a-table>
            </a-tab-pane>
          </a-tabs>
        </div>

        <a-empty v-else description="请从左侧点击任意物料查看其多家供应商报价与引用产品" style="padding: 60px 0;" />
      </a-card>
    </a-col>

    <!-- 库存调整弹窗（极简版） -->
    <a-modal
      v-model="stockModalVisible"
      title="库存调整"
      :width="380"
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
            <a-input-number v-model="stockForm.inputQty" :step="1" style="flex: 1;" />
            <a-select v-if="Number(metaForm.pack_qty || 1) > 1" v-model="stockForm.inputUnit" size="small" style="width: 72px;">
              <a-select-option value="PCS">{{ metaForm.unit || 'PCS' }}</a-select-option>
              <a-select-option value="PACK">{{ metaForm.pack_unit || '盘' }}</a-select-option>
            </a-select>
            <span v-else style="color: #64748b; font-size: 12px;">{{ metaForm.unit || 'PCS' }}</span>
          </div>
          <div v-if="stockForm.inputUnit === 'PACK' && Number(metaForm.pack_qty || 1) > 1" style="font-size: 11px; color: #64748b; margin-top: 2px;">
            = {{ computedStockDelta }} {{ metaForm.unit || 'PCS' }}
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
      recalcing: false,
      lastRecalcDiffs: [],

      savingMeta: false,
      metaForm: { unit: 'PCS', pack_unit: '盘', pack_qty: 1, default_supplier: '', default_depot_id: undefined },
      stockLogs: [],
      stockModalVisible: false,
      savingStock: false,
      stockForm: { warehouse_type: 'FACTORY', mode: 'DELTA', inputUnit: 'PACK', inputQty: 1, remark: '' },

      showManualQuote: false,
      savingQuote: false,
      quoteForm: {
        id: null,
        brand: '',
        supplier_name: '',
        alt_mpn: '',
        moq: 1,
        raw_price: 0,
        tax_included: true,
        tax_rate_pct: 13,
        lead_time_days: 1,
        valid_until: '',
        is_preferred: false
      },

      matCols: [
        { title: '序号', key: 'seq', width: 46, align: 'center', customRender: (t, r, i) => i + 1 },
        { title: '名称', dataIndex: 'part_name', width: 88 },
        { title: '规格', dataIndex: 'spec', width: 150 },
        { title: '封装', dataIndex: 'footprint', width: 80 },
        { title: '品牌', dataIndex: 'brand', width: 92 },
        { title: '最小包装', key: 'pack', width: 92, align: 'center', scopedSlots: { customRender: 'packSlot' } },
        { title: '实时库存', key: 'stk', width: 84, scopedSlots: { customRender: 'stkSlot' } },
        { title: '单价', key: 'price', width: 90, align: 'right', scopedSlots: { customRender: 'priceSlot' } }
      ]
    }
  },
  computed: {
    computedStockDelta () {
      const q = Number(this.stockForm.inputQty || 0)
      if (this.stockForm.inputUnit === 'PACK') {
        return Number((q * Math.max(1, Number(this.metaForm.pack_qty || 1))).toFixed(4))
      }
      return q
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
        const list = ((r.data && r.data.items) || []).map(x => x.supplier).filter(Boolean)
        this.erpSuppliers = list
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
          this.metaForm = {
            unit: mat.unit || 'PCS',
            pack_unit: mat.pack_unit || '盘',
            pack_qty: Number(mat.pack_qty || 1),
            default_supplier: mat.default_supplier || '',
            default_depot_id: mat.default_depot_id || this.globalDefaultDepotId
          }
          this.loadStockLogs(matId)
        })
        .catch(e => this.$message.error(bomErrMsg(e, '加载详情失败')))
        .finally(() => { this.detailLoading = false })
    },
    loadStockLogs (matId) {
      bomHttp.get('/api/erp-bom/master-materials/' + matId + '/stock-logs')
        .then(r => { this.stockLogs = (r.data && r.data.items) || [] })
        .catch(() => { this.stockLogs = [] })
    },
    saveMaterialMeta () {
      if (!this.activeDetail) return
      const mid = this.activeDetail.material.id
      this.savingMeta = true
      bomHttp.put('/api/erp-bom/master-materials/' + mid, {
        unit: this.metaForm.unit || 'PCS',
        pack_unit: this.metaForm.pack_unit || '盘',
        pack_qty: Number(this.metaForm.pack_qty || 1),
        default_supplier: this.metaForm.default_supplier || '',
        default_depot_id: this.metaForm.default_depot_id || null
      }).then(r => {
        this.activeDetail = r.data
        this.$message.success('已保存物料单位、关联仓库与默认供应商')
        this.loadMaterials()
      }).catch(e => this.$message.error(bomErrMsg(e, '保存失败'))).finally(() => {
        this.savingMeta = false
      })
    },
    openStockModal () {
      this.stockForm = {
        warehouse_type: 'FACTORY',
        mode: 'DELTA',
        inputUnit: Number(this.metaForm.pack_qty || 1) > 1 ? 'PACK' : 'PCS',
        inputQty: 1,
        remark: ''
      }
      this.stockModalVisible = true
    },
    submitStockAdjust () {
      if (!this.activeDetail) return
      const mid = this.activeDetail.material.id
      this.savingStock = true
      bomHttp.post('/api/erp-bom/master-materials/' + mid + '/stock', {
        warehouse_type: this.stockForm.warehouse_type,
        mode: this.stockForm.mode,
        qty: this.computedStockDelta,
        remark: this.stockForm.remark
      }).then(r => {
        this.activeDetail = r.data
        this.stockModalVisible = false
        this.$message.success('实时库存已更新并记入流水')
        this.loadStockLogs(mid)
        this.loadMaterials()
      }).catch(e => this.$message.error(bomErrMsg(e, '调整库存失败'))).finally(() => {
        this.savingStock = false
      })
    },
    resetQuoteForm () {
      this.quoteForm = {
        id: null,
        brand: '',
        supplier_name: '',
        alt_mpn: '',
        moq: 1,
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
        alt_mpn: q.alt_mpn || '',
        moq: Number(q.moq || 1),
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
        this.$message.warning('请填写品牌或供应商名称')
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
          this.resetQuoteForm()
          this.showManualQuote = false
          this.$message.success('品牌报价已保存')
          this.loadMaterials()
        })
        .catch(e => this.$message.error(bomErrMsg(e, '保存报价失败')))
        .finally(() => { this.savingQuote = false })
    },
    setPreferred (q) {
      const mid = this.activeDetail.material.id
      bomHttp.post('/api/erp-bom/master-materials/' + mid + '/quotes', { ...q, is_preferred: true })
        .then(r => {
          this.activeDetail = r.data
          this.editStdPrice = Number((r.data && r.data.material && r.data.material.std_price) || 0)
          this.$message.success('已切换★首选报价并同步核定单价')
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
    },
    applyPriceAndRecalcAll () {
      if (!this.activeDetail) return
      const mid = this.activeDetail.material.id
      this.recalcing = true
      bomHttp.post('/api/erp-bom/master-materials/' + mid + '/recalc-boms', {
        new_price: Number(this.editStdPrice || 0)
      }).then(r => {
        const d = r.data || {}
        this.lastRecalcDiffs = d.boms || []
        this.$message.success('已同步重算 ' + (d.affected_count || 0) + ' 个产品 BOM！')
        this.loadDetail(mid)
        this.loadMaterials()
      }).catch(e => this.$message.error(bomErrMsg(e, '重算失败'))).finally(() => { this.recalcing = false })
    }
  }
}
</script>

<style scoped>
.std-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 10px 14px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  border-radius: 6px;
  margin-bottom: 12px;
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
