<template>
  <el-drawer
    :model-value="modelValue"
    :title="drawerTitle"
    size="84%"
    destroy-on-close
    @close="closeDrawer"
  >
    <div v-loading="loading" class="mat-editor-wrap">
      <el-tabs v-model="activeTab">
        <!-- ==================== Tab 1: 基本信息 ==================== -->
        <el-tab-pane label="基本信息" name="1">
          <div class="mat-grid-4">
            <div class="mat-field">
              <label>名称 <span class="req">*</span></label>
              <el-input v-model.trim="form.name" placeholder="请输入商品名称" maxlength="100" />
            </div>
            <div class="mat-field">
              <label>规格</label>
              <el-input v-model.trim="form.standard" placeholder="请输入规格" maxlength="100" />
            </div>
            <div class="mat-field">
              <label>型号</label>
              <el-input v-model.trim="form.model" placeholder="请输入型号" maxlength="100" />
            </div>
            <div class="mat-field">
              <label>单位 <span class="req">*</span></label>
              <div style="display: flex; align-items: center; gap: 8px;">
                <el-select
                  v-if="!unitChecked"
                  v-model="form.unit"
                  filterable
                  allow-create
                  default-first-option
                  placeholder="选择或输入单位"
                  style="flex: 1;"
                  @change="onSingleUnitChange"
                >
                  <el-option v-for="u in singleUnitOptions" :key="u" :label="u" :value="u" />
                </el-select>
                <el-select
                  v-else
                  v-model="form.unitId"
                  filterable
                  placeholder="选择多单位"
                  style="flex: 1;"
                  @change="onManyUnitChange"
                >
                  <el-option v-for="u in unitList" :key="u.id" :label="u.name" :value="u.id" />
                </el-select>
                <el-checkbox v-model="unitChecked" style="white-space: nowrap;" @change="onUnitModeToggle">多单位</el-checkbox>
              </div>
            </div>

            <div class="mat-field">
              <label>类型</label>
              <el-select v-model="form.materialType" style="width: 100%;" @change="applyDepotFilterByMaterialType">
                <el-option label="成品" value="PRODUCT" />
                <el-option label="原材料" value="MATERIAL" />
                <el-option label="半成品" value="SEMI" />
              </el-select>
            </div>
            <div class="mat-field">
              <label>类别</label>
              <el-tree-select
                v-model="form.categoryId"
                :data="categoryTree"
                :props="{ label: 'title', value: 'key', children: 'children' }"
                check-strictly
                clearable
                filterable
                placeholder="请选择商品类别"
                style="width: 100%;"
              />
            </div>
            <div class="mat-field">
              <label>品牌</label>
              <el-input v-model.trim="form.brand" placeholder="请输入品牌" />
            </div>
            <div class="mat-field">
              <label>默认供应商</label>
              <el-select v-model="form.defaultSupplierId" filterable clearable placeholder="请选择默认供应商" style="width: 100%;">
                <el-option v-for="sup in supplierList" :key="sup.id" :label="sup.supplier" :value="sup.id" />
              </el-select>
            </div>
          </div>

          <!-- 多属性 / SKU 维度选择器 -->
          <div class="mat-sku-box">
            <div class="mat-grid-4">
              <div class="mat-field">
                <div style="display: flex; justify-content: space-between; align-items: center;">
                  <label>多属性（最多3项）</label>
                  <el-button v-if="!attributeLocked" link size="small" @click="openQuickAttrModal">+ 快速新增属性</el-button>
                </div>
                <el-select
                  v-model="form.manySku"
                  multiple
                  :multiple-limit="3"
                  filterable
                  clearable
                  :disabled="attributeLocked"
                  placeholder="颜色 / 尺寸等变体维度"
                  style="width: 100%;"
                  @change="onManySkuChange"
                >
                  <el-option v-for="attr in materialAttributeList" :key="attr.value" :label="attr.name" :value="attr.value" />
                </el-select>
              </div>

              <div v-if="form.manySku.length >= 1" class="mat-field">
                <label>{{ skuTitles[0] }}</label>
                <div style="display: flex; gap: 4px;">
                  <el-select v-model="form.skuOne" multiple filterable placeholder="选择属性值" style="flex: 1;" @change="regenerateSkuRows">
                    <el-option v-for="opt in skuLists[0]" :key="opt.value" :label="opt.name" :value="opt.value" />
                  </el-select>
                  <el-popover placement="bottom" width="220" trigger="click">
                    <template #reference><el-button size="small" style="padding: 0 8px;">+</el-button></template>
                    <div style="display: flex; gap: 6px;">
                      <el-input v-model="quickSkuVal[0]" size="small" placeholder="补充新属性值" @keyup.enter="appendSkuValue(0)" />
                      <el-button size="small" type="primary" @click="appendSkuValue(0)">加</el-button>
                    </div>
                  </el-popover>
                </div>
              </div>

              <div v-if="form.manySku.length >= 2" class="mat-field">
                <label>{{ skuTitles[1] }}</label>
                <div style="display: flex; gap: 4px;">
                  <el-select v-model="form.skuTwo" multiple filterable placeholder="选择属性值" style="flex: 1;" @change="regenerateSkuRows">
                    <el-option v-for="opt in skuLists[1]" :key="opt.value" :label="opt.name" :value="opt.value" />
                  </el-select>
                  <el-popover placement="bottom" width="220" trigger="click">
                    <template #reference><el-button size="small" style="padding: 0 8px;">+</el-button></template>
                    <div style="display: flex; gap: 6px;">
                      <el-input v-model="quickSkuVal[1]" size="small" placeholder="补充新属性值" @keyup.enter="appendSkuValue(1)" />
                      <el-button size="small" type="primary" @click="appendSkuValue(1)">加</el-button>
                    </div>
                  </el-popover>
                </div>
              </div>

              <div v-if="form.manySku.length >= 3" class="mat-field">
                <label>{{ skuTitles[2] }}</label>
                <div style="display: flex; gap: 4px;">
                  <el-select v-model="form.skuThree" multiple filterable placeholder="选择属性值" style="flex: 1;" @change="regenerateSkuRows">
                    <el-option v-for="opt in skuLists[2]" :key="opt.value" :label="opt.name" :value="opt.value" />
                  </el-select>
                  <el-popover placement="bottom" width="220" trigger="click">
                    <template #reference><el-button size="small" style="padding: 0 8px;">+</el-button></template>
                    <div style="display: flex; gap: 6px;">
                      <el-input v-model="quickSkuVal[2]" size="small" placeholder="补充新属性值" @keyup.enter="appendSkuValue(2)" />
                      <el-button size="small" type="primary" @click="appendSkuValue(2)">加</el-button>
                    </div>
                  </el-popover>
                </div>
              </div>
            </div>
          </div>

          <!-- SKU / 条码与价格明细表 -->
          <div style="display: flex; align-items: center; justify-content: space-between; margin: 12px 0 8px; flex-wrap: wrap; gap: 8px;">
            <span style="font-size: 13px; font-weight: 600; color: #18181b;">条码、SKU 与价格明细</span>
            <div style="display: flex; gap: 6px; flex-wrap: wrap; align-items: center;">
              <el-button size="small" @click="addMeRow">+ 添加条码行</el-button>
              <el-button size="small" @click="openBatchBarcode">按前缀/自动重编条码</el-button>
              <template v-if="meRows.length > 1">
                <el-upload
                  :action="uploadAction"
                  :headers="uploadHeaders"
                  :data="{ biz: 'material' }"
                  :show-file-list="false"
                  accept="image/*"
                  :on-success="onBatchSkuImgUploaded"
                  style="display: inline-flex;"
                >
                  <el-button size="small">SKU 图片-批量</el-button>
                </el-upload>
                <el-button size="small" @click="openBatchPrice('purchaseDecimal', '成本价')">成本价-批量</el-button>
                <el-button size="small" @click="openBatchPrice('wholesaleDecimal', '销售价')">销售价-批量</el-button>
                <el-button size="small" @click="openBatchPrice('commodityDecimal', '零售价')">零售价-批量</el-button>
                <el-button size="small" @click="openBatchPrice('lowDecimal', '最低售价')">最低售价-批量</el-button>
              </template>
            </div>
          </div>

          <el-table :data="meRows" size="small" max-height="310" border>
            <el-table-column type="index" label="#" width="42" align="center" />
            <el-table-column label="条码 *" min-width="155">
              <template #default="{ row }">
                <el-input v-model.trim="row.barCode" size="small" placeholder="请输入条码" />
              </template>
            </el-table-column>
            <el-table-column label="单位 *" width="95">
              <template #default="{ row }">
                <el-input v-model.trim="row.commodityUnit" size="small" placeholder="单位" />
              </template>
            </el-table-column>
            <el-table-column v-if="showSkuCol" label="多属性" min-width="135">
              <template #default="{ row }">
                <el-input v-model="row.sku" size="small" readonly />
              </template>
            </el-table-column>
            <el-table-column label="SKU 图片" width="125" align="center">
              <template #default="{ row }">
                <div style="display: flex; align-items: center; justify-content: center; gap: 6px;">
                  <el-popover v-if="row.skuImg" placement="right" trigger="hover" width="220">
                    <template #reference>
                      <img :src="getImgUrl(row.skuImg)" style="width: 26px; height: 26px; object-fit: cover; border-radius: 4px; border: 1px solid #e4e4e7;" />
                    </template>
                    <img :src="getImgUrl(row.skuImg)" style="max-width: 196px; max-height: 196px; border-radius: 4px;" />
                  </el-popover>
                  <el-upload
                    :action="uploadAction"
                    :headers="uploadHeaders"
                    :data="{ biz: 'material' }"
                    :show-file-list="false"
                    accept="image/*"
                    :on-success="(res) => onSkuImgUploaded(res, row)"
                  >
                    <el-button link size="small">{{ row.skuImg ? '换图' : '上传' }}</el-button>
                  </el-upload>
                  <el-button v-if="row.skuImg" link type="danger" size="small" @click="row.skuImg = ''">删</el-button>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="成本价 (¥)" width="128">
              <template #default="{ row }">
                <el-input-number v-model="row.purchaseDecimal" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" @change="onBasePriceChange(row)" />
              </template>
            </el-table-column>
            <el-table-column label="销售价 (¥)" width="128">
              <template #default="{ row }">
                <el-input-number v-model="row.wholesaleDecimal" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" @change="onBasePriceChange(row)" />
              </template>
            </el-table-column>
            <el-table-column label="零售价 (¥)" width="128">
              <template #default="{ row }">
                <el-input-number v-model="row.commodityDecimal" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" @change="onBasePriceChange(row)" />
              </template>
            </el-table-column>
            <el-table-column label="最低售价 (¥)" width="128">
              <template #default="{ row }">
                <el-input-number v-model="row.lowDecimal" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" @change="onBasePriceChange(row)" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="56" align="center">
              <template #default="{ row, $index }">
                <el-button link type="danger" size="small" :disabled="meRows.length <= 1" @click="removeMeRow(row, $index)">删</el-button>
              </template>
            </el-table-column>
          </el-table>

          <div class="mat-field" style="margin-top: 12px;">
            <label>备注</label>
            <el-input v-model="form.remark" type="textarea" :rows="2" placeholder="选填商品备注说明" />
          </div>
        </el-tab-pane>

        <!-- ==================== Tab 2: 库存数量 ==================== -->
        <el-tab-pane label="库存数量" name="2">
          <div v-if="form.id" class="stock-summary-box">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
              <span style="font-weight: 600; color: #18181b;">当前实时库存分布（商品ID: #{{ form.id }}）</span>
              <span style="font-size: 13px; color: #52525b;">全仓合计实时库存：<b class="tabular-nums" style="color: #18181b; font-size: 15px;">{{ Math.round(Number(liveStockBreakdown.total_stock || 0)) }}</b></span>
            </div>
            <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px;">
              <div>
                <div class="mini-head">按仓库分布</div>
                <div v-if="nonZeroDepotStock.length">
                  <div v-for="d in nonZeroDepotStock" :key="d.depot_id" class="mini-row">
                    <span>{{ d.depot_name }}</span>
                    <b class="tabular-nums">{{ Math.round(Number(d.current_number || 0)) }}</b>
                  </div>
                </div>
                <div v-else class="mini-empty">暂无各仓实时库存</div>
              </div>
              <div>
                <div class="mini-head">按货架分布</div>
                <div v-if="(liveStockBreakdown.by_shelf || []).length">
                  <div v-for="s in liveStockBreakdown.by_shelf" :key="s.id" class="mini-row">
                    <span><span class="mono-tag">{{ s.location_code }}</span> {{ s.depot_name }}</span>
                    <b class="tabular-nums">{{ Math.round(Number(s.qty || 0)) }}</b>
                  </div>
                </div>
                <div v-else class="mini-empty">暂未登记分货架明细</div>
              </div>
              <div>
                <div class="mini-head">按 SKU 分布</div>
                <div v-if="(liveStockBreakdown.by_sku || []).length">
                  <div v-for="sk in liveStockBreakdown.by_sku" :key="sk.me_id" class="mini-row">
                    <span>{{ sk.bar_code }}<span v-if="sk.sku" style="color: #71717a;"> ({{ sk.sku }})</span></span>
                    <b class="tabular-nums">{{ Math.round(Number(sk.sku_stock || 0)) }}</b>
                  </div>
                </div>
                <div v-else class="mini-empty">-</div>
              </div>
            </div>
          </div>

          <div style="font-size: 12px; color: #71717a; margin-bottom: 8px;">
            {{ showSkuCol ? '多属性商品不支持录入期初库存（已锁定为只读），请前往「仓库管理 → 入库管理」按 SKU 录入入库单；此处仅可维护安全库存预警值。' : '期初库存与安全库存设置（日常入库请前往「仓库管理 → 入库管理」）' }}
          </div>
          <el-table :data="depotRows" size="small" border max-height="320">
            <el-table-column type="index" label="#" width="44" align="center" />
            <el-table-column prop="name" label="仓库" min-width="180" />
            <el-table-column label="期初库存数量" width="170" align="center">
              <template #default="{ row }">
                <span v-if="showSkuCol" style="font-size: 12px; color: #a1a1aa;">多属性不可录期初</span>
                <el-input-number v-else v-model="row.initStock" :min="0" :precision="0" :controls="false" size="small" style="width: 100%;" />
              </template>
            </el-table-column>
            <el-table-column label="最低安全库存" width="160">
              <template #default="{ row }">
                <el-input-number v-model="row.lowSafeStock" :min="0" :precision="0" :controls="false" size="small" style="width: 100%;" />
              </template>
            </el-table-column>
            <el-table-column label="最高安全库存" width="160">
              <template #default="{ row }">
                <el-input-number v-model="row.highSafeStock" :min="0" :precision="0" :controls="false" size="small" style="width: 100%;" />
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- ==================== Tab 3: 图片信息 ==================== -->
        <el-tab-pane label="图片信息" name="3">
          <div style="padding: 12px 0;">
            <div style="font-size: 12px; color: #71717a; margin-bottom: 12px;">商品图片最多 10 张，单张大小不超过 10MB</div>
            <div style="display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-start;">
              <div v-for="(img, idx) in imgList" :key="idx" class="img-card">
                <img :src="getImgUrl(img)" class="img-thumb" />
                <button class="img-del" @click="imgList.splice(idx, 1)">×</button>
              </div>
              <el-upload
                v-if="imgList.length < 10"
                :action="uploadAction"
                :headers="uploadHeaders"
                :data="{ biz: 'material' }"
                :show-file-list="false"
                accept="image/*"
                :on-success="onMainImgUploaded"
              >
                <div class="img-upload-btn">+ 上传图片</div>
              </el-upload>
            </div>
          </div>
        </el-tab-pane>
      </el-tabs>

      <div class="mat-footer">
        <span style="font-size: 12px; color: #71717a;">共 {{ meRows.length }} 条条码/SKU 明细</span>
        <div style="display: flex; gap: 10px;">
          <el-button @click="closeDrawer">取消</el-button>
          <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
        </div>
      </div>
    </div>

    <!-- 批量设价弹窗 -->
    <el-dialog v-model="batchPriceVisible" :title="`批量设置 ${batchPriceLabel}`" width="360px" append-to-body>
      <el-input-number v-model="batchPriceVal" :min="0" :precision="6" :controls="false" style="width: 100%;" />
      <template #footer>
        <el-button @click="batchPriceVisible = false">取消</el-button>
        <el-button type="primary" @click="confirmBatchPrice">应用到全部行</el-button>
      </template>
    </el-dialog>

    <!-- 批量重编条码弹窗 -->
    <el-dialog v-model="batchBarcodeVisible" title="按前缀 / 自动生成唯一条码" width="420px" append-to-body>
      <el-form label-width="85px">
        <el-form-item label="条码前缀">
          <el-input v-model.trim="batchBarcodePrefix" placeholder="留空则按全库最大纯数字号段自动顺延（如 100623）" />
        </el-form-item>
        <div style="font-size: 12px; color: #71717a; padding-left: 85px;">
          例如填 <code>NK-</code> 将自动生成全库唯一的 <code>NK-0001</code>、<code>NK-0002</code>…；留空自动顺延永不冲突。
        </div>
      </el-form>
      <template #footer>
        <el-button @click="batchBarcodeVisible = false">取消</el-button>
        <el-button type="primary" :loading="batchBarcodeLoading" @click="confirmBatchBarcode">生成并填充</el-button>
      </template>
    </el-dialog>

    <!-- 快速新增属性弹窗 -->
    <el-dialog v-model="quickAttrVisible" title="快速新增多属性" width="420px" append-to-body>
      <el-form label-width="85px">
        <el-form-item label="属性名称" required>
          <el-input v-model.trim="quickAttrForm.attributeName" placeholder="如：颜色 / 尺寸 / 电压" />
        </el-form-item>
        <el-form-item label="属性值" required>
          <el-input v-model.trim="quickAttrForm.attributeValue" placeholder="多个值用英文竖线 | 分隔，如：红色|黑色|白色" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="quickAttrVisible = false">取消</el-button>
        <el-button type="primary" :loading="quickAttrSaving" @click="submitQuickAttr">保存属性</el-button>
      </template>
    </el-dialog>
  </el-drawer>
