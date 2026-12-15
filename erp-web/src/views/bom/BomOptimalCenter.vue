<template>
  <a-row :gutter="16">
    <a-col :md="24">
      <a-card :bordered="false">
        <template slot="title">
          <div style="display: flex; align-items: center; gap: 10px;">
            <span>根据 BOM 统计最优物料成本</span>
            <a-radio-group v-model="optMode" buttonStyle="solid" size="small" @change="onModeChange">
              <a-radio-button value="single">单款 BOM 算优</a-radio-button>
              <a-radio-button value="multi">多款 BOM 对比算优</a-radio-button>
            </a-radio-group>
          </div>
        </template>
        <template slot="extra">
          <a-button size="small" icon="shop" @click="$router.push('/bom/materials')">公共物料品牌报价 →</a-button>
          <a-button size="small" style="margin-left: 8px;" icon="profile" @click="$router.push('/bom/recipes')">产品BOM配方 →</a-button>
        </template>

        <!-- 顶栏算优条件控制区 -->
        <div class="ctrl-panel">
          <div v-if="optMode === 'single'" style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
            <span class="ctrl-lbl">选择 BOM 配方:</span>
            <a-select v-model="singleBomId" style="width: 300px;" showSearch @change="runAnalyze">
              <a-select-option v-for="b in allBoms" :key="b.id" :value="b.id">
                {{ b.bom_name }} (当前 ¥{{ fmt(b.total_cost, 4) }})
              </a-select-option>
            </a-select>
          </div>

          <div v-else>
            <div style="display: flex; justify-content: space-between; margin-bottom: 6px;">
              <span class="ctrl-lbl">勾选需要联合对比测算的多个产品 BOM（按单套最优品牌价格汇总对比）:</span>
              <a size="small" @click="selectAllMulti">全选</a>
            </div>
            <div style="display: flex; flex-wrap: wrap; gap: 8px; max-height: 120px; overflow-y: auto; padding: 6px; background: #fff; border: 1px solid #e2e8f0; border-radius: 4px;">
              <div v-for="bp in multiPlans" :key="bp.id" class="plan-chip">
                <a-checkbox v-model="bp.checked">{{ bp.bom_name }}</a-checkbox>
              </div>
            </div>
          </div>

          <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 10px;">
            <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
              <span style="font-size: 12px;">交期约束:</span>
              <a-select v-model="maxLeadTime" size="small" style="width: 125px;" @change="runAnalyze">
                <a-select-option value="ALL">不限交期</a-select-option>
                <a-select-option value="1">现货 (≤1天)</a-select-option>
                <a-select-option value="3">≤3天到货</a-select-option>
                <a-select-option value="7">≤7天到货</a-select-option>
                <a-select-option value="15">≤15天到货</a-select-option>
              </a-select>
              <a-checkbox v-model="includeExpired" @change="runAnalyze">包含过期参考价</a-checkbox>
              <a-button type="primary" size="small" icon="calculator" :loading="loading" @click="runAnalyze">统计最优成本</a-button>
            </div>

            <div style="display: flex; gap: 8px;">
              <a-button v-if="result" size="small" icon="download" :loading="exporting" @click="exportExcel">导出比价清单 (.xlsx)</a-button>
              <a-button
                v-if="optMode === 'single' && result && result.total_unit_savings > 0"
                type="primary"
                size="small"
                icon="check"
                :loading="applying"
                @click="applyOptimal"
              >
                采纳最优方案更新此 BOM (单套降 ¥{{ fmt(result.boms[0].savings_per_unit, 4) }})
              </a-button>
            </div>
          </div>
        </div>

        <a-spin :spinning="loading">
          <div v-if="result" style="margin-top: 14px;">
            <!-- 4 张核心对比卡片 -->
            <div class="kpi-grid">
              <div class="kpi-card">
                <div class="k-lbl">{{ optMode === 'single' ? '当前单套 BOM 成本' : '当前多款单套合计成本' }}</div>
                <div class="k-val">¥{{ fmt(result.current_total_cost, 4) }}</div>
              </div>
              <div class="kpi-card kpi-best">
                <div class="k-lbl">{{ optMode === 'single' ? '最优多品牌组合成本 (单套)' : '最优组合单套合计成本' }}</div>
                <div class="k-val" style="color: #15803d;">¥{{ fmt(result.optimal_total_cost, 4) }}</div>
              </div>
              <div class="kpi-card kpi-save">
                <div class="k-lbl">单套可节省金额</div>
                <div class="k-val" style="color: #dc2626;">
                  ¥{{ fmt(result.total_unit_savings, 4) }}
                  <span style="font-size: 13px;">(-{{ result.savings_pct }}%)</span>
                </div>
              </div>
              <div class="kpi-card">
                <div class="k-lbl">{{ optMode === 'single' ? '最优成本对应出厂价' : '对比方案总数' }}</div>
                <div v-if="optMode === 'single'" class="k-val" style="color: #1890ff;">¥{{ fmt(result.optimal_factory_cost, 4) }}</div>
                <div v-else class="k-val" style="color: #1890ff;">{{ result.bom_count }} 款 BOM</div>
                <div v-if="optMode === 'single'" class="k-sub">当前出厂价: ¥{{ fmt(result.current_factory_cost, 4) }}</div>
              </div>
            </div>

            <!-- 分品牌金额汇总 + 单一来源整包对比 -->
            <a-row :gutter="14" style="margin-top: 12px;">
              <a-col :md="14" :sm="24">
                <div class="sub-panel">
                  <div class="sp-title">最优方案分品牌/来源单套金额汇总（共 {{ (result.supplier_procurement_summary || []).length }} 个）</div>
                  <div class="sup-grid">
                    <div v-for="sg in (result.supplier_procurement_summary || [])" :key="sg.supplier_name" class="sup-item">
                      <div style="font-weight: 600;">{{ sg.supplier_name }}</div>
                      <div style="font-size: 12px; color: #475569;">
                        {{ sg.item_count }} 项 · <b style="color: #1890ff;">¥{{ fmt(sg.unit_amount, 4) }}</b> ({{ sg.share_pct }}%)
                      </div>
                    </div>
                  </div>
                </div>
              </a-col>
              <a-col :md="10" :sm="24">
                <div class="sub-panel">
                  <div class="sp-title">单一来源整包 vs 多品牌最优对比</div>
                  <div v-if="!(result.supplier_bundle_rankings && result.supplier_bundle_rankings.length)" style="font-size: 12px; color: #94a3b8;">
                    导入多份不同品牌的 BOM 后将自动在此展示品牌对比差价。
                  </div>
                  <div v-else style="max-height: 115px; overflow-y: auto;">
                    <div
                      v-for="br in result.supplier_bundle_rankings"
                      :key="br.supplier_name"
                      style="display: flex; justify-content: space-between; font-size: 12px; padding: 3px 0; border-bottom: 1px dashed #f1f5f9;"
                    >
                      <span><b>{{ br.supplier_name }}</b> (覆盖 {{ br.coverage_pct }}%)</span>
                      <span>
                        ¥{{ fmt(br.estimated_unit_total, 4) }}
                        <span style="color: #dc2626; margin-left: 4px;">({{ br.vs_optimal_diff >= 0 ? '+' : '' }}{{ fmt(br.vs_optimal_diff, 4) }})</span>
                      </span>
                    </div>
                  </div>
                </div>
              </a-col>
            </a-row>

            <!-- 逐行展开比价明细 -->
            <div style="margin: 14px 0 8px; display: flex; justify-content: space-between; align-items: center;">
              <span style="font-weight: 600;">逐物料最优品牌报价明细（点击左侧「+」展开即可对比各导入BOM的品牌单价）</span>
              <a-checkbox v-model="onlySavings">仅显示可降本 / 有多个品牌的物料</a-checkbox>
            </div>

            <a-table
              :columns="lineCols"
              :dataSource="filteredRows"
              :rowKey="(r, i) => (r.item_id || i) + '_' + r.bom_id"
              size="small"
              bordered
              :pagination="{ pageSize: 30, showSizeChanger: true }"
            >
              <div slot="specCol" slot-scope="t, r">
                <div style="font-weight: 600;">{{ r.part_name }} {{ r.spec }}</div>
                <div style="font-size: 11px; color: #64748b;">
                  <span v-if="optMode === 'multi'">[{{ r.bom_name }}] </span>
                  <span v-if="r.lcsc_code" style="color: #1890ff;">{{ r.lcsc_code }}</span>
                  <span> · 单套用量: {{ r.unit_qty }}</span>
                </div>
              </div>
              <span slot="curCol" slot-scope="t, r">
                <span v-if="r.supply_status === 'DNP'" style="color: #94a3b8;">不计入</span>
                <span v-else>¥{{ fmt(r.current_unit_price, 6) }}</span>
              </span>
              <div slot="supCol" slot-scope="t, r">
                <a-tag v-if="r.optimal_brand" color="purple">{{ r.optimal_brand }}</a-tag>
                <a-tag v-if="r.optimal_supplier && r.optimal_supplier !== r.optimal_brand" :color="r.optimal_supplier === '当前BOM基准价' ? 'default' : 'green'">{{ r.optimal_supplier }}</a-tag>
                <a-tag v-else-if="!r.optimal_brand" :color="r.optimal_supplier === '当前BOM基准价' ? 'default' : 'green'">{{ r.optimal_supplier }}</a-tag>
                <div v-if="r.optimal_mpn" style="font-size: 11px; color: #64748b;">MPN: {{ r.optimal_mpn }}</div>
              </div>
              <span slot="bestCol" slot-scope="t, r"><b style="color: #15803d;">¥{{ fmt(r.optimal_unit_price, 6) }}</b></span>
              <span slot="saveCol" slot-scope="t, r">
                <span v-if="r.savings_per_unit > 0" style="color: #dc2626; font-weight: 600;">-¥{{ fmt(r.savings_per_unit, 4) }}</span>
                <span v-else style="color: #94a3b8;">-</span>
              </span>
              <span slot="opCol" slot-scope="t, r">
                <a v-if="r.master_material_id" @click="goManageQuote(r.master_material_id)">品牌对比({{ r.candidates_count }})</a>
              </span>

              <!-- 展开直接横向对比全部候选品牌/供应商 -->
              <div slot="expandedRowRender" slot-scope="record" style="margin: 0; background: #fafafa; padding: 8px 12px;">
                <div v-if="record.candidates && record.candidates.length">
                  <div style="font-size: 12px; font-weight: 600; margin-bottom: 6px;">候选品牌 / 来源报价对比:</div>
                  <a-table
                    :dataSource="record.candidates"
                    :rowKey="(c, ci) => c.quote_id || ('c_' + ci)"
                    size="small"
                    bordered
                    :pagination="false"
                  >
                    <a-table-column title="品牌" width="130">
                      <template slot-scope="t, c"><a-tag v-if="c.brand" color="purple">{{ c.brand }}</a-tag><span v-else>{{ c.supplier_name }}</span> <a-tag v-if="c.is_preferred" color="blue">★首选</a-tag></template>
                    </a-table-column>
                    <a-table-column title="来源BOM / 渠道" dataIndex="supplier_name" width="140" />
                    <a-table-column title="原厂型号 / MPN" dataIndex="alt_mpn" width="130" />
                    <a-table-column title="含税单价" dataIndex="effective_unit_price" width="115">
                      <template slot-scope="t"><b style="color: #15803d;">¥{{ fmt(t, 6) }}</b></template>
                    </a-table-column>
                    <a-table-column title="较上次涨跌" width="125">
                      <template slot-scope="t, c">
                        <a-tag v-if="Number(c.price_change_pct || 0) > 0" color="red">↑ +{{ c.price_change_pct }}%</a-tag>
                        <a-tag v-else-if="Number(c.price_change_pct || 0) < 0" color="green">↓ {{ c.price_change_pct }}%</a-tag>
                        <span v-else style="color: #94a3b8;">平稳</span>
                      </template>
                    </a-table-column>
                    <a-table-column title="交期(天)" dataIndex="lead_time_days" width="75" />
                    <a-table-column title="有效期" dataIndex="valid_until" />
                  </a-table>
                </div>
                <span v-else style="font-size: 12px; color: #94a3b8;">暂无候选供应商报价数据。</span>
              </div>
            </a-table>
          </div>

          <a-empty v-else description="请先在「产品BOM配方」导入 BOM，然后选择方案统计最优物料成本" style="padding: 60px 0;" />
        </a-spin>
      </a-card>
    </a-col>
  </a-row>
