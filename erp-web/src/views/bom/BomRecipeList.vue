<template>
  <a-row :gutter="24">
    <a-col :md="24">
      <a-card :bordered="false">
        <!-- 顶部筛选与统一动作栏 -->
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 14px;">
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
            <a-input-search
              v-model="queryKeyword"
              placeholder="搜索BOM配方名称、关联商品条码或名称"
              style="width: 280px;"
              allowClear
              @search="loadList"
            />
            <a-button type="primary" icon="upload" @click="triggerUploadNew">导入BOM表 (.xlsx/.csv)</a-button>
            <a-button icon="plus" @click="openNewBlank">手工新建配方</a-button>
            <a-button icon="download" :loading="downloadingTpl" @click="downloadTemplate">下载标准模板</a-button>
            <a-button icon="setting" @click="configVisible = true">出厂价默认策略</a-button>
          </div>
        </div>

        <a-alert
          type="info"
          show-icon
          style="margin-bottom: 14px;"
          message="产品 BOM 配方中心：导入或维护各成品 SKU 的物料清单，自动沉淀共性物料至「公共物料与报价库」；确定成本后一键同步至「商品信息」的成本价。"
        />

        <!-- BOM 配方主表 -->
        <a-table
          rowKey="id"
          bordered
          size="middle"
          :loading="listLoading"
          :columns="columns"
          :dataSource="bomList"
          :scroll="{ x: 980 }"
          :pagination="{ pageSize: 15, showSizeChanger: true, pageSizeOptions: ['10', '15', '30', '50'] }"
        >
          <div slot="catBreakdown" slot-scope="t, r">
            <template v-if="r.category_breakdown && r.category_breakdown.length">
              <a-tag v-for="cb in r.category_breakdown" :key="cb.category" :color="catTagColor(cb.category)" style="margin-bottom: 2px;">
                {{ cb.category }} ¥{{ fmt(cb.cost, 2) }} ({{ cb.pct }}%)
              </a-tag>
            </template>
            <span v-else style="color: #94a3b8;">-</span>
          </div>

          <div slot="costCol" slot-scope="t, r">
            <div style="font-weight: 700; color: #1890ff;">BOM ¥{{ fmt(r.total_cost, 4) }}</div>
            <div style="font-size: 12px; color: #15803d;">出厂 ¥{{ fmt(r.factory_cost, 4) }}</div>
            <a-tag v-if="r.unresolved_count > 0" color="red" style="margin-top: 2px;">缺单价 {{ r.unresolved_count }} 项</a-tag>
          </div>

          <div slot="productCol" slot-scope="t, r">
            <div v-if="r.material_bar_code">
              <a-tag color="green">{{ r.material_bar_code }}</a-tag>
              <div style="font-size: 12px; color: #595959;">{{ r.material_name || '' }}</div>
              <a style="font-size: 12px;" @click="openBindProductModal(r)">更换商品</a>
            </div>
            <a-button v-else type="dashed" size="small" icon="link" @click="openBindProductModal(r)">绑定商品</a-button>
          </div>

          <span slot="opCol" slot-scope="t, r">
            <a @click="openDrawer(r.id)">编辑/定价</a>
            <a-divider type="vertical" />
            <a @click="cloneBom(r)">复制</a>
            <a-divider type="vertical" />
            <a-popconfirm title="确定将此产品BOM配方置为失效吗？" @confirm="removeBom(r.id)">
              <a style="color: #ff4d4f;">失效</a>
            </a-popconfirm>
          </span>
        </a-table>
      </a-card>
    </a-col>

    <!-- 右侧统一滑出编辑抽屉（零嵌套弹窗） -->
    <a-drawer
      :visible="drawerVisible"
      :title="draft && draft.id ? ('编辑 BOM 配方 — ' + draft.bom_name) : '新建 / 导入 BOM 配方'"
      width="86%"
      :maskClosable="false"
      @close="drawerVisible = false"
    >
      <div v-if="draft">
        <!-- 若导入Excel有多个Sheet，顶部提供切换 -->
        <div v-if="importedBatch.length > 1" style="margin-bottom: 10px; padding: 8px 12px; background: #eff6ff; border-radius: 4px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
          <div>
            <span style="font-weight: 600; margin-right: 8px;">识别出 {{ importedBatch.length }} 个BOM配方：</span>
            <a-radio-group v-model="importedIdx" size="small" @change="switchImportedDraft">
              <a-radio-button v-for="(b, idx) in importedBatch" :key="idx" :value="idx">{{ b.bom_name }}</a-radio-button>
            </a-radio-group>
          </div>
          <a-button type="primary" size="small" :loading="saving" @click="saveAllImported">批量保存全部 ({{ importedBatch.length }}个)</a-button>
        </div>

        <!-- 配方基本信息与关联成品 -->
        <a-row :gutter="12" style="margin-bottom: 12px;">
          <a-col :md="6" :sm="24">
            <div class="lbl">BOM 配方名称 *</div>
            <a-input v-model="draft.bom_name" placeholder="例如：智能门磁传感器" />
          </a-col>
          <a-col :md="8" :sm="24">
            <div class="lbl">绑定商品（同步至「商品信息 → 成本价」）</div>
            <a-select
              showSearch
              allowClear
              :value="draft.material_bar_code || undefined"
              placeholder="输入成品条码或名称搜索"
              :filterOption="false"
              style="width: 100%;"
              @search="searchProducts"
              @change="onProductChange"
            >
              <a-select-option v-for="m in productOptions" :key="m.barCode" :value="m.barCode">
                {{ m.barCode }} | {{ m.name }} [现成本: ¥{{ m.purchaseDecimal || 0 }}]
              </a-select-option>
            </a-select>
          </a-col>
          <a-col :md="10" :sm="24">
            <div class="lbl">出厂价策略</div>
            <div style="display: flex; gap: 4px; align-items: center;">
              <a-select v-model="draft.pricing_mode" size="small" style="width: 112px;" @change="recalcDraft">
                <a-select-option value="MARKUP_PCT">加成 %</a-select-option>
                <a-select-option value="MARGIN_PCT">毛利率 %</a-select-option>
                <a-select-option value="FIXED_ADD">加固定金额</a-select-option>
                <a-select-option value="MULTIPLIER">倍率 ×</a-select-option>
                <a-select-option value="MANUAL">手动一口价</a-select-option>
              </a-select>
              <a-input-number v-model="draft.pricing_value" :step="1" :precision="4" size="small" style="flex: 1;" @change="recalcDraft" />
            </div>
          </a-col>
        </a-row>

        <!-- 汇总条 -->
        <div class="sum-strip">
          <div class="sum-box box-bom">
            <div class="s-t">单套 BOM 纯成本</div>
            <div class="s-v">¥{{ fmt(draft.total_cost, 4) }}</div>
            <div style="font-size: 11px; color: #475569;">通用料 ¥{{ fmt(sharedCostSum, 4) }} + 专属成本 ¥{{ fmt(exclusiveCostSum, 4) }}</div>
          </div>
          <div class="sum-box box-fc">
            <div class="s-t">折算出厂参考价 (+{{ Number(draft.factory_markup_pct || 0).toFixed(1) }}%)</div>
            <div class="s-v" style="color: #15803d;">¥{{ fmt(draft.factory_cost, 4) }}</div>
          </div>
          <div class="sum-box box-cats">
            <div class="s-t">成本构成分布（按实际费用分类动态汇总）</div>
            <div class="cat-pills">
              <template v-if="draft.category_breakdown && draft.category_breakdown.length">
                <a-tag v-for="cb in draft.category_breakdown" :key="cb.category" :color="catTagColor(cb.category)" style="margin: 2px 4px 2px 0;">
                  {{ cb.category }}：¥{{ fmt(cb.cost, 4) }} ({{ cb.pct }}%)
                </a-tag>
              </template>
              <span v-else style="font-size: 12px; color: #94a3b8;">暂无有效成本行</span>
            </div>
          </div>
        </div>

        <a-alert
          v-if="draft.unresolved_count > 0"
          type="error"
          show-icon
          style="margin: 10px 0;"
          :message="'存在 ' + draft.unresolved_count + ' 项缺单价物料，请补全单价或设为「不计入」！'"
        />

        <a-tabs v-model="drawerTab" style="margin-top: 8px;">
          <a-tab-pane key="items" :tab="'通用物料清单 (' + sharedItems.length + '项)'">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
              <div style="display: flex; gap: 8px; align-items: center;">
                <a-button size="small" type="primary" ghost icon="plus" @click="addLine('SHARED')">+ 新增通用物料行</a-button>
                <a-checkbox v-model="onlyMissing" style="margin-left: 8px;">仅看缺单价项</a-checkbox>
                <span style="font-size: 12px; color: #8c8c8c;">自动归集至「物料中心」</span>
              </div>
              <a-checkbox v-if="hasAePlugin" v-model="syncToAe">同步商品成本价时连带更新速卖通关联SKU</a-checkbox>
            </div>

            <a-table
              :columns="itemCols"
              :dataSource="visibleSharedItems"
              :rowKey="(r, i) => r._uid || r.id || ('r_' + i)"
              size="small"
              bordered
              :scroll="{ x: 1660, y: 360 }"
              :pagination="false"
            >
              <span slot="matPickSlot" slot-scope="t, r">
                <a-select
                  showSearch
                  allowClear
                  size="small"
                  :value="r.master_material_id || undefined"
                  placeholder="搜索物料库"
                  :filterOption="filterMatOption"
                  style="width: 100%;"
                  @change="val => onPickMasterMaterial(r, val)"
                >
                  <a-select-option
                    v-for="m in masterMaterials"
                    :key="m.id"
                    :value="m.id"
                    :data-search="[m.part_name, m.spec, m.footprint, m.brand, m.lcsc_code, m.mpn].filter(Boolean).join(' ').toLowerCase()"
                  >
                    {{ m.spec || m.part_name }}{{ m.footprint ? ' (' + m.footprint + ')' : '' }}{{ m.brand ? ' · ' + m.brand : '' }}
                  </a-select-option>
                </a-select>
              </span>
              <span slot="partNameSlot" slot-scope="t, r">
                <a-input v-model="r.part_name" size="small" placeholder="名称" @change="onManualFieldEdit(r)" />
              </span>
              <span slot="specSlot" slot-scope="t, r">
                <a-input v-model="r.spec" size="small" placeholder="规格 / Comment" @change="onManualFieldEdit(r)" />
              </span>
              <span slot="designatorSlot" slot-scope="t, r">
                <a-input v-model="r.designator" size="small" placeholder="位号" />
              </span>
              <span slot="footprintSlot" slot-scope="t, r">
                <a-input v-model="r.footprint" size="small" placeholder="封装(选填)" />
              </span>
              <span slot="qtySlot" slot-scope="t, r">
                <a-input-number v-model="r.unit_qty" :min="1" :step="1" :precision="0" size="small" style="width: 68px;" @change="recalcDraft" />
              </span>
              <span slot="lossSlot" slot-scope="t, r">
                <a-input-number v-model="r.loss_rate" :min="0" :max="100" :precision="1" size="small" style="width: 60px;" @change="recalcDraft" />
              </span>
              <span slot="priceSlot" slot-scope="t, r">
                <a-input-number v-model="r.unit_price" :min="0" :precision="6" size="small" style="width: 92px;" @change="onTaxInclChange(r)" />
              </span>
              <span slot="taxExclPriceSlot" slot-scope="t, r">
                <a-input-number v-model="r.tax_excl_unit_price" :min="0" :precision="6" size="small" style="width: 92px;" @change="onTaxExclChange(r)" />
              </span>
              <span slot="brandSlot" slot-scope="t, r">
                <a-input v-model="r.brand" size="small" placeholder="品牌" />
              </span>
              <span slot="packQtySlot" slot-scope="t, r">
                <a-input-number v-model="r.pack_qty" :min="1" :step="1000" :precision="0" size="small" style="width: 82px;" />
              </span>
              <span slot="supplierSlot" slot-scope="t, r">
                <a-auto-complete
                  v-model="r.source_channel"
                  :dataSource="erpSuppliers"
                  size="small"
                  style="width: 100%;"
                  placeholder="供应商"
                  :filterOption="(inp, opt) => opt.componentOptions.children[0].text.toLowerCase().indexOf((inp || '').toLowerCase()) >= 0"
                />
              </span>
              <span slot="remarkSlot" slot-scope="t, r">
                <a-input v-model="r.remark" size="small" placeholder="备注" />
              </span>
              <span slot="itemActionSlot" slot-scope="t, r">
                <a style="color: #ff4d4f;" @click="removeLine(r)">删</a>
              </span>
            </a-table>
          </a-tab-pane>

          <a-tab-pane key="exclusive" :tab="'本品专属成本 (' + exclusiveItems.length + '项 · 不进物料中心)'">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; flex-wrap: wrap; gap: 8px;">
              <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
                <a-button size="small" type="primary" ghost icon="plus" @click="addLine('EXCLUSIVE')">+ 新增专属成本行</a-button>
                <a-button size="small" icon="thunderbolt" @click="fillPresetExclusiveItems">一键填充常用专属项 (PCB/贴片/外壳/包装/说明书/人工/耗材)</a-button>
              </div>
              <span style="font-size: 12px; color: #64748b;">仅计入本产品 BOM 成本，不写入「物料中心」</span>
            </div>

            <a-table
              :columns="exclusiveCols"
              :dataSource="exclusiveItems"
              :rowKey="(r, i) => r._uid || r.id || ('ex_' + i)"
              size="small"
              bordered
              :scroll="{ x: 960, y: 360 }"
              :pagination="false"
            >
              <span slot="exNameSlot" slot-scope="t, r">
                <a-input v-model="r.part_name" size="small" placeholder="成本项名称 / 规格说明（如：PCB裸板、彩盒、人工）" />
              </span>
              <span slot="exSupSlot" slot-scope="t, r">
                <a-auto-complete
                  v-model="r.source_channel"
                  :dataSource="erpSuppliers"
                  size="small"
                  style="width: 100%;"
                  placeholder="供应商(选填)"
                />
              </span>
              <span slot="exQtySlot" slot-scope="t, r">
                <a-input-number v-model="r.unit_qty" :min="1" :step="1" :precision="0" size="small" style="width: 78px;" @change="recalcDraft" />
              </span>
              <span slot="exPriceSlot" slot-scope="t, r">
                <a-input-number v-model="r.unit_price" :min="0" :precision="6" size="small" style="width: 96px;" @change="onTaxInclChange(r)" />
              </span>
              <span slot="exTaxExclSlot" slot-scope="t, r">
                <a-input-number v-model="r.tax_excl_unit_price" :min="0" :precision="6" size="small" style="width: 96px;" @change="onTaxExclChange(r)" />
              </span>
              <span slot="exRemarkSlot" slot-scope="t, r">
                <a-input v-model="r.remark" size="small" placeholder="备注(选填)" />
              </span>
              <span slot="exActSlot" slot-scope="t, r">
                <a style="color: #ff4d4f;" @click="removeLine(r)">删</a>
              </span>
            </a-table>
          </a-tab-pane>

          <a-tab-pane v-if="draft.versions && draft.versions.length" key="versions" :tab="'历史版本 (' + draft.versions.length + ')'">
            <a-table :dataSource="draft.versions" rowKey="id" size="small" bordered :pagination="false">
              <a-table-column title="版本" dataIndex="version_no" width="75"><template slot-scope="t"><a-tag color="blue">V{{ t }}</a-tag></template></a-table-column>
              <a-table-column title="BOM成本" dataIndex="total_cost" width="115"><template slot-scope="t">¥{{ fmt(t, 4) }}</template></a-table-column>
              <a-table-column title="出厂价" dataIndex="factory_cost" width="115"><template slot-scope="t"><b style="color:#15803d">¥{{ fmt(t, 4) }}</b></template></a-table-column>
              <a-table-column title="变更说明" dataIndex="source_file" />
              <a-table-column title="时间" dataIndex="create_time" width="170" />
            </a-table>
          </a-tab-pane>
        </a-tabs>

        <div style="margin-top: 16px; display: flex; justify-content: flex-end; gap: 8px;">
          <a-button @click="drawerVisible = false">取消</a-button>
          <a-button :loading="saving" @click="saveDraft(false)">仅保存 BOM</a-button>
          <a-button type="primary" icon="check" :loading="saving" @click="saveDraft(true)">
            保存并同步商品「成本价」 (¥{{ fmt(draft.factory_cost, 4) }})
          </a-button>
        </div>
      </div>
    </a-drawer>

    <!-- 隐藏文件选择器 -->
    <input ref="fileInput" type="file" accept=".xlsx,.xls,.csv" style="display:none" @change="onFilePicked" />

    <!-- 快捷绑定商品弹窗 -->
    <a-modal
      v-model="bindModalVisible"
      :title="'绑定商品 — ' + (bindTarget ? bindTarget.bom_name : '')"
      :confirmLoading="bindingProduct"
      @ok="confirmBindProduct"
    >
      <div style="margin-bottom: 10px; font-size: 13px; color: #475569;">
        选择「基础资料 → 商品信息」中的对应商品，绑定后可将 BOM 折算出厂价一键同步至该商品的「成本价」。
      </div>
      <a-select
        showSearch
        allowClear
        v-model="bindBarCode"
        placeholder="输入商品条码或名称搜索（支持实时模糊检索）"
        :filterOption="false"
        style="width: 100%; margin-bottom: 12px;"
        @search="searchProducts"
      >
        <a-select-option v-for="m in productOptions" :key="m.barCode" :value="m.barCode">
          {{ m.barCode }} | {{ m.name }} {{ m.standard ? '(' + m.standard + ')' : '' }} [现成本: ¥{{ m.purchaseDecimal || 0 }}]
        </a-select-option>
      </a-select>
      <a-checkbox v-model="bindPushCost" :disabled="!bindBarCode">
        确定后立即将出厂价 (¥{{ bindTarget ? fmt(bindTarget.factory_cost, 4) : '0' }}) 同步至商品「成本价」
      </a-checkbox>
    </a-modal>

    <!-- 出厂价默认策略配置弹窗 -->
    <a-modal v-model="configVisible" title="默认出厂价策略配置" :confirmLoading="savingConfig" @ok="saveConfig">
      <div style="margin-bottom: 10px;">
        <span style="margin-right: 8px;">默认定价方式:</span>
        <a-select v-model="cfgForm.default_pricing_mode" style="width: 180px;">
          <a-select-option value="MARKUP_PCT">加成比例 (%)</a-select-option>
          <a-select-option value="MARGIN_PCT">毛利率倒算 (%)</a-select-option>
          <a-select-option value="FIXED_ADD">BOM + 固定金额(¥)</a-select-option>
          <a-select-option value="MULTIPLIER">BOM × 倍率</a-select-option>
        </a-select>
      </div>
      <div style="margin-bottom: 10px;">
        <span style="margin-right: 8px;">策略数值:</span>
        <a-input-number v-model="cfgForm.default_pricing_value" :precision="2" style="width: 140px;" />
      </div>
      <a-checkbox v-model="cfgForm.apply_to_existing">同时应用到现有全部已保存 BOM 方案</a-checkbox>
    </a-modal>
  </a-row>