</template>

<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, apiHttp, getToken, roundDec } from '@/api/http'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  mode: { type: String, default: 'add' }, // add | edit | copy
  record: { type: Object, default: null }
})
const emit = defineEmits(['update:modelValue', 'saved'])

const DEFAULT_SINGLE_UNITS = ['个', '套', '件', '只', '台', 'PCS', '盒', '箱', '包', '盘', '卷', '米', '千克', '克', '瓶', '支', '块', '张', '根', '条', '对', '组']

const loading = ref(false)
const saving = ref(false)
const activeTab = ref('1')
const unitChecked = ref(false)
const attributeLocked = ref(false)

const categoryTree = ref([])
const supplierList = ref([])
const unitList = ref([])
const materialAttributeList = ref([])
const skuTitles = ref(['属性1', '属性2', '属性3'])
const skuLists = ref([[], [], []])
const quickSkuVal = ref(['', '', ''])

const meRows = ref([])
const meOldRows = ref([])
const meDeleteIdList = ref([])
const allDepotRows = ref([])
const depotRows = ref([])
const imgList = ref([])
const liveStockBreakdown = ref({ total_stock: 0, by_depot: [], by_shelf: [], by_sku: [] })

const batchPriceVisible = ref(false)
const batchPriceField = ref('')
const batchPriceLabel = ref('')
const batchPriceVal = ref(0)