</template>

<script>
import { bomErrMsg, bomHttp, fmtBomNum, triggerBlobDownload } from '@/utils/bomHttp'

export default {
  name: 'BomOptimalCenter',
  data () {
    return {
      optMode: 'single',
      allBoms: [],
      singleBomId: undefined,
      multiPlans: [],
      maxLeadTime: 'ALL',
      includeExpired: false,
      onlySavings: false,
      loading: false,
      applying: false,
      exporting: false,
      result: null,

      lineCols: [
        { title: '费用分类', dataIndex: 'category_type', width: 92 },
        { title: '物料规格 / 编码 / 用量', key: 'spec', scopedSlots: { customRender: 'specCol' } },
        { title: '当前单价', key: 'cur', width: 105, align: 'right', scopedSlots: { customRender: 'curCol' } },
        { title: '最优品牌 / 来源', key: 'sup', width: 185, scopedSlots: { customRender: 'supCol' } },
        { title: '最优单价', key: 'best', width: 112, align: 'right', scopedSlots: { customRender: 'bestCol' } },
        { title: '单套节省(¥)', key: 'save', width: 105, align: 'right', scopedSlots: { customRender: 'saveCol' } },
        { title: '操作', key: 'op', width: 105, align: 'center', scopedSlots: { customRender: 'opCol' } }
      ]
    }
  },
  computed: {
    filteredRows () {
      const rows = (this.result && this.result.items) || []
      if (!this.onlySavings) return rows
      return rows.filter(r => Number(r.savings_per_unit || 0) > 0 || Number(r.candidates_count || 0) > 1)
    }
  },
  created () {
    this.initData()
  },
  methods: {
    fmt (v, d) { return fmtBomNum(v, d) },
    initData () {
      this.loading = true
      bomHttp.get('/api/erp-bom').then(r => {
        const list = (r.data && r.data.items) || []
        this.allBoms = list
        this.multiPlans = list.map((b, i) => ({ id: b.id, bom_name: b.bom_name, checked: i < 5 }))
        const qBid = this.$route && this.$route.query && this.$route.query.bomId
        if (qBid && list.some(b => String(b.id) === String(qBid))) {
          this.singleBomId = Number(qBid)
        } else if (list.length > 0) {
          this.singleBomId = list[0].id
        }
        if (this.singleBomId) {
          return this.runAnalyze()
        }
      }).catch(e => this.$message.error(bomErrMsg(e, '加载BOM列表失败'))).finally(() => {
        this.loading = false
      })
    },
    onModeChange () {
      this.runAnalyze()
    },
    selectAllMulti () {
      this.multiPlans.forEach(p => { p.checked = true })
    },
    buildPayload () {
      const plans = this.optMode === 'single'
        ? (this.singleBomId ? [{ bom_id: this.singleBomId }] : [])
        : this.multiPlans.filter(p => p.checked).map(p => ({ bom_id: p.id }))
      return {
        bom_plans: plans,
        include_expired: Boolean(this.includeExpired),
        max_lead_time_days: this.maxLeadTime === 'ALL' ? null : Number(this.maxLeadTime)
      }
    },
    runAnalyze () {
      const payload = this.buildPayload()
      if (!payload.bom_plans.length) return
      this.loading = true
      return bomHttp.post('/api/erp-bom/optimal-analyze', payload)
        .then(r => { this.result = r.data })
        .catch(e => this.$message.error(bomErrMsg(e, '测算失败')))
        .finally(() => { this.loading = false })
    },
    applyOptimal () {
      if (!this.singleBomId) return
      this.applying = true
      bomHttp.post('/api/erp-bom/' + this.singleBomId + '/apply-optimal', {
        include_expired: Boolean(this.includeExpired),
        max_lead_time_days: this.maxLeadTime === 'ALL' ? null : Number(this.maxLeadTime)
      }).then(r => {
        const u = (r.data && r.data.updated) || {}
        this.$message.success('已采纳最优报价更新 BOM（V' + u.version_no + '：¥' + this.fmt(u.old_total_cost, 4) + ' → ¥' + this.fmt(u.new_total_cost, 4) + '）')
        this.runAnalyze()
      }).catch(e => this.$message.error(bomErrMsg(e, '采纳失败'))).finally(() => { this.applying = false })
    },
    exportExcel () {
      const payload = this.buildPayload()
      if (!payload.bom_plans.length) return
      this.exporting = true
      bomHttp.post('/api/erp-bom/optimal-export', payload, { responseType: 'blob' })
        .then(r => triggerBlobDownload(r.data, '景芯智ERP_BOM最优成本比价采购单.xlsx'))
        .catch(() => this.$message.error('导出失败'))
        .finally(() => { this.exporting = false })
    },
    goManageQuote (matId) {
      this.$router.push({ path: '/bom/materials', query: { materialId: String(matId) } })
    }
  }
}
</script>

<style scoped>
.ctrl-panel {
  padding: 12px 14px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}
.ctrl-lbl {
  font-weight: 600;
  font-size: 13px;
  color: #334155;
}
.plan-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
}
.kpi-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.kpi-card {
  flex: 1;
  min-width: 180px;
  padding: 10px 14px;
  background: #fafafa;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}
.kpi-card.kpi-best { background: #f0fdf4; border-color: #bbf7d0; }
.kpi-card.kpi-save { background: #fff1f2; border-color: #fecdd3; }
.k-lbl { font-size: 12px; color: #64748b; }
.k-val { font-size: 20px; font-weight: 700; color: #0f172a; margin: 2px 0; }
.k-sub { font-size: 11px; color: #64748b; }
.sub-panel {
  padding: 10px 12px;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #fff;
  height: 100%;
}
.sp-title { font-size: 12px; font-weight: 600; color: #334155; margin-bottom: 8px; }
.sup-grid { display: flex; flex-wrap: wrap; gap: 8px; }
.sup-item {
  padding: 6px 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  min-width: 170px;
}
</style>
