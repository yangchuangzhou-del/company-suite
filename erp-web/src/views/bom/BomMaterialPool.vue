<template>
  <a-row :gutter="16">
    <!-- 左侧：统一公共物料目录 -->
    <a-col :md="10" :sm="24">
      <a-card :bordered="false" title="公共物料主库（随导入BOM自动按品牌归集）">
        <template slot="extra">
          <a-button
            size="small"
            icon="branches"
            :disabled="selectedKeys.length < 2"
            @click="openMergeModal"
          >合并重复 ({{ selectedKeys.length }})</a-button>
        </template>

        <div style="display: flex; gap: 6px; margin-bottom: 10px;">
          <a-input-search v-model="matQuery" placeholder="搜编码 / 名称 / 规格 / MPN" allowClear @search="loadMaterials" />
          <a-select v-model="catFilter" style="width: 120px;" @change="loadMaterials">
            <a-select-option value="">全部分类</a-select-option>
            <a-select-option v-for="c in categoryOptions" :key="c" :value="c">{{ c }}</a-select-option>
          </a-select>
        </div>

        <a-table
          :columns="matCols"
          :dataSource="materials"
          :loading="matsLoading"
          rowKey="id"
          size="small"
          bordered
          :rowSelection="{ selectedRowKeys: selectedKeys, onChange: onSelectChange }"
          :customRow="customMatRow"
          :rowClassName="r => (activeDetail && activeDetail.material.id === r.id ? 'mat-row-active' : '')"
          :pagination="{ pageSize: 15, size: 'small' }"
        >
          <div slot="specSlot" slot-scope="t, r">
            <div style="font-weight: 600; font-size: 12px;">
              <a-tag v-if="r.material_code" color="blue" style="font-size: 10px;">{{ r.material_code }}</a-tag>
              {{ r.part_name }} {{ r.spec }}
            </div>
            <div style="font-size: 11px; color: #64748b;">
              <span>{{ r.category_type }}</span>
              <span v-if="r.lcsc_code"> · {{ r.lcsc_code }}</span>
              <span> · 引用 {{ r.bom_ref_count || 0 }} BOM</span>
            </div>
          </div>
          <div slot="priceSlot" slot-scope="t, r">
            <div>
              <b>¥{{ fmt(r.std_price, 6) }}</b>
              <a-tag v-if="Number(r.latest_trend_pct || 0) > 0" color="red" style="margin-left: 4px; font-size: 10px;">↑+{{ r.latest_trend_pct }}%</a-tag>
              <a-tag v-else-if="Number(r.latest_trend_pct || 0) < 0" color="green" style="margin-left: 4px; font-size: 10px;">↓{{ r.latest_trend_pct }}%</a-tag>
            </div>
            <div style="font-size: 11px; color: #15803d;">
              {{ r.brand_count || r.quote_count || 0 }}个品牌 · 低 ¥{{ fmt(r.best_price, 6) }}
            </div>
          </div>
        </a-table>
      </a-card>
    </a-col>

    <!-- 右侧：选中物料的多品牌自动对比 & Where-Used 反查 & 全量BOM联动改价 -->
    <a-col :md="14" :sm="24">
      <a-card :bordered="false" :loading="detailLoading">
        <template slot="title">
          <span v-if="activeDetail">
            物料品牌与成本详情 — {{ activeDetail.material.part_name }} {{ activeDetail.material.spec }}
          </span>
          <span v-else>请选择左侧公共物料查看各导入 BOM 的品牌价格差异</span>
        </template>
        <template slot="extra">
          <a-button size="small" type="primary" ghost icon="calculator" @click="$router.push('/bom/optimal')">
            去按BOM统计最优成本 →
          </a-button>
        </template>

        <div v-if="activeDetail">
          <!-- 核定单价 + 一键联动全量BOM -->
          <div class="std-bar">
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
              <div>编码: <b>{{ activeDetail.material.material_code }}</b> · 分类: <b>{{ activeDetail.material.category_type }}</b></div>
              <div>默认损耗: <b>{{ activeDetail.material.default_loss_rate }}%</b> · 已合并别名: <b>{{ (activeDetail.aliases || []).length }}</b></div>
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
          </a-tabs>
        </div>

        <a-empty v-else description="请从左侧点击任意物料查看其多家供应商报价与引用产品" style="padding: 60px 0;" />
      </a-card>
    </a-col>

    <!-- 合并重复物料确认弹窗 -->
    <a-modal v-model="mergeVisible" title="合并重复物料为一个标准主档" :confirmLoading="merging" @ok="confirmMerge">
      <div style="margin-bottom: 10px; font-size: 13px; color: #475569;">
        请选择保留哪一个作为<b>标准主物料</b>（其余选中项的报价与 BOM 引用将全部合并迁入，并自动记住为别名）：
      </div>
      <a-radio-group v-model="mergeTargetId">
        <div v-for="m in mergeCandidates" :key="m.id" style="margin-bottom: 6px;">
          <a-radio :value="m.id">
            <b>[{{ m.material_code }}]</b> {{ m.part_name }} {{ m.spec }} (¥{{ fmt(m.std_price, 6) }} · 引用 {{ m.bom_ref_count }} BOM)
          </a-radio>
        </div>
      </a-radio-group>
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
      catFilter: '',
      categoryOptions: ['原材料', '包装辅料', '加工制费', '人工费用'],
      matsLoading: false,
      materials: [],
      selectedKeys: [],
      erpSuppliers: ['嘉立创'],

      detailLoading: false,
      activeDetail: null,
      editStdPrice: 0,
      recalcing: false,
      lastRecalcDiffs: [],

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

      mergeVisible: false,
      merging: false,
      mergeTargetId: null,
      mergeCandidates: [],

      matCols: [
        { title: '物料规格 / 编码 / 引用数', key: 'spec', scopedSlots: { customRender: 'specSlot' } },
        { title: '核定标准价 / 最低报价', key: 'price', width: 145, align: 'right', scopedSlots: { customRender: 'priceSlot' } }
      ]
    }
  },
  created () {
    this.loadSuppliers()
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
        if (list.indexOf('嘉立创') === -1) list.unshift('嘉立创')
        this.erpSuppliers = list
      }).catch(() => {})
    },
    loadMaterials () {
      this.matsLoading = true
      return bomHttp.get('/api/erp-bom/master-materials', {
        params: { q: this.matQuery || '', category_type: this.catFilter || '' }
      }).then(r => {
        const items = (r.data && r.data.items) || []
        this.materials = items
        const defaults = ['原材料', '包装辅料', '加工制费', '人工费用']
        const merged = [...defaults]
        this.categoryOptions.forEach(c => { if (c && merged.indexOf(c) === -1) merged.push(c) })
        items.forEach(m => { if (m.category_type && merged.indexOf(m.category_type) === -1) merged.push(m.category_type) })
        this.categoryOptions = merged
      }).catch(e => this.$message.error(bomErrMsg(e, '加载公共物料库失败'))).finally(() => {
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
          this.editStdPrice = Number((r.data && r.data.material && r.data.material.std_price) || 0)
        })
        .catch(e => this.$message.error(bomErrMsg(e, '加载详情失败')))
        .finally(() => { this.detailLoading = false })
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
    },
    onSelectChange (keys) {
      this.selectedKeys = keys || []
    },
    openMergeModal () {
      const map = {}
      this.materials.forEach(m => { map[m.id] = m })
      this.mergeCandidates = this.selectedKeys.map(k => map[k]).filter(Boolean)
      if (this.mergeCandidates.length < 2) return
      this.mergeTargetId = this.mergeCandidates[0].id
      this.mergeVisible = true
    },
    confirmMerge () {
      const srcIds = this.mergeCandidates.map(x => x.id).filter(id => id !== this.mergeTargetId)
      this.merging = true
      bomHttp.post('/api/erp-bom/master-materials/merge', {
        target_material_id: this.mergeTargetId,
        source_material_ids: srcIds
      }).then(() => {
        this.$message.success('重复物料已合并归档')
        this.mergeVisible = false
        this.selectedKeys = []
        this.loadMaterials()
        this.loadDetail(this.mergeTargetId)
      }).catch(e => this.$message.error(bomErrMsg(e, '合并失败'))).finally(() => { this.merging = false })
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