const batchBarcodeVisible = ref(false)
const batchBarcodePrefix = ref('')
const batchBarcodeLoading = ref(false)

const quickAttrVisible = ref(false)
const quickAttrSaving = ref(false)
const quickAttrForm = reactive({ attributeName: '', attributeValue: '' })

const form = reactive({
  id: null,
  name: '',
  standard: '',
  model: '',
  unit: '个',
  unitId: undefined,
  materialType: 'PRODUCT',
  categoryId: undefined,
  brand: '',
  defaultSupplierId: undefined,
  mnemonic: '',
  remark: '',
  manySku: [],
  skuOne: [],
  skuTwo: [],
  skuThree: []
})

const uploadAction = '/dev/jshERP-boot/systemConfig/upload'
const uploadHeaders = computed(() => ({ 'X-Access-Token': getToken() }))

const drawerTitle = computed(() => {
  if (props.mode === 'edit') return `编辑商品 — ${props.record?.name || ''}`
  if (props.mode === 'copy') return `复制新增商品 — ${props.record?.name || ''}`
  return '新增商品'
})

const showSkuCol = computed(() => form.manySku.length > 0 || meRows.value.some((r) => Boolean(r.sku)))

const singleUnitOptions = computed(() => {
  const s = new Set(DEFAULT_SINGLE_UNITS)
  for (const u of unitList.value) {
    if (u?.basicUnit) s.add(String(u.basicUnit).trim())
    if (u?.otherUnit && String(u.otherUnit).trim() !== '1') s.add(String(u.otherUnit).trim())
  }
  if (form.unit) s.add(String(form.unit).trim())
  return Array.from(s).filter(Boolean)
})

