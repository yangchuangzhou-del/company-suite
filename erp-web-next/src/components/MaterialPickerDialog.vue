<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="940px"
    append-to-body
    destroy-on-close
    @close="closeDialog"
  >
    <div class="mp-filter-bar">
      <el-input
        ref="searchInputRef"
        v-model="keyword"
        placeholder="搜索条码 / 名称 / 规格 / SKU 属性 / 货架位..."
        clearable
        style="flex: 1; min-width: 220px;"
        @input="onKeywordInput"
        @keyup.enter="onSearch"
        @clear="onSearch"
      />
      <el-select
        v-model="matType"
        style="width: 118px;"
        @change="onSearch"
      >
        <el-option label="全部类型" value="ALL" />
        <el-option label="成品" value="PRODUCT" />
        <el-option label="原材料" value="RAW" />
        <el-option label="半成品" value="SEMI" />
      </el-select>
      <el-checkbox v-model="onlyInStock" @change="onSearch">仅看有库存</el-checkbox>
      <el-checkbox v-if="supplierId && supplierOnly" v-model="showAllSupplier" @change="onSearch">
        显示全部物料
      </el-checkbox>
      <el-button @click="onSearch">查询</el-button>
      <el-button v-if="allowCreate" type="primary" plain @click="openQuickCreate">+ 新建半成品 / 成品</el-button>
    </div>

    <div v-if="supplierId && supplierOnly && !showAllSupplier && supplierName" class="mp-hint">
      当前已按供应商「{{ supplierName }}」过滤关联报价物料（勾选「显示全部物料」可跨供应商选择）
    </div>

    <el-table
      ref="tableRef"
      :data="rawRows"
      :row-key="rowKey"
      v-loading="loading"
      size="small"
      border
      max-height="390"
      empty-text="未找到匹配的商品或物料，请更换关键词或切换类型"
      @selection-change="onSelectionChange"
      @row-dblclick="onRowDblClick"
    >
      <el-table-column v-if="!singleSelect" type="selection" width="42" align="center" :reserve-selection="true" />
      <el-table-column label="条码" width="128">
        <template #default="{ row }">
          <span class="mono-code">{{ row.bar_code || '-' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="商品 / 物料名称" min-width="200">
        <template #default="{ row }">
          <div style="display: flex; align-items: center; gap: 8px;">
            <img
              v-if="row.sku_img"
              :src="getThumbUrl(row.sku_img)"
              style="width: 28px; height: 28px; object-fit: cover; border-radius: 4px; border: 1px solid #e4e4e7; flex-shrink: 0;"
            />
            <div style="min-width: 0;">
              <div style="display: flex; align-items: center; gap: 5px; flex-wrap: wrap;">
                <span class="mono-tag">{{ matTypeLabel(row.material_type) }}</span>
                <span style="font-weight: 500; color: #18181b;">{{ row.name }}</span>
                <span v-if="isExisting(row)" class="mp-added-tag">已添加</span>
              </div>
              <div v-if="row.position" style="font-size: 11px; color: #71717a; margin-top: 1px;">
                货架: <span class="mono-code">{{ row.position }}</span>
              </div>
            </div>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="SKU 属性 / 规格" min-width="155" show-overflow-tooltip>
        <template #default="{ row }">
          <span v-if="row.sku" class="mono-tag" style="margin-right: 4px;">{{ row.sku }}</span>
          <span style="color: #52525b;">{{ row.standard || (row.sku ? '' : '-') }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="unit" label="单位" width="58" align="center" />

      <template v-if="!hidePrice && priceMode === 'sale'">
        <el-table-column label="销售价 (¥)" width="114" align="right">
          <template #default="{ row }">
            <span class="mono-code" style="font-weight: 600;">¥{{ fmtMoney(row.wholesale_price || row.sale_price || 0, 6) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="零售价 (¥)" width="114" align="right">
          <template #default="{ row }">
            <span class="mono-code" style="color: #71717a;">¥{{ fmtMoney(row.retail_price || 0, 6) }}</span>
          </template>
        </el-table-column>
      </template>
      <template v-else-if="!hidePrice">
        <el-table-column label="成本价 (¥)" width="114" align="right">
          <template #default="{ row }">
            <span class="mono-code" style="font-weight: 600;">
              ¥{{ fmtMoney(row.supplier_quoted ? row.supplier_unit_price : (row.purchase_price || 0), 6) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="销售价 (¥)" width="114" align="right">
          <template #default="{ row }">
            <span class="mono-code" style="color: #71717a;">¥{{ fmtMoney(row.wholesale_price || 0, 6) }}</span>
          </template>
        </el-table-column>
      </template>

      <el-table-column :label="depotId ? '本仓库存' : '实时库存'" width="86" align="right">
        <template #default="{ row }">
          <span class="mono-code" style="font-weight: 600;">
            {{ Math.round(Number(depotId ? row.depot_stock : row.total_stock) || 0) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column v-if="singleSelect" label="操作" width="76" align="center" fixed="right">
        <template #default="{ row }">
          <el-button link size="small" @click="onRowDblClick(row)">选择</el-button>
        </template>
      </el-table-column>
      <template v-if="allowCreate" #empty>
        <div style="padding: 18px 0; color: #71717a;">
          <div style="margin-bottom: 10px;">未找到匹配的商品 / 半成品</div>
          <el-button size="small" type="primary" @click="openQuickCreate">+ 立即新建「{{ keyword.trim() || '半成品 / 成品' }}」</el-button>
        </div>
      </template>
    </el-table>

    <div style="display: flex; justify-content: flex-end; margin-top: 12px;">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :page-sizes="[10, 20, 50, 100]"
        :total="total"
        layout="total, sizes, prev, pager, next"
        size="small"
        @current-change="loadData"
        @size-change="onSearch"
      />
    </div>

    <template #footer>
      <div style="display: flex; align-items: center; justify-content: space-between; width: 100%;">
        <span style="font-size: 12px; color: #71717a;">
          <template v-if="singleSelect">点击右侧「选择」或<b>双击行</b>选定目标产品 · 共 {{ total }} 条</template>
          <template v-else>支持跨页勾选多项批量添加，或<b>双击单行</b>快速添加 · 共 {{ total }} 条</template>
        </span>
        <div style="display: flex; gap: 8px;">
          <el-button @click="closeDialog">取消</el-button>
          <el-button v-if="!singleSelect" type="primary" :disabled="!selectedRows.length" @click="confirmSelected">
            确认添加 ({{ selectedRows.length }})
          </el-button>
        </div>
      </div>
    </template>

    <!-- 搜索不到时快速新建半成品 / 成品弹窗 -->
    <el-dialog v-model="quickVisible" title="快速新建半成品 / 成品" width="440px" append-to-body :z-index="3200">
      <el-form label-width="88px">
        <el-form-item label="产品类型" required>
          <el-radio-group v-model="quickForm.material_type">
            <el-radio-button value="SEMI">半成品</el-radio-button>
            <el-radio-button value="PRODUCT">成品</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="产品名称" required>
          <el-input v-model="quickForm.name" placeholder="如：24G雷达PCBA半成品" />
        </el-form-item>
        <el-form-item label="规格型号">
          <el-input v-model="quickForm.standard" placeholder="选填，如：V2.0 贴片板" />
        </el-form-item>
        <el-form-item label="基本单位">
          <el-input v-model="quickForm.unit" placeholder="默认 PCS" />
        </el-form-item>
        <el-form-item label="产品条码">
          <el-input v-model="quickForm.bar_code" placeholder="留空自动生成（SEMI-xxxx / FG-xxxx）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="quickVisible = false">取消</el-button>
        <el-button type="primary" :loading="quickSaving" @click="submitQuickCreate">创建并选中</el-button>
      </template>
    </el-dialog>
  </el-dialog>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney } from '@/api/http'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: '选择商品 / SKU' },
  initialKeyword: { type: String, default: '' },
  defaultMaterialType: { type: String, default: 'ALL' },
  depotId: { type: [Number, String], default: undefined },
  supplierId: { type: [Number, String], default: undefined },
  supplierOnly: { type: Boolean, default: false },
  supplierName: { type: String, default: '' },
  expandSku: { type: Boolean, default: true },
  priceMode: { type: String, default: 'cost' }, // sale | purchase | cost
  hidePrice: { type: Boolean, default: false },
  singleSelect: { type: Boolean, default: false },
  allowCreate: { type: Boolean, default: false },
  existingBarCodes: { type: Array, default: () => [] }
})

const emit = defineEmits(['update:modelValue', 'confirm'])

const searchInputRef = ref(null)
const tableRef = ref(null)
const loading = ref(false)
const keyword = ref('')
const matType = ref('ALL')
const onlyInStock = ref(false)
const showAllSupplier = ref(false)
const rawRows = ref([])
const selectedRows = ref([])
const page = ref(1)
const pageSize = ref(10)
const total = ref(0)
let searchTimer = null

const existingSet = computed(() => new Set((props.existingBarCodes || []).map((x) => String(x || '').trim()).filter(Boolean)))

function rowKey(row) {
  return `${row.id}_${row.me_id || row.bar_code || ''}`
}

function matTypeLabel(t) {
  const u = String(t || 'PRODUCT').toUpperCase()
  if (u === 'SEMI') return '半成品'
  if (u === 'RAW' || u === 'MATERIAL') return '原材料'
  return '成品'
}

const quickVisible = ref(false)
const quickSaving = ref(false)
const quickForm = reactive({
  material_type: 'SEMI',
  name: '',
  standard: '',
  unit: 'PCS',
  bar_code: ''
})

function openQuickCreate() {
  quickForm.material_type = matType.value === 'PRODUCT' ? 'SEMI' : (matType.value === 'SEMI' ? 'SEMI' : 'SEMI')
  quickForm.name = keyword.value.trim()
  quickForm.standard = ''
  quickForm.unit = 'PCS'
  quickForm.bar_code = ''
  quickVisible.value = true
}

async function submitQuickCreate() {
  if (!quickForm.name.trim()) return ElMessage.warning('请输入产品名称')
  quickSaving.value = true
  try {
    const created = await apiHttp.post('/erp-v2/materials/quick-create', { ...quickForm })
    ElMessage.success(created.existed ? `已匹配现有产品「${created.name}」` : `已新建「${created.name}」并自动选中`)
    quickVisible.value = false
    emit('confirm', [created])
    closeDialog()
  } catch (e) {
    ElMessage.error(e.message || '快速新建失败')
  } finally {
    quickSaving.value = false
  }
}

function isExisting(row) {
  return existingSet.value.has(String(row.bar_code || '').trim())
}

function getThumbUrl(path) {
  if (!path) return ''
  const first = String(path).split(',')[0].trim()
  if (!first) return ''
  if (first.startsWith('http') || first.startsWith('/')) return first
  return `/jshERP-boot/systemConfig/static/${first}`
}

function closeDialog() {
  emit('update:modelValue', false)
}

function onSelectionChange(list) {
  selectedRows.value = list || []
}

function onRowDblClick(row) {
  emit('confirm', [row])
  closeDialog()
}

function confirmSelected() {
  if (!selectedRows.value.length) return
  emit('confirm', [...selectedRows.value])
  closeDialog()
}

function onSearch() {
  page.value = 1
  loadData()
}

function onKeywordInput() {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    onSearch()
  }, 260)
}

async function loadData() {
  loading.value = true
  try {
    const params = {
      q: keyword.value.trim(),
      material_type: matType.value || 'ALL',
      page: page.value,
      page_size: pageSize.value,
      only_in_stock: onlyInStock.value,
      expand_sku: props.expandSku,
      hide_price: props.hidePrice
    }
    if (props.depotId) params.depot_id = props.depotId
    if (props.supplierId) {
      params.supplier_id = props.supplierId
      params.supplier_only = Boolean(props.supplierOnly && !showAllSupplier.value)
    }
    const res = await apiHttp.get('/erp-v2/warehouse/materials', { params })
    rawRows.value = res?.items || []
    total.value = Number(res?.total ?? rawRows.value.length)
  } catch {
    rawRows.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

watch(
  () => props.modelValue,
  async (val) => {
    if (val) {
      keyword.value = props.initialKeyword || ''
      matType.value = props.defaultMaterialType || 'ALL'
      onlyInStock.value = false
      showAllSupplier.value = false
      page.value = 1
      selectedRows.value = []
      await loadData()
      await nextTick()
      searchInputRef.value?.focus?.()
    }
  }
)
</script>

<style scoped>
.mp-filter-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.mp-hint {
  font-size: 12px;
  color: #52525b;
  background: #fafafa;
  border: 1px solid #e4e4e7;
  border-radius: 6px;
  padding: 6px 10px;
  margin-bottom: 10px;
}
.mp-added-tag {
  font-size: 11px;
  color: #52525b;
  background: #f4f4f5;
  border: 1px solid #d4d4d8;
  border-radius: 4px;
  padding: 0 5px;
  line-height: 16px;
}
</style>
