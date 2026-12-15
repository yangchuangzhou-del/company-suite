<template>
  <div style="margin: 12px 12px 0px;">
    <a-card :bordered="false" class="erp-intro-card">
      <div class="erp-intro-head">
        <div>
          <span class="erp-intro-badge">景芯智 ERP · 企业级业财一体化平台</span>
          <h2 class="erp-intro-title">打通「采购 — 多仓库存 — BOM 成本 — 销售零售 — 财务总账」全链路闭环</h2>
          <p class="erp-intro-desc">
            景芯智 ERP 专注于制造与商贸企业的精细化日常运营管理，支持商品多属性/多单位/条码管理、BOM 物料清单与出厂价核算、采购入库与批发零售出库、多仓调拨组装、以及客户/供应商往来对账与财务收支结算；支持本机桌面运行与局域网多部门协同，并可通过「生态应用中心」按需扩展跨境电商等业务应用。
          </p>
        </div>
      </div>
      <a-row :gutter="12" class="erp-feature-row">
        <a-col :xs="24" :sm="12" :md="6">
          <div class="erp-feature-item">
            <div class="erp-feature-name">📦 多仓库存与商品档案</div>
            <div class="erp-feature-text">统一管理条码、多单位与库存上下限，支持盘点、调拨与组装拆卸单，库存流水实时可溯。</div>
          </div>
        </a-col>
        <a-col :xs="24" :sm="12" :md="6">
          <div class="erp-feature-item">
            <div class="erp-feature-name">🧩 BOM 核算与出厂定价</div>
            <div class="erp-feature-text">商品行内按原料单价与损耗率自动计算 BOM 成本，支持加成与取整规则快速生成标准出厂价。</div>
          </div>
        </a-col>
        <a-col :xs="24" :sm="12" :md="6">
          <div class="erp-feature-item">
            <div class="erp-feature-name">🧾 采销零售全流程单据</div>
            <div class="erp-feature-text">覆盖请购、采购入库、批发销售、零售收银与退换货全周期，审核状态与打印模板完备。</div>
          </div>
        </a-col>
        <a-col :xs="24" :sm="12" :md="6">
          <div class="erp-feature-item">
            <div class="erp-feature-name">💰 财务总账与生态扩展</div>
            <div class="erp-feature-text">集中处理收款、付款、收入支出与往来对账，并通过「生态应用中心」无缝对接跨境业务工作台。</div>
          </div>
        </a-col>
      </a-row>
    </a-card>
    <index-chart></index-chart>
  </div>
</template>

<script>
  import IndexChart from './IndexChart'

  export default {
    name: "Analysis",
    components: {
      IndexChart
    },
    data() {
      return {

      }
    },
    created() {

    },
    methods: {

    }
  }
</script>

<style scoped>
  .erp-intro-card {
    margin-bottom: 12px;
    border-radius: 6px;
  }
  .erp-intro-badge {
    display: inline-block;
    padding: 2px 10px;
    border-radius: 999px;
    background: #e6f7ff;
    color: #1890ff;
    font-size: 12px;
    font-weight: 600;
    margin-bottom: 6px;
  }
  .erp-intro-title {
    margin: 0 0 6px;
    font-size: 18px;
    font-weight: 600;
    color: #0f172a;
  }
  .erp-intro-desc {
    margin: 0 0 12px;
    font-size: 13px;
    color: #475569;
    line-height: 1.65;
  }
  .erp-feature-row {
    margin-top: 4px;
  }
  .erp-feature-item {
    padding: 10px 12px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    margin-bottom: 8px;
  }
  .erp-feature-name {
    font-size: 13px;
    font-weight: 600;
    color: #0f172a;
    margin-bottom: 3px;
  }
  .erp-feature-text {
    font-size: 12px;
    color: #64748b;
    line-height: 1.55;
  }
</style>