const nonZeroDepotStock = computed(() =>
  (liveStockBreakdown.value.by_depot || []).filter((d) => Number(d.current_number || 0) !== 0)
)

function closeDrawer() {
  emit('update:modelValue', false)
}

function getImgUrl(path) {
  if (!path) return ''
  const p = String(path).split(',')[0].trim()
  if (!p) return ''
  if (p.startsWith('http://') || p.startsWith('https://') || p.startsWith('/')) return p
  return `/dev/jshERP-boot/systemConfig/static/${p}`
}

async function fetchUniqueBarCodes(count = 1, prefix = '') {
  try {
    const r = await apiHttp.get('/erp-v2/materials/next-barcodes', { params: { count, prefix } })
    const list = r?.barcodes || []
    if (list.length >= count) return list
  } catch {
    // fallback
  }
  const base = Date.now().toString().slice(-6)
  return Array.from({ length: count }, (_, i) => `MAT${base}${i + 1}`)
}

async function fetchNextBarCode() {
  const used = new Set(meRows.value.map((x) => String(x.barCode || '').trim()).filter(Boolean))
  const list = await fetchUniqueBarCodes(used.size + 1)
  return list.find((bc) => !used.has(bc)) || list[list.length - 1]
}

function openBatchBarcode() {
  batchBarcodePrefix.value = ''
  batchBarcodeVisible.value = true
}