</template>

<script>
import { bomErrMsg, bomHttp, fmtBomNum, triggerBlobDownload } from '@/utils/bomHttp'

export default {
  name: 'BomRecipeList',
  data () {
    return {
      queryKeyword: '',
      listLoading: false,
      bomList: [],
      downloadingTpl: false,
      hasAePlugin: false,
      syncToAe: true,

      drawerVisible: false,
      drawerTab: 'items',
      saving: false,
      onlyMissing: false,
      draft: null,
      importedBatch: [],
      importedIdx: 0,
      productOptions: [],
      masterMaterials: [],
      erpSuppliers: [],
      categorySuggestions: ['原材料', '电子料'],
      exclusiveCategorySuggestions: ['PCB', '贴片', '外壳', '包装', '说明书', '人工', '耗材'],

      configVisible: false,
      savingConfig: false,
      cfgForm: { default_pricing_mode: 'MARKUP_PCT', default_pricing_value: 0, default_rounding_mode: 'NONE', apply_to_existing: false },

      bindModalVisible: false,
      bindingProduct: false,
      bindTarget: null,
      bindBarCode: undefined,
      bindPushCost: true,

      columns: [
        { title: '序号', key: 'seq', width: 54, align: 'center', customRender: (t, r, i) => i + 1 },
        { title: 'BOM 配方名称', dataIndex: 'bom_name', width: 220 },
        { title: '费用构成 (单套)', key: 'cats', scopedSlots: { customRender: 'catBreakdown' } },
        { title: 'BOM纯成本 / 出厂价', key: 'cost', width: 155, align: 'right', scopedSlots: { customRender: 'costCol' } },
        { title: '绑定商品', key: 'prod', width: 175, scopedSlots: { customRender: 'productCol' } },
        { title: '操作', key: 'op', width: 195, align: 'center', scopedSlots: { customRender: 'opCol' } }
      ],
      itemCols: [
        { title: '序号', key: 'seq', width: 50, align: 'center', customRender: (t, r, i) => i + 1 },
        { title: '选用现有物料', key: 'matPick', width: 175, scopedSlots: { customRender: 'matPickSlot' } },
        { title: '名称', key: 'partName', width: 98, scopedSlots: { customRender: 'partNameSlot' } },
        { title: '规格', key: 'spec', width: 165, scopedSlots: { customRender: 'specSlot' } },
        { title: '位号', key: 'designator', width: 105, scopedSlots: { customRender: 'designatorSlot' } },
        { title: '封装', key: 'footprint', width: 105, scopedSlots: { customRender: 'footprintSlot' } },
        { title: '用量', key: 'qty', width: 80, align: 'center', scopedSlots: { customRender: 'qtySlot' } },
        { title: '损耗%', key: 'loss', width: 72, align: 'center', scopedSlots: { customRender: 'lossSlot' } },
        { title: '含税单价(¥)', key: 'price', width: 108, align: 'center', scopedSlots: { customRender: 'priceSlot' } },
        { title: '不含税单价(¥)', key: 'taxExclPrice', width: 112, align: 'center', scopedSlots: { customRender: 'taxExclPriceSlot' } },
        { title: '品牌', key: 'brand', width: 120, scopedSlots: { customRender: 'brandSlot' } },
        { title: '最小包装', key: 'packQty', width: 96, align: 'center', scopedSlots: { customRender: 'packQtySlot' } },
        { title: '供应商', key: 'supplier', width: 125, scopedSlots: { customRender: 'supplierSlot' } },
        { title: '备注', key: 'remark', width: 120, scopedSlots: { customRender: 'remarkSlot' } },
        { title: '操作', key: 'act', width: 54, align: 'center', fixed: 'right', scopedSlots: { customRender: 'itemActionSlot' } }
      ],
      exclusiveCols: [
        { title: '序号', key: 'seq', width: 50, align: 'center', customRender: (t, r, i) => i + 1 },
        { title: '名称 / 规格说明', key: 'exName', width: 260, scopedSlots: { customRender: 'exNameSlot' } },
        { title: '供应商(选填)', key: 'exSup', width: 150, scopedSlots: { customRender: 'exSupSlot' } },
        { title: '用量', key: 'exQty', width: 86, align: 'center', scopedSlots: { customRender: 'exQtySlot' } },
        { title: '含税单价(¥)', key: 'exPrice', width: 112, align: 'center', scopedSlots: { customRender: 'exPriceSlot' } },
        { title: '不含税单价(¥)', key: 'exTaxExcl', width: 118, align: 'center', scopedSlots: { customRender: 'exTaxExclSlot' } },
        { title: '备注', key: 'exRemark', width: 160, scopedSlots: { customRender: 'exRemarkSlot' } },
        { title: '操作', key: 'exAct', width: 56, align: 'center', scopedSlots: { customRender: 'exActSlot' } }
      ]
    }
  },
  computed: {
    sharedItems () {
      const items = (this.draft && this.draft.items) || []
      return items.filter(it => (it.item_scope || 'SHARED') !== 'EXCLUSIVE')
    },
    visibleSharedItems () {
      if (!this.onlyMissing) return this.sharedItems
      return this.sharedItems.filter(it => it.supply_status === 'MISSING_PRICE')
    },
    exclusiveItems () {
      const items = (this.draft && this.draft.items) || []
      return items.filter(it => (it.item_scope || 'SHARED') === 'EXCLUSIVE')
    },
    sharedCostSum () {
      if (this.draft && this.draft.shared_cost !== undefined) return Number(this.draft.shared_cost || 0)
      return this.sharedItems.reduce((s, it) => s + Number(it.line_cost || 0), 0)
    },
    exclusiveCostSum () {
      if (this.draft && this.draft.exclusive_cost !== undefined) return Number(this.draft.exclusive_cost || 0)
      return this.exclusiveItems.reduce((s, it) => s + Number(it.line_cost || 0), 0)
    }
  },
  created () {
    this.loadList()
    this.searchProducts('')
    this.loadMasterMaterials()
    this.loadConfig()
    bomHttp.get('/api/system/plugins').then(r => {
      const list = (r.data && r.data.plugins) || []
      this.hasAePlugin = list.some(p => p.id === 'aliexpress')
    }).catch(() => {})
  },
  methods: {
    fmt (v, d) { return fmtBomNum(v, d) },
    catTagColor (cat) {
      const s = String(cat || '')
      if (s === '原材料' || s === '电子料') return 'blue'
      if (s === '加工制费' || s === 'PCB制造' || s === 'PCB/制程') return 'orange'
      if (s === '包装辅料' || s === '结构包材') return 'green'
      if (s === '人工费用' || s === '人工制费') return 'purple'
      return 'geekblue'
    },
    loadList () {
      this.listLoading = true
      bomHttp.get('/api/erp-bom', { params: { q: this.queryKeyword || '' } })
        .then(r => { this.bomList = (r.data && r.data.items) || [] })
        .catch(e => this.$message.error(bomErrMsg(e, '加载BOM配方列表失败')))
        .finally(() => { this.listLoading = false })
    },
    loadConfig () {
      bomHttp.get('/api/erp-bom/config').then(r => {
        if (r.data) {
          this.cfgForm.default_pricing_mode = r.data.default_pricing_mode || 'MARKUP_PCT'
          this.cfgForm.default_pricing_value = Number(r.data.default_pricing_value || 0)
          this.cfgForm.default_rounding_mode = r.data.default_rounding_mode || 'NONE'
        }
      }).catch(() => {})
    },
    saveConfig () {
      this.savingConfig = true
      bomHttp.post('/api/erp-bom/config', {
        ...this.cfgForm,
        default_markup_pct: this.cfgForm.default_pricing_mode === 'MARKUP_PCT' ? Number(this.cfgForm.default_pricing_value || 0) : 0
      }).then(() => {
        this.$message.success('默认策略已保存')
        this.configVisible = false
        this.loadList()
      }).catch(e => this.$message.error(bomErrMsg(e, '保存失败'))).finally(() => { this.savingConfig = false })
    },
    searchProducts (q) {
      bomHttp.get('/api/erp-bom/materials/search', { params: { q: q || '', limit: 50 } })
        .then(r => { this.productOptions = (r.data && r.data.items) || [] })
        .catch(() => {})
    },
    openBindProductModal (r) {
      this.bindTarget = r
      this.bindBarCode = r.material_bar_code || undefined
      this.bindPushCost = true
      this.searchProducts('')
      this.bindModalVisible = true
    },
    async confirmBindProduct () {
      if (!this.bindTarget) return
      const barCode = (this.bindBarCode || '').trim()
      const prod = this.productOptions.find(x => x.barCode === barCode)
      const matName = prod ? prod.name : (barCode ? (this.bindTarget.material_name || '') : '')
      this.bindingProduct = true
      try {
        const detRes = await bomHttp.get('/api/erp-bom/' + this.bindTarget.id)
        const fullBom = detRes.data
        fullBom.material_bar_code = barCode
        fullBom.material_name = matName
        await bomHttp.post('/api/erp-bom', fullBom)
        if (barCode && this.bindPushCost && Number(fullBom.factory_cost || 0) > 0) {
          const pr = await bomHttp.post('/api/erp-bom/' + this.bindTarget.id + '/push-erp', {
            bar_code: barCode,
            material_name: matName,
            sync_to_ae: this.hasAePlugin
          })
          this.$message.success('已同步商品 [' + barCode + '] 成本价 ¥' + this.fmt(pr.data.factory_cost, 4))
        } else {
          this.$message.success(barCode ? ('已绑定同步商品 [' + barCode + ']') : '已解除商品绑定')
        }
        this.bindModalVisible = false
        this.loadList()
      } catch (e) {
        this.$message.error(bomErrMsg(e, '同步商品失败'))
      } finally {
        this.bindingProduct = false
      }
    },
    onProductChange (barCode) {
      if (!this.draft) return
      this.draft.material_bar_code = barCode || ''
      const m = this.productOptions.find(x => x.barCode === barCode)
      this.draft.material_name = m ? m.name : ''
    },
    downloadTemplate () {
      this.downloadingTpl = true
      bomHttp.get('/api/erp-bom/template', { responseType: 'blob' })
        .then(r => triggerBlobDownload(r.data, '景芯智ERP_标准BOM成本模板.xlsx'))
        .catch(() => this.$message.error('模板下载失败'))
        .finally(() => { this.downloadingTpl = false })
    },
    loadMasterMaterials () {
      bomHttp.get('/api/erp-bom/master-materials')
        .then(r => { this.masterMaterials = (r.data && r.data.items) || [] })
        .catch(() => {})
      bomHttp.get('/api/erp-bom/suppliers')
        .then(r => {
          this.erpSuppliers = ((r.data && r.data.items) || []).map(x => x.supplier).filter(Boolean)
        })
        .catch(() => {})
    },
    filterMatOption (input, option) {
      const q = (input || '').trim().toLowerCase()
      if (!q) return true
      const attrSearch = option && option.data && option.data.attrs && option.data.attrs['data-search']
      if (attrSearch) return attrSearch.indexOf(q) >= 0
      const txt = option && option.componentOptions && option.componentOptions.children && option.componentOptions.children[0] && option.componentOptions.children[0].text
      return (txt || '').toLowerCase().indexOf(q) >= 0
    },
    onPickMasterMaterial (row, matId) {
      if (!matId) {
        this.$set(row, 'master_material_id', null)
        return
      }
      const m = this.masterMaterials.find(x => x.id === matId)
      if (!m) return
      this.$set(row, 'master_material_id', m.id)
      this.$set(row, 'part_name', m.part_name || '')
      this.$set(row, 'spec', m.spec || '')
      this.$set(row, 'footprint', m.footprint || '')
      this.$set(row, 'lcsc_code', m.lcsc_code || '')
      this.$set(row, 'mpn', m.mpn || '')
      this.$set(row, 'brand', m.brand || '')
      this.$set(row, 'pack_qty', Number(m.pack_qty || 1))
      this.$set(row, 'source_channel', m.default_supplier || m.preferred_supplier || row.source_channel || '')
      if (Number(m.default_loss_rate || 0) > 0) {
        this.$set(row, 'loss_rate', Number(m.default_loss_rate))
      }
      const p = Number(m.std_price || 0)
      this.$set(row, 'unit_price', p)
      this.$set(row, 'tax_excl_unit_price', p)
      this.$set(row, 'supply_status', p > 0 ? 'NORMAL' : 'MISSING_PRICE')
      this.recalcDraft()
    },
    onManualFieldEdit (row) {
      if (!row.master_material_id) return
      const m = this.masterMaterials.find(x => x.id === row.master_material_id)
      if (!m || (row.spec || '') !== (m.spec || '') || (row.lcsc_code || '') !== (m.lcsc_code || '')) {
        this.$set(row, 'master_material_id', null)
      }
    },
    triggerUploadNew () {
      this.$refs.fileInput.click()
    },
    onFilePicked (ev) {
      const f = ev.target.files && ev.target.files[0]
      if (!f) return
      const fd = new FormData()
      fd.append('file', f)
      this.loadMasterMaterials()
      bomHttp.post('/api/erp-bom/preview', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
        .then(r => {
          const boms = (r.data && r.data.boms) || []
          boms.forEach((b, bi) => {
            ;(b.items || []).forEach((it, ii) => { it._uid = 'u_' + bi + '_' + ii + '_' + Date.now() })
          })
          this.importedBatch = boms
          this.importedIdx = 0
          this.draft = this.importedBatch[0] || null
          this.drawerTab = 'items'
          this.onlyMissing = false
          this.drawerVisible = true
          this.$message.success('解析成功，共识别 ' + boms.length + ' 个BOM配方')
        })
        .catch(e => this.$message.error(bomErrMsg(e, '解析失败')))
        .finally(() => { ev.target.value = '' })
    },
    openNewBlank () {
      this.loadMasterMaterials()
      this.importedBatch = []
      this.draft = {
        id: null,
        bom_name: '新产品BOM配方',
        material_bar_code: '',
        material_name: '',
        source_type: 'STANDARD',
        calc_mode: 'unit',
        batch_qty: 1,
        tax_rate_pct: 0,
        pricing_mode: this.cfgForm.default_pricing_mode || 'MARKUP_PCT',
        pricing_value: Number(this.cfgForm.default_pricing_value || 0),
        rounding_mode: this.cfgForm.default_rounding_mode || 'NONE',
        total_cost: 0,
        factory_cost: 0,
        factory_markup_pct: 0,
        electronics_cost: 0,
        pcb_mfg_cost: 0,
        packaging_cost: 0,
        labor_other_cost: 0,
        category_breakdown: [],
        unresolved_count: 0,
        items: [{ _uid: 'init_1', master_material_id: null, item_scope: 'SHARED', part_name: '', spec: '', footprint: '', lcsc_code: '', brand: '', pack_qty: 1, source_channel: '', designator: '', unit_qty: 1, loss_rate: 0, unit_price: 0, tax_excl_unit_price: 0, supply_status: 'MISSING_PRICE', line_cost: 0, remark: '' }]
      }
      this.drawerTab = 'items'
      this.drawerVisible = true
      this.recalcDraft()
    },
    openDrawer (id) {
      this.loadMasterMaterials()
      bomHttp.get('/api/erp-bom/' + id).then(r => {
        const d = r.data
        if (d.tax_rate_pct === undefined || d.tax_rate_pct === null) d.tax_rate_pct = 0
        ;(d.items || []).forEach((it, idx) => {
          it._uid = 'e_' + id + '_' + idx
          it.unit_qty = Math.max(1, Math.round(Number(it.unit_qty || 1)))
          if ((it.item_scope || 'SHARED') === 'EXCLUSIVE' && !it.part_name && it.spec) {
            it.part_name = it.spec
          }
          if (Number(it.tax_excl_unit_price || 0) <= 0 && Number(it.unit_price || 0) > 0) {
            const rate = Number(d.tax_rate_pct || 0)
            it.tax_excl_unit_price = rate > 0 ? Number((Number(it.unit_price) / (1 + rate / 100)).toFixed(6)) : Number(it.unit_price)
          }
        })
        this.importedBatch = []
        this.draft = d
        this.drawerTab = 'items'
        this.onlyMissing = false
        this.drawerVisible = true
      }).catch(e => this.$message.error(bomErrMsg(e, '读取配方失败')))
    },
    switchImportedDraft () {
      this.draft = this.importedBatch[this.importedIdx] || null
    },
    addLine (scope) {
      if (!this.draft) return
      const isEx = scope === 'EXCLUSIVE'
      this.draft.items.unshift({
        _uid: 'n_' + Date.now() + '_' + Math.random().toString(36).slice(2, 6),
        master_material_id: null,
        item_scope: isEx ? 'EXCLUSIVE' : 'SHARED',
        part_name: '',
        spec: '',
        footprint: '',
        lcsc_code: '',
        brand: '',
        pack_qty: 1,
        source_channel: '',
        designator: '',
        unit_qty: 1,
        loss_rate: 0,
        unit_price: 0,
        tax_excl_unit_price: 0,
        supply_status: 'NORMAL',
        line_cost: 0,
        remark: ''
      })
      this.recalcDraft()
    },
    fillPresetExclusiveItems () {
      if (!this.draft) return
      const presets = ['PCB 裸板', 'SMT 贴片加工费', '产品外壳 / 塑胶件', '彩盒 / 包装盒', '产品说明书', '组装 / 测试人工', '生产辅料 / 耗材']
      const existingNames = new Set(this.exclusiveItems.map(x => String(x.part_name || '').trim()))
      let added = 0
      presets.forEach((name, idx) => {
        if (!existingNames.has(name)) {
          this.draft.items.push({
            _uid: 'ex_' + Date.now() + '_' + idx,
            master_material_id: null,
            item_scope: 'EXCLUSIVE',
            part_name: name,
            spec: '',
            footprint: '',
            lcsc_code: '',
            brand: '',
            pack_qty: 1,
            source_channel: '',
            designator: '',
            unit_qty: 1,
            loss_rate: 0,
            unit_price: 0,
            tax_excl_unit_price: 0,
            supply_status: 'NORMAL',
            line_cost: 0,
            remark: ''
          })
          added++
        }
      })
      if (added > 0) {
        this.$message.success('已补充 ' + added + ' 项常用专属成本，请按需填写单价')
        this.recalcDraft()
      } else {
        this.$message.info('常用专属成本项已全部存在')
      }
    },
    removeLine (row) {
      const idx = this.draft.items.indexOf(row)
      if (idx >= 0) {
        this.draft.items.splice(idx, 1)
        this.recalcDraft()
      }
    },
    onTaxInclChange (r) {
      const p = Number(r.unit_price || 0)
      if (Number(r.tax_excl_unit_price || 0) <= 0) {
        this.$set(r, 'tax_excl_unit_price', p)
      }
      if (p > 0 && r.supply_status === 'MISSING_PRICE') {
        r.supply_status = 'MANUAL_PRICE'
      }
      this.recalcDraft()
    },
    onTaxExclChange (r) {
      const p = Number(r.tax_excl_unit_price || 0)
      if (Number(r.unit_price || 0) <= 0) {
        this.$set(r, 'unit_price', p)
      }
      if (p > 0 && r.supply_status === 'MISSING_PRICE') {
        r.supply_status = 'MANUAL_PRICE'
      }
      this.recalcDraft()
    },
    recalcDraft () {
      const d = this.draft
      if (!d) return
      bomHttp.post('/api/erp-bom/recalc', {
        items: d.items || [],
        calc_mode: d.calc_mode || 'unit',
        batch_qty: Number(d.batch_qty || 1),
        pricing_mode: d.pricing_mode || 'MARKUP_PCT',
        pricing_value: Number(d.pricing_value || 0),
        rounding_mode: d.rounding_mode || 'NONE'
      }).then(r => {
        const res = r.data || {}
        d.total_cost = res.total_cost
        d.shared_cost = res.shared_cost
        d.exclusive_cost = res.exclusive_cost
        d.factory_cost = res.factory_cost
        d.factory_markup_pct = res.factory_markup_pct
        d.electronics_cost = res.electronics_cost
        d.pcb_mfg_cost = res.pcb_mfg_cost
        d.packaging_cost = res.packaging_cost
        d.labor_other_cost = res.labor_other_cost
        this.$set(d, 'category_breakdown', res.category_breakdown || [])
        d.unresolved_count = res.unresolved_count
        if (Array.isArray(res.items)) {
          res.items.forEach((ci, idx) => {
            if (d.items[idx]) {
              this.$set(d.items[idx], 'line_cost', ci.line_cost)
              this.$set(d.items[idx], 'supply_status', ci.supply_status)
            }
          })
        }
      }).catch(() => {})
    },
    async saveDraft (andPush) {
      if (!this.draft) return
      this.saving = true
      try {
        const res = await bomHttp.post('/api/erp-bom', this.draft)
        const saved = res.data
        this.draft = saved
        if (andPush) {
          if (!saved.material_bar_code) {
            this.$message.warning('BOM已保存，请先在上方「同步商品」选择商品后再同步成本价')
          } else {
            const pr = await bomHttp.post('/api/erp-bom/' + saved.id + '/push-erp', {
              bar_code: saved.material_bar_code,
              material_name: saved.material_name,
              sync_to_ae: this.syncToAe,
              pricing_mode: saved.pricing_mode,
              pricing_value: saved.pricing_value,
              rounding_mode: saved.rounding_mode
            })
            this.$message.success('已保存 BOM 并同步至「商品信息 → 成本价」 ¥' + this.fmt(pr.data.factory_cost, 4))
          }
        } else {
          this.$message.success('BOM 配方已保存并同步公共物料库')
        }
        this.drawerVisible = false
        this.loadList()
      } catch (e) {
        this.$message.error(bomErrMsg(e, '保存失败'))
      } finally {
        this.saving = false
      }
    },
    async saveAllImported () {
      this.saving = true
      try {
        for (const b of this.importedBatch) {
          await bomHttp.post('/api/erp-bom', b)
        }
        this.$message.success('已批量保存全部 ' + this.importedBatch.length + ' 个 BOM 配方')
        this.drawerVisible = false
        this.loadList()
      } catch (e) {
        this.$message.error(bomErrMsg(e, '批量保存失败'))
      } finally {
        this.saving = false
      }
    },
    cloneBom (r) {
      bomHttp.post('/api/erp-bom/' + r.id + '/clone').then(res => {
        const d = res.data || {}
        this.$message.success('已复制快照：' + (d.bom_name || '副本'))
        this.loadList()
      }).catch(e => this.$message.error(bomErrMsg(e, '复制BOM失败')))
    },
    removeBom (id) {
      bomHttp.delete('/api/erp-bom/' + id).then(() => {
        this.$message.success('已置为失效')
        this.loadList()
      }).catch(e => this.$message.error(bomErrMsg(e, '失效操作失败')))
    }
  }
}
</script>

<style scoped>
.lbl {
  font-size: 12px;
  color: #595959;
  margin-bottom: 4px;
  font-weight: 500;
}
.sum-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.sum-box {
  flex: 1;
  min-width: 130px;
  padding: 8px 12px;
  background: #fafafa;
  border: 1px solid #f0f0f0;
  border-radius: 4px;
}
.sum-box.box-bom {
  background: #eff6ff;
  border-color: #bfdbfe;
}
.sum-box.box-fc {
  background: #f0fdf4;
  border-color: #bbf7d0;
}
.sum-box.box-cats {
  flex: 2.2;
  min-width: 260px;
}
.cat-pills {
  margin-top: 4px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
}
.s-t { font-size: 11px; color: #64748b; }
.s-v { font-size: 18px; font-weight: 700; color: #1890ff; }
.s-v-sm { font-size: 15px; font-weight: 600; color: #334155; }
</style>
