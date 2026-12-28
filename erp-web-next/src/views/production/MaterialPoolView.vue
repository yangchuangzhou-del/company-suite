<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">物料中心</h2>
        <p class="page-subtitle">维护物料核定单价、供应商报价与独立最小采购包装（MPQ）；仓库与货架由「仓库管理」统一维护</p>
      </div>
      <el-button @click="loadMaterials">刷新列表</el-button>
    </div>

    <div class="split-grid">
      <!-- Left: Material Master List -->
      <div class="surface-card">
        <div class="filter-bar" style="margin-bottom: 12px;">
          <el-input
            v-model="query"
            placeholder="搜名称 / 规格 / 供应商 / 货架位"
            clearable
            style="width: 100%;"
            @keyup.enter="loadMaterials"
            @clear="loadMaterials"
          />
        </div>

        <el-table
          :data="materials"
          v-loading="listLoading"
          size="small"
          height="580"
          highlight-current-row
          @row-click="(r) => loadDetail(r.id)"
        >
          <el-table-column type="index" label="#" width="44" align="center" />
          <el-table-column label="规格 / 名称" min-width="170">
            <template #default="{ row }">
              <div style="font-weight: 500; color: #18181b;">{{ row.spec || row.part_name || '-' }}</div>
              <div style="display: flex; align-items: center; gap: 6px; margin-top: 2px;">
                <span v-if="row.part_name && row.spec && row.part_name !== row.spec" style="font-size: 11px; color: #71717a;">{{ row.part_name }}</span>
                <span v-if="Number(row.pack_qty || 1) > 1" class="mono-tag">
                  {{ Number(row.pack_qty) }}{{ row.unit || 'PCS' }}/{{ row.pack_unit || '盘' }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="shelf_position" label="货架(只读)" width="96" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.shelf_position" class="mono-tag">{{ row.shelf_position }}</span>
              <span v-else style="color: #d4d4d8;">-</span>
            </template>
          </el-table-column>
          <el-table-column label="库存" width="76" align="right">
            <template #default="{ row }">
              <span style="font-weight: 600;">{{ fmtNum(row.factory_stock) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="单价" width="96" align="right">
            <template #default="{ row }">¥{{ fmtMoney(row.std_price, 6) }}</template>
          </el-table-column>
        </el-table>
      </div>

      <!-- Right: Material Detail & Per-Supplier MPQ Quotes -->
      <div class="surface-card" v-loading="detailLoading">
        <template v-if="activeDetail">
          <div class="section-head" style="margin-bottom: 14px;">
            <div>
              <div style="font-size: 15px; font-weight: 600; color: #18181b;">
                {{ activeDetail.material.spec || activeDetail.material.part_name }}
              </div>
              <div style="font-size: 12px; color: #71717a; margin-top: 2px;">
                全厂库存 <b style="color: #18181b;">{{ fmtNum(activeDetail.material.factory_stock) }}</b> {{ activeDetail.material.unit || 'PCS' }}
                · 当前货架(只读)：{{ activeDetail.material.shelf_position || '未上架（由仓管维护）' }}
              </div>
            </div>
            <el-button type="primary" size="small" :loading="savingMeta" @click="saveMeta">
              保存{{ (activeDetail.used_in_boms || []).length ? `并同步 BOM (${activeDetail.used_in_boms.length})` : '' }}
            </el-button>
          </div>

          <div class="meta-grid">
            <div class="meta-field">
              <label>核定单价 (¥)</label>
              <el-input-number v-model="metaForm.std_price" :min="0" :step="0.01" :precision="6" :controls="false" style="width: 100%;" />
            </div>
            <div class="meta-field">
              <label>默认供应商</label>
              <el-input v-model="metaForm.default_supplier" placeholder="供应商名称" />
            </div>
            <div class="meta-field">
              <label>基本单位</label>
              <el-input v-model="metaForm.unit" placeholder="PCS" />
            </div>
            <div class="meta-field">
              <label>最小包装 (MPQ)</label>
              <el-input-number v-model="metaForm.pack_qty" :min="1" :precision="0" :controls="false" style="width: 100%;" />
            </div>
            <div class="meta-field">
              <label>包装单位</label>
              <el-select v-model="metaForm.pack_unit" style="width: 100%;">
                <el-option v-for="u in packUnits" :key="u" :label="u" :value="u" />
              </el-select>
            </div>
          </div>

          <el-tabs v-model="activeTab" style="margin-top: 16px;">
            <el-tab-pane :label="`供应商报价 (${(activeDetail.quotes || []).length})`" name="quotes">
              <div style="display: flex; justify-content: flex-end; margin-bottom: 10px;">
                <el-button size="small" @click="toggleQuoteForm">
                  {{ showQuoteForm ? '收起表单' : '新增供应商报价' }}
                </el-button>
              </div>

              <div v-if="showQuoteForm" class="quote-editor">
                <div class="quote-grid">
                  <div class="meta-field">
                    <label>供应商 *</label>
                    <el-input v-model="quoteForm.supplier_name" placeholder="供应商名称" size="small" />
                  </div>
                  <div class="meta-field">
                    <label>品牌</label>
                    <el-input v-model="quoteForm.brand" placeholder="选填" size="small" />
                  </div>
                  <div class="meta-field">
                    <label>含税单价 (¥) *</label>
                    <el-input-number v-model="quoteForm.raw_price" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" />
                  </div>
                  <div class="meta-field">
                    <label>最小包装 (MPQ)</label>
                    <el-input-number v-model="quoteForm.pack_qty" :min="1" :precision="0" :controls="false" size="small" style="width: 100%;" />
                  </div>
                  <div class="meta-field">
                    <label>包装单位</label>
                    <el-select v-model="quoteForm.pack_unit" size="small" style="width: 100%;">
                      <el-option v-for="u in packUnits" :key="u" :label="u" :value="u" />
                    </el-select>
                  </div>
                  <div class="meta-field">
                    <label>起订量 (MOQ)</label>
                    <el-input-number v-model="quoteForm.moq" :min="1" :precision="0" :controls="false" size="small" style="width: 100%;" />
                  </div>
                </div>
                <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 10px;">
                  <el-checkbox v-model="quoteForm.is_preferred">设为首选供应商并同步核定单价与 MPQ</el-checkbox>
                  <div style="display: flex; gap: 8px;">
                    <el-button size="small" @click="resetQuoteForm">取消</el-button>
                    <el-button type="primary" size="small" :loading="savingQuote" @click="saveQuote">保存报价</el-button>
                  </div>
                </div>
              </div>

              <el-table :data="activeDetail.quotes || []" size="small">
                <el-table-column label="供应商 / 品牌" min-width="140">
                  <template #default="{ row }">
                    <div style="font-weight: 500;">
                      {{ row.supplier_name || '-' }}
                      <span v-if="row.is_preferred" class="mono-tag" style="margin-left: 6px; background: #18181b; color: #fff; border-color: #18181b;">首选</span>
                    </div>
                    <div v-if="row.brand" style="font-size: 11px; color: #71717a;">{{ row.brand }}</div>
                  </template>
                </el-table-column>
                <el-table-column label="含税单价" width="110" align="right">
                  <template #default="{ row }"><b>¥{{ fmtMoney(row.effective_unit_price, 6) }}</b></template>
                </el-table-column>
                <el-table-column label="最小包装(MPQ)" width="115" align="center">
                  <template #default="{ row }">
                    <span v-if="Number(row.pack_qty || 1) > 1" class="mono-tag">
                      {{ Number(row.pack_qty) }}/{{ row.pack_unit || '盘' }}
                    </span>
                    <span v-else style="color: #a1a1aa;">1/{{ activeDetail.material.unit || 'PCS' }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="130" align="center">
                  <template #default="{ row }">
                    <el-button v-if="!row.is_preferred" link size="small" @click="setPreferred(row)">设为首选</el-button>
                    <el-button link size="small" @click="editQuote(row)">改</el-button>
                    <el-popconfirm title="确认删除此条报价？" @confirm="deleteQuote(row.id)">
                      <template #reference>
                        <el-button link type="danger" size="small">删</el-button>
                      </template>
                    </el-popconfirm>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>

            <el-tab-pane :label="`关联 BOM (${(activeDetail.used_in_boms || []).length})`" name="boms">
              <el-table :data="activeDetail.used_in_boms || []" size="small" empty-text="暂未关联 BOM">
                <el-table-column prop="bom_name" label="BOM 名称" />
                <el-table-column prop="unit_qty" label="单套用量" width="90" align="right" />
                <el-table-column label="BOM 内单价" width="110" align="right">
                  <template #default="{ row }">¥{{ fmtMoney(row.unit_price, 6) }}</template>
                </el-table-column>
              </el-table>
            </el-tab-pane>

            <el-tab-pane :label="`价格走势 (${(activeDetail.price_history || []).length})`" name="history">
              <el-table :data="activeDetail.price_history || []" size="small" empty-text="暂无价格变动记录">
                <el-table-column prop="supplier_name" label="供应商" />
                <el-table-column label="旧价 → 新价" width="170" align="right">
                  <template #default="{ row }">
                    ¥{{ fmtMoney(row.old_price, 4) }} → ¥{{ fmtMoney(row.new_price, 4) }}
                  </template>
                </el-table-column>
                <el-table-column prop="create_time" label="时间" width="155" />
              </el-table>
            </el-tab-pane>
          </el-tabs>
        </template>
        <el-empty v-else description="请从左侧选择一条物料查看详情与供应商 MPQ 报价" />
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney, fmtNum } from '@/api/http'

const packUnits = ['盘', '盒', '卷', '袋', '箱', '个']
const listLoading = ref(false)
const detailLoading = ref(false)
const savingMeta = ref(false)
const savingQuote = ref(false)

const query = ref('')
const materials = ref([])
const activeDetail = ref(null)
const activeTab = ref('quotes')
const showQuoteForm = ref(false)
let origPrice = 0

const metaForm = reactive({
  std_price: 0,
  default_supplier: '',
  unit: 'PCS',
  pack_qty: 1,
  pack_unit: '盘'
})

const quoteForm = reactive({
  id: null,
  supplier_name: '',
  brand: '',
  raw_price: 0,
  pack_qty: 1,
  pack_unit: '盘',
  moq: 1,
  tax_included: true,
  is_preferred: false
})

async function loadMaterials() {
  listLoading.value = true
  try {
    const res = await apiHttp.get('/erp-bom/master-materials', { params: { q: query.value || '' } })
    materials.value = res?.items || []
    if (!activeDetail.value && materials.value.length > 0) {
      loadDetail(materials.value[0].id)
    }
  } catch (e) {
    ElMessage.error(e.message || '加载物料失败')
  } finally {
    listLoading.value = false
  }
}

async function loadDetail(id) {
  detailLoading.value = true
  showQuoteForm.value = false
  try {
    const res = await apiHttp.get(`/erp-bom/master-materials/${id}`)
    activeDetail.value = res
    const mat = res?.material || {}
    metaForm.std_price = Number(mat.std_price || 0)
    origPrice = metaForm.std_price
    metaForm.default_supplier = mat.default_supplier || ''
    metaForm.unit = mat.unit || 'PCS'
    metaForm.pack_qty = Math.max(1, Math.round(Number(mat.pack_qty || 1)))
    metaForm.pack_unit = mat.pack_unit || '盘'
  } catch (e) {
    ElMessage.error(e.message || '加载详情失败')
  } finally {
    detailLoading.value = false
  }
}

async function saveMeta() {
  if (!activeDetail.value) return
  const mid = activeDetail.value.material.id
  savingMeta.value = true
  try {
    await apiHttp.put(`/erp-bom/master-materials/${mid}`, {
      unit: metaForm.unit || 'PCS',
      pack_qty: Math.max(1, Number(metaForm.pack_qty || 1)),
      pack_unit: metaForm.pack_unit || '盘',
      default_supplier: metaForm.default_supplier || ''
    })
    if (Math.abs(Number(metaForm.std_price || 0) - origPrice) > 1e-7) {
      const r = await apiHttp.post(`/erp-bom/master-materials/${mid}/recalc-boms`, {
        new_price: Number(metaForm.std_price || 0)
      })
      ElMessage.success(`已保存并联动重算 ${r?.affected_count || 0} 个关联 BOM`)
    } else {
      ElMessage.success('已保存物料信息')
    }
    await loadDetail(mid)
    await loadMaterials()
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    savingMeta.value = false
  }
}

function toggleQuoteForm() {
  if (showQuoteForm.value) {
    resetQuoteForm()
  } else {
    showQuoteForm.value = true
  }
}

function resetQuoteForm() {
  quoteForm.id = null
  quoteForm.supplier_name = ''
  quoteForm.brand = ''
  quoteForm.raw_price = 0
  quoteForm.pack_qty = 1
  quoteForm.pack_unit = '盘'
  quoteForm.moq = 1
  quoteForm.tax_included = true
  quoteForm.is_preferred = false
  showQuoteForm.value = false
}

function editQuote(q) {
  quoteForm.id = q.id
  quoteForm.supplier_name = q.supplier_name || ''
  quoteForm.brand = q.brand || ''
  quoteForm.raw_price = Number(q.raw_price || 0)
  quoteForm.pack_qty = Math.max(1, Math.round(Number(q.pack_qty || 1)))
  quoteForm.pack_unit = q.pack_unit || '盘'
  quoteForm.moq = Math.max(1, Math.round(Number(q.moq || 1)))
  quoteForm.tax_included = Boolean(q.tax_included ?? true)
  quoteForm.is_preferred = Boolean(q.is_preferred)
  showQuoteForm.value = true
}

async function saveQuote() {
  if (!activeDetail.value || !quoteForm.supplier_name.trim()) {
    return ElMessage.warning('请填写供应商名称')
  }
  const mid = activeDetail.value.material.id
  savingQuote.value = true
  try {
    await apiHttp.post(`/erp-bom/master-materials/${mid}/quotes`, { ...quoteForm })
    ElMessage.success('报价已保存')
    resetQuoteForm()
    await loadDetail(mid)
    await loadMaterials()
  } catch (e) {
    ElMessage.error(e.message || '保存报价失败')
  } finally {
    savingQuote.value = false
  }
}

async function setPreferred(q) {
  const mid = activeDetail.value.material.id
  try {
    await apiHttp.post(`/erp-bom/master-materials/${mid}/quotes`, { ...q, is_preferred: true })
    ElMessage.success('已设为首选供应商并同步核定单价与最小包装')
    await loadDetail(mid)
    await loadMaterials()
  } catch (e) {
    ElMessage.error(e.message || '切换失败')
  }
}

async function deleteQuote(qid) {
  try {
    await apiHttp.delete(`/erp-bom/master-materials/quotes/${qid}`)
    ElMessage.success('已删除报价')
    await loadDetail(activeDetail.value.material.id)
    await loadMaterials()
  } catch (e) {
    ElMessage.error(e.message || '删除失败')
  }
}

onMounted(loadMaterials)
</script>

<style scoped>
.split-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr);
  gap: 14px;
  align-items: start;
}

.split-grid > * {
  min-width: 0;
}

@media (max-width: 1080px) {
  .split-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
  padding: 12px;
  background: #fafafa;
  border: 1px solid #ececee;
  border-radius: 8px;
}

@media (max-width: 720px) {
  .meta-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.meta-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.meta-field label {
  font-size: 11px;
  color: #71717a;
}

.quote-editor {
  padding: 12px;
  background: #fafafa;
  border: 1px solid #e4e4e7;
  border-radius: 8px;
  margin-bottom: 12px;
}

.quote-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
</style>