async function confirmBatchBarcode() {
  if (!meRows.value.length) return
  batchBarcodeLoading.value = true
  try {
    const codes = await fetchUniqueBarCodes(meRows.value.length, batchBarcodePrefix.value)
    meRows.value.forEach((r, idx) => {
      if (codes[idx]) r.barCode = codes[idx]
    })
    ElMessage.success(`已为 ${meRows.value.length} 行生成全库唯一条码`)
    batchBarcodeVisible.value = false
  } finally {
    batchBarcodeLoading.value = false
  }
}

async function addMeRow() {
  const bc = await fetchNextBarCode()
  meRows.value.push({
    barCode: bc,
    commodityUnit: unitChecked.value ? '' : (form.unit || '个'),
    sku: '',
    skuImg: '',
    purchaseDecimal: 0,
    wholesaleDecimal: 0,
    commodityDecimal: 0,
    lowDecimal: 0
  })
}

function removeMeRow(row, idx) {
  if (row.id) meDeleteIdList.value.push(row.id)
  meRows.value.splice(idx, 1)
}

function onSingleUnitChange(val) {
  for (const r of meRows.value) {
    r.commodityUnit = val || ''
  }
}

function onUnitModeToggle(checked) {
  if (checked) {
    form.unit = ''
  } else {
    form.unitId = undefined
    if (!form.unit) form.unit = '个'
    onSingleUnitChange(form.unit)
  }
}

function onManyUnitChange(uid) {
  const matched = unitList.value.find((u) => Number(u.id) === Number(uid))
  if (!matched || !meRows.value.length) return
  const { basicUnit, otherUnit, ratio = 1, otherUnitTwo, ratioTwo = 1, otherUnitThree, ratioThree = 1 } = matched
  meRows.value[0].commodityUnit = basicUnit || ''
  if (meRows.value.length < 2 && otherUnit) {
    fetchNextBarCode(meRows.value.length + 1).then((bc) => {
      meRows.value.push({
        barCode: bc,
        commodityUnit: otherUnit,
        sku: '',
        skuImg: '',
        purchaseDecimal: roundDec(Number(meRows.value[0].purchaseDecimal || 0) * Number(ratio || 1), 6),
        wholesaleDecimal: roundDec(Number(meRows.value[0].wholesaleDecimal || 0) * Number(ratio || 1), 6),
        commodityDecimal: roundDec(Number(meRows.value[0].commodityDecimal || 0) * Number(ratio || 1), 6),
        lowDecimal: roundDec(Number(meRows.value[0].lowDecimal || 0) * Number(ratio || 1), 6)
      })
    })
  } else {
    const base = meRows.value[0]
    for (let i = 1; i < meRows.value.length; i++) {
      const curRatio = (otherUnitTwo && i === 2) ? ratioTwo : ((otherUnitThree && i === 3) ? ratioThree : ratio)
      meRows.value[i].commodityUnit = (otherUnitTwo && i === 2) ? otherUnitTwo : ((otherUnitThree && i === 3) ? otherUnitThree : otherUnit)
      for (const f of ['purchaseDecimal', 'wholesaleDecimal', 'commodityDecimal', 'lowDecimal']) {
        if (base[f]) meRows.value[i][f] = roundDec(Number(base[f]) * Number(curRatio || 1), 6)
      }
    }
  }
}

function onBasePriceChange(row) {
  if (!unitChecked.value || !form.unitId || meRows.value.length < 2) return
  const matched = unitList.value.find((u) => Number(u.id) === Number(form.unitId))
  if (!matched || row !== meRows.value[0]) return
  const { ratio = 1, otherUnitTwo, ratioTwo = 1, otherUnitThree, ratioThree = 1 } = matched
  for (let i = 1; i < meRows.value.length; i++) {
    const curRatio = (otherUnitTwo && i === 2) ? ratioTwo : ((otherUnitThree && i === 3) ? ratioThree : ratio)
    for (const f of ['purchaseDecimal', 'wholesaleDecimal', 'commodityDecimal', 'lowDecimal']) {
      if (row[f]) meRows.value[i][f] = roundDec(Number(row[f]) * Number(curRatio || 1), 6)
    }
  }
}

function openBatchPrice(field, label) {
  batchPriceField.value = field
  batchPriceLabel.value = label
  batchPriceVal.value = 0
  batchPriceVisible.value = true
}

function confirmBatchPrice() {
  for (const r of meRows.value) {
    r[batchPriceField.value] = roundDec(Number(batchPriceVal.value || 0), 6)
  }
  batchPriceVisible.value = false
}

async function loadAttributeValues(ids) {
  skuTitles.value = ['属性1', '属性2', '属性3']
  skuLists.value = [[], [], []]
  for (let i = 0; i < Math.min(3, ids.length); i++) {
    const attrId = ids[i]
    const matched = materialAttributeList.value.find((a) => String(a.value) === String(attrId))
    if (matched) skuTitles.value[i] = matched.name
    try {
      const res = await erpHttp.get('/materialAttribute/getValueListById', { params: { id: attrId } })
      skuLists.value[i] = Array.isArray(res) ? res : (res?.data || [])
    } catch {
      skuLists.value[i] = []
    }
  }
}

async function onManySkuChange(vals) {
  form.skuOne = []
  form.skuTwo = []
  form.skuThree = []
  await loadAttributeValues(vals || [])
  if ((vals || []).length > 0) {
    meRows.value = []
  } else if (!meRows.value.length) {
    await addMeRow()
  }
}

async function regenerateSkuRows() {
  const arrs = [form.skuOne, form.skuTwo, form.skuThree].filter((a) => a && a.length > 0)
  if (!arrs.length) {
    meRows.value = []
    return
  }
  let combos = []
  if (arrs.length === 1) {
    combos = arrs[0].map((a) => String(a))
  } else if (arrs.length === 2) {
    for (const a of arrs[0]) for (const b of arrs[1]) combos.push(`${a}/${b}`)
  } else {
    for (const a of arrs[0]) for (const b of arrs[1]) for (const c of arrs[2]) combos.push(`${a}/${b}/${c}`)
  }
  const needNewCount = combos.filter((sku) => !meOldRows.value.some((x) => x.sku === sku)).length
  const newCodes = needNewCount > 0 ? await fetchUniqueBarCodes(needNewCount) : []
  let k = 0
  const unit = form.unit || '个'
  meRows.value = combos.map((sku) => {
    const old = meOldRows.value.find((x) => x.sku === sku)
    if (old) {
      return {
        id: props.mode === 'edit' ? old.id : undefined,
        barCode: old.barCode,
        commodityUnit: unit,
        sku,
        skuImg: old.skuImg || '',
        purchaseDecimal: Number(old.purchaseDecimal || 0),
        wholesaleDecimal: Number(old.wholesaleDecimal || 0),
        commodityDecimal: Number(old.commodityDecimal || 0),
        lowDecimal: Number(old.lowDecimal || 0)
      }
    }
    const assignedCode = newCodes[k++] || `MAT${Date.now().toString().slice(-6)}${k}`
    return {
      barCode: assignedCode,
      commodityUnit: unit,
      sku,
      skuImg: '',
      purchaseDecimal: 0,
      wholesaleDecimal: 0,
      commodityDecimal: 0,
      lowDecimal: 0
    }
  })
}

async function appendSkuValue(idx) {
  const val = (quickSkuVal.value[idx] || '').trim()
  const attrId = form.manySku[idx]
  if (!val || !attrId) return
  try {
    const res = await erpHttp.post('/materialAttribute/appendValue', { id: Number(attrId), value: val })
    const rows = res?.data?.rows || []
    skuLists.value[idx] = rows
    quickSkuVal.value[idx] = ''
    const fieldKeys = ['skuOne', 'skuTwo', 'skuThree']
    const cur = form[fieldKeys[idx]]
    if (!cur.includes(val)) {
      cur.push(val)
      await regenerateSkuRows()
    }
    ElMessage.success(`已补充属性值「${val}」`)
  } catch (e) {
    ElMessage.error(e.message || '补充属性值失败')
  }
}

function openQuickAttrModal() {
  quickAttrForm.attributeName = ''
  quickAttrForm.attributeValue = ''
  quickAttrVisible.value = true
}

async function submitQuickAttr() {
  if (!quickAttrForm.attributeName || !quickAttrForm.attributeValue) {
    return ElMessage.warning('请填写属性名称与属性值')
  }
  quickAttrSaving.value = true
  try {
    await erpHttp.post('/materialAttribute/add', {
      attributeName: quickAttrForm.attributeName,
      attributeValue: quickAttrForm.attributeValue
    })
    ElMessage.success('属性已新增')
    quickAttrVisible.value = false
    const res = await erpHttp.get('/materialAttribute/getNameList').catch(() => [])
    materialAttributeList.value = Array.isArray(res) ? res : (res?.data || [])
  } catch (e) {
    ElMessage.error(e.message || '新增属性失败')
  } finally {
    quickAttrSaving.value = false
  }
}

function onSkuImgUploaded(res, row) {
  if (res?.code === 200 && res?.data) {
    row.skuImg = res.data
    ElMessage.success('SKU 图片上传成功')
  } else {
    ElMessage.warning(res?.data || 'SKU 图片上传失败')
  }
}

function onBatchSkuImgUploaded(res) {
  if (res?.code === 200 && res?.data) {
    const imgPath = res.data
    meRows.value.forEach((r) => { r.skuImg = imgPath })
    ElMessage.success(`已为 ${meRows.value.length} 条 SKU 批量设置图片`)
  } else {
    ElMessage.warning(res?.data || 'SKU 图片批量上传失败')
  }
}

function onMainImgUploaded(res) {
  if (res?.code === 200 && res?.data) {
    imgList.value.push(res.data)
    ElMessage.success('商品图片上传成功')
  } else {
    ElMessage.warning(res?.data || '商品图片上传失败')
  }
}

function applyDepotFilterByMaterialType() {
  const all = allDepotRows.value || []
  if (form.materialType === 'PRODUCT') {
    const finished = all.filter((d) => {
      const dt = String(d.depotType || d.depot_type || '').toUpperCase()
      const nm = String(d.name || '')
      if (dt) return dt === 'FINISHED' || dt === 'PLATFORM'
      return nm.includes('成品') || nm.includes('托管')
    })
    depotRows.value = finished.length > 0 ? finished : all
  } else {
    depotRows.value = all
  }
}

async function initDrawer() {
  loading.value = true
  activeTab.value = '1'
  meDeleteIdList.value = []
  meOldRows.value = []
  liveStockBreakdown.value = { total_stock: 0, by_depot: [], by_shelf: [], by_sku: [] }

  try {
    const [catRes, supRes, unitRes, attrRes] = await Promise.allSettled([
      erpHttp.get('/materialCategory/getMaterialCategoryTree', { params: { id: '' } }),
      erpHttp.post('/supplier/findBySelect_sup', { limit: 500 }),
      erpHttp.get('/unit/getAllList', { params: { currentPage: 1, pageSize: 100 } }),
      erpHttp.get('/materialAttribute/getNameList')
    ])
    categoryTree.value = catRes.status === 'fulfilled' ? (Array.isArray(catRes.value) ? catRes.value : (catRes.value?.data || [])) : []
    supplierList.value = supRes.status === 'fulfilled' ? (Array.isArray(supRes.value) ? supRes.value : (supRes.value?.data || [])) : []
    unitList.value = unitRes.status === 'fulfilled' ? (unitRes.value?.data || []) : []
    materialAttributeList.value = attrRes.status === 'fulfilled' ? (Array.isArray(attrRes.value) ? attrRes.value : (attrRes.value?.data || [])) : []

    const rec = props.record || null
    const isEdit = props.mode === 'edit' && Boolean(rec?.id)
    const isCopy = props.mode === 'copy' && Boolean(rec?.id)

    Object.assign(form, {
      id: isEdit ? rec.id : null,
      name: rec?.name || '',
      standard: rec?.standard || '',
      model: rec?.model || '',
      unit: rec?.unit || (rec?.unitId ? '' : '个'),
      unitId: rec?.unitId || undefined,
      materialType: rec?.materialType || 'PRODUCT',
      categoryId: rec?.categoryId || undefined,
      brand: rec?.brand || '',
      defaultSupplierId: rec?.defaultSupplierId || undefined,
      mnemonic: rec?.mnemonic || '',
      remark: rec?.remark || '',
      manySku: [],
      skuOne: [],
      skuTwo: [],
      skuThree: []
    })
    unitChecked.value = Boolean(!form.unit && form.unitId)
    imgList.value = isEdit && rec?.imgName ? String(rec.imgName).split(',').map((s) => s.trim()).filter(Boolean) : []

    if (rec?.attribute) {
      try {
        const attrObj = JSON.parse(rec.attribute)
        form.manySku = Array.isArray(attrObj.manySku) ? attrObj.manySku : []
        form.skuOne = Array.isArray(attrObj.skuOne) ? attrObj.skuOne : []
        form.skuTwo = Array.isArray(attrObj.skuTwo) ? attrObj.skuTwo : []
        form.skuThree = Array.isArray(attrObj.skuThree) ? attrObj.skuThree : []
        if (form.manySku.length) {
          attributeLocked.value = isEdit
          await loadAttributeValues(form.manySku)
        }
      } catch {
        attributeLocked.value = false
      }
    } else {
      attributeLocked.value = false
    }

    const mId = (isEdit || isCopy) ? rec.id : 0
    const depotRes = await erpHttp.get('/depot/getAllListWithStock', { params: { mId: isEdit ? mId : 0 } }).catch(() => null)
    allDepotRows.value = (depotRes?.data || []).map((d) => ({
      ...d,
      initStock: d.initStock ?? undefined,
      lowSafeStock: d.lowSafeStock ?? undefined,
      highSafeStock: d.highSafeStock ?? undefined
    }))
    applyDepotFilterByMaterialType()

    if (isEdit || isCopy) {
      const meRes = await erpHttp.get('/materialsExtend/getDetailList', { params: { materialId: rec.id } }).catch(() => null)
      const list = meRes?.data?.rows || []
      meOldRows.value = list
      if (isCopy) {
        const codes = await fetchUniqueBarCodes(list.length || 1)
        meRows.value = list.map((r, i) => ({
          barCode: codes[i] || `MAT${Date.now().toString().slice(-6)}${i + 1}`,
          commodityUnit: r.commodityUnit || form.unit || '个',
          sku: r.sku || '',
          skuImg: r.skuImg || '',
          purchaseDecimal: Number(r.purchaseDecimal || 0),
          wholesaleDecimal: Number(r.wholesaleDecimal || 0),
          commodityDecimal: Number(r.commodityDecimal || 0),
          lowDecimal: Number(r.lowDecimal || 0)
        }))
      } else {
        meRows.value = list.map((r) => ({
          id: r.id,
          barCode: r.barCode || '',
          commodityUnit: r.commodityUnit || form.unit || '个',
          sku: r.sku || '',
          skuImg: r.skuImg || '',
          purchaseDecimal: Number(r.purchaseDecimal || 0),
          wholesaleDecimal: Number(r.wholesaleDecimal || 0),
          commodityDecimal: Number(r.commodityDecimal || 0),
          lowDecimal: Number(r.lowDecimal || 0)
        }))
      }
      if (isEdit) {
        apiHttp.get(`/erp-v2/materials/${rec.id}/stock-breakdown`).then((br) => {
          liveStockBreakdown.value = br || { total_stock: 0, by_depot: [], by_shelf: [], by_sku: [] }
        }).catch(() => {})
      }
    } else {
      meRows.value = []
      await addMeRow()
    }
  } finally {
    loading.value = false
  }
}

async function submitForm() {
  if (!form.name.trim()) return ElMessage.warning('请输入商品名称')
  if (!unitChecked.value && !form.unit) return ElMessage.warning('请选择商品单位')
  if (unitChecked.value && !form.unitId) return ElMessage.warning('请选择多单位')
  if (!meRows.value.length) return ElMessage.warning('请至少维护 1 条条码明细')
  if (form.manySku.length > 0 && unitChecked.value) {
    return ElMessage.warning('多属性商品不能勾选多单位，请切换为单个单位')
  }
  const seenBarCodes = new Set()
  for (let i = 0; i < meRows.value.length; i++) {
    const r = meRows.value[i]
    const rowNo = i + 1
    const bc = String(r.barCode || '').trim()
    if (!bc) return ElMessage.warning(`第 ${rowNo} 行条码不能为空`)
    if (seenBarCodes.has(bc)) return ElMessage.warning(`明细中存在重复条码「${bc}」，请点击「按前缀/自动重编条码」一键修复`)
    seenBarCodes.add(bc)
    if (!String(r.commodityUnit || '').trim()) return ElMessage.warning(`第 ${rowNo} 行单位不能为空`)
    const pBuy = Number(r.purchaseDecimal || 0)
    const pSale = Number(r.wholesaleDecimal || 0)
    const pRet = Number(r.commodityDecimal || 0)
    const pLow = Number(r.lowDecimal || 0)
    if (!Number.isFinite(pBuy) || pBuy <= 0) {
      return ElMessage.warning(`第 ${rowNo} 行成本价必须大于 0`)
    }
    if (form.materialType === 'PRODUCT') {
      if (!Number.isFinite(pSale) || pSale <= 0 || !Number.isFinite(pRet) || pRet <= 0 || !Number.isFinite(pLow) || pLow <= 0) {
        return ElMessage.warning(`第 ${rowNo} 行成品的成本价、销售价、零售价、最低售价均必须大于 0`)
      }
    }
  }
  const hasSku = meRows.value.some((r) => Boolean(r.sku))
  for (const d of depotRows.value) {
    if (hasSku && Number(d.initStock || 0) > 0) {
      return ElMessage.warning('多属性商品不能录入期初库存，建议通过入库单据录入')
    }
    if (d.lowSafeStock && d.highSafeStock && Number(d.lowSafeStock) > Number(d.highSafeStock)) {
      return ElMessage.warning(`仓库「${d.name}」的最低安全库存大于最高安全库存`)
    }
  }

  saving.value = true
  try {
    const payload = {
      id: form.id || undefined,
      name: form.name.trim(),
      standard: form.standard || '',
      model: form.model || '',
      unit: unitChecked.value ? '' : (form.unit || ''),
      unitId: unitChecked.value ? form.unitId : '',
      materialType: form.materialType || 'PRODUCT',
      categoryId: form.categoryId || '',
      brand: form.brand || '',
      defaultSupplierId: form.defaultSupplierId || null,
      mnemonic: form.mnemonic || '',
      remark: form.remark || '',
      imgName: imgList.value.join(','),
      manySku: form.manySku,
      skuOne: form.skuOne,
      skuTwo: form.skuTwo,
      skuThree: form.skuThree,
      meDeleteIdList: meDeleteIdList.value,
      sortList: [],
      meList: meRows.value.map((r) => ({
        id: r.id || undefined,
        barCode: String(r.barCode || '').trim(),
        commodityUnit: String(r.commodityUnit || '').trim(),
        sku: r.sku || '',
        skuImg: r.skuImg || '',
        purchaseDecimal: roundDec(Number(r.purchaseDecimal || 0), 6),
        wholesaleDecimal: roundDec(Number(r.wholesaleDecimal || 0), 6),
        commodityDecimal: roundDec(Number(r.commodityDecimal || 0), 6),
        lowDecimal: roundDec(Number(r.lowDecimal || 0), 6)
      })),
      stock: depotRows.value.map((d) => ({
        id: d.id,
        name: d.name,
        initStock: hasSku ? '' : (d.initStock ?? ''),
        lowSafeStock: d.lowSafeStock ?? '',
        highSafeStock: d.highSafeStock ?? ''
      }))
    }
    const res = form.id
      ? await erpHttp.put('/material/update', payload)
      : await erpHttp.post('/material/add', payload)
    if (res?.code === 200) {
      ElMessage.success(form.id ? '商品已更新' : '商品已新增')
      closeDrawer()
      emit('saved')
    } else {
      ElMessage.warning(res?.data?.message || res?.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存商品失败')
  } finally {
    saving.value = false
  }
}

watch(() => props.modelValue, (v) => {
  if (v) initDrawer()
})
</script>

<style scoped>
.mat-editor-wrap {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.mat-grid-4 {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.mat-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.mat-field label {
  font-size: 12px;
  color: #52525b;
  font-weight: 500;
}

.req {
  color: #be123c;
}

.mat-sku-box {
  margin-top: 12px;
  padding: 12px;
  background: #fafafa;
  border: 1px solid #ececee;
  border-radius: 8px;
}

.stock-summary-box {
  margin-bottom: 14px;
  padding: 12px 14px;
  background: #fafafa;
  border: 1px solid #e4e4e7;
  border-radius: 8px;
}

.mini-head {
  font-size: 12px;
  color: #71717a;
  margin-bottom: 6px;
}

.mini-row {
  display: flex;
  justify-content: space-between;
  padding: 4px 0;
  border-bottom: 1px dashed #e4e4e7;
  font-size: 12px;
  color: #27272a;
}

.mini-empty {
  font-size: 12px;
  color: #a1a1aa;
}

.img-card {
  position: relative;
  width: 96px;
  height: 96px;
  border: 1px solid #e4e4e7;
  border-radius: 8px;
  overflow: hidden;
}

.img-thumb {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.img-del {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 20px;
  height: 20px;
  border: none;
  border-radius: 50%;
  background: rgba(24, 24, 27, 0.72);
  color: #fff;
  cursor: pointer;
  line-height: 20px;
  font-size: 12px;
}

.img-upload-btn {
  width: 96px;
  height: 96px;
  border: 1px dashed #d4d4d8;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #52525b;
  font-size: 12px;
  cursor: pointer;
  background: #fafafa;
}

.img-upload-btn:hover {
  border-color: #18181b;
  color: #18181b;
}

.mat-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid #ececee;
}
</style>
