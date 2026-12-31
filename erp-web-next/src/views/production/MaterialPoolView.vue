<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">物料中心</h2>
        <p class="page-subtitle">维护物料核定单价、供应商报价与独立最小采购包装（MPQ）</p>
      </div>
      <div class="filter-right">
        <ValiditySelect v-model="validity" @change="loadMaterials" />
        <el-button @click="loadMaterials">刷新列表</el-button>
        <el-button type="primary" @click="openCreateMaterial">新增物料</el-button>
      </div>
    </div>

    <div class="split-grid">
      <!-- Left: Material Master List -->
      <div class="surface-card">
        <div class="filter-bar" style="margin-bottom: 12px;">
          <el-input
            v-model="query"
            placeholder="搜名称 / 规格 / 供应商"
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
          <el-table-column type="index" label="#" width="42" align="center" />
          <el-table-column label="规格 / 名称" min-width="155">
            <template #default="{ row }">
              <div style="font-weight: 500; color: #18181b;">
                {{ row.spec || row.part_name || '-' }}
                <span v-if="isRowInvalid(row)" class="status-pill" style="margin-left: 6px;"><span class="status-dot danger" />已失效</span>
              </div>
              <div style="display: flex; align-items: center; gap: 6px; margin-top: 2px; flex-wrap: wrap;">
                <span v-if="row.part_name && row.spec && row.part_name !== row.spec" style="font-size: 11px; color: #71717a;">{{ row.part_name }}</span>
                <span v-if="Number(row.pack_qty || 1) > 1" class="mono-tag">
                  1{{ row.pack_unit || '盘' }}={{ Number(row.pack_qty) }}{{ row.unit || 'PCS' }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="默认供应商" width="110" show-overflow-tooltip>
            <template #default="{ row }">
              <span>{{ row.default_supplier || row.preferred_supplier || '-' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="单价 / 最低价" width="128" align="right">
            <template #default="{ row }">
              <div class="tabular-nums">¥{{ fmtMoney(row.std_price, 6) }}</div>
              <el-tooltip
                v-if="Number(row.best_price || 0) > 0 && Number(row.std_price || 0) > Number(row.best_price || 0) + 1e-6"
                :content="`更低有效报价（${row.best_supplier || '其它供应商'}）`"
                placement="top"
              >
                <div class="tabular-nums" style="font-size: 11px; color: #15803d; font-weight: 600;">
                  ↓ ¥{{ fmtMoney(row.best_price, 6) }}
                </div>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="64" align="center" fixed="right">
            <template #default="{ row }">
              <el-popconfirm v-if="!isRowInvalid(row)" title="确认将该物料置为失效吗？" @confirm="invalidateMaterial(row.id)">
                <template #reference>
                  <el-button link type="danger" size="small" @click.stop>失效</el-button>
                </template>
              </el-popconfirm>
              <span v-else style="color: #a1a1aa; font-size: 11px;">已失效</span>
            </template>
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
              <div v-if="activeDetail.material.part_name && activeDetail.material.spec && activeDetail.material.part_name !== activeDetail.material.spec" style="font-size: 12px; color: #71717a; margin-top: 2px;">
                {{ activeDetail.material.part_name }}
              </div>
            </div>
          </div>

          <div class="meta-grid">
            <div class="meta-field">
              <label>核定单价 (¥/{{ metaForm.unit || 'PCS' }})</label>
              <div class="meta-readonly-val tabular-nums">¥{{ fmtMoney(metaForm.std_price, 6) }}</div>
            </div>
            <div class="meta-field">
              <label>默认供应商</label>
              <div class="meta-readonly-val">{{ metaForm.default_supplier || '-' }}</div>
            </div>
            <div class="meta-field">
              <label>物料最小基本单位</label>
              <div class="meta-readonly-val">{{ metaForm.unit || 'PCS' }}</div>
            </div>
            <div class="meta-field">
              <label>供应商最小购买单位</label>
              <div class="meta-readonly-val">{{ metaForm.pack_unit || '盘' }}</div>
            </div>
            <div class="meta-field">
              <label>每{{ metaForm.pack_unit || '盘' }}含{{ metaForm.unit || 'PCS' }}数 (n)</label>
              <div class="meta-readonly-val tabular-nums">{{ Number(metaForm.pack_qty || 1) }}</div>
            </div>
          </div>
          <div style="font-size: 12px; color: #52525b; margin-top: 8px; padding: 6px 10px; background: #fafafa; border: 1px solid #ececee; border-radius: 6px;">
            换算关系：<b>1 {{ metaForm.pack_unit || '盘' }}</b>（供应商最小购买单位） = <b>{{ Number(metaForm.pack_qty || 1) }} {{ metaForm.unit || 'PCS' }}</b>（当前物料最小基本单位）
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
                    <div style="display: flex; align-items: center; justify-content: space-between;">
                      <label>供应商 *</label>
                      <button type="button" class="inline-add-sup" @click="openQuickSupplier('quote')">+ 新增</button>
                    </div>
                    <el-select v-model="quoteForm.supplier_name" size="small" filterable allow-create default-first-option clearable placeholder="选择或输入供应商" style="width: 100%;">
                      <el-option v-for="s in supplierOptions" :key="s.id" :label="s.supplier" :value="s.supplier" />
                    </el-select>
                  </div>
                  <div class="meta-field">
                    <label>品牌</label>
                    <el-input v-model="quoteForm.brand" placeholder="选填" size="small" />
                  </div>
                  <div class="meta-field">
                    <label>含税单价 (¥/{{ activeDetail.material.unit || 'PCS' }}) *</label>
                    <el-input-number v-model="quoteForm.raw_price" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" />
                  </div>
                  <div class="meta-field">
                    <label>供应商最小购买单位</label>
                    <el-select v-model="quoteForm.pack_unit" size="small" style="width: 100%;">
                      <el-option v-for="u in packUnits" :key="u" :label="u" :value="u" />
                    </el-select>
                  </div>
                  <div class="meta-field">
                    <label>每{{ quoteForm.pack_unit || '盘' }}含{{ activeDetail.material.unit || 'PCS' }}数</label>
                    <el-input-number v-model="quoteForm.pack_qty" :min="1" :precision="0" :controls="false" size="small" style="width: 100%;" />
                  </div>
                  <div class="meta-field">
                    <label>起订量 (MOQ)</label>
                    <el-input-number v-model="quoteForm.moq" :min="1" :precision="0" :controls="false" size="small" style="width: 100%;" />
                  </div>
                </div>
                <div style="font-size: 12px; color: #52525b; margin-top: 8px;">
                  采购换算：<b>1 {{ quoteForm.pack_unit || '盘' }} = {{ Number(quoteForm.pack_qty || 1) }} {{ activeDetail.material.unit || 'PCS' }}</b>
                </div>
                <div style="display: flex; justify-content: flex-end; align-items: center; gap: 8px; margin-top: 10px;">
                  <el-button size="small" @click="resetQuoteForm">取消</el-button>
                  <el-button type="primary" size="small" :loading="savingQuote" @click="saveQuote">保存报价</el-button>
                </div>
              </div>

              <el-table :data="activeDetail.quotes || []" size="small">
                <el-table-column label="供应商 / 品牌" min-width="140">
                  <template #default="{ row }">
                    <div style="font-weight: 500;">
                      {{ row.supplier_name || '-' }}
                      <span v-if="row.is_preferred" class="mono-tag" style="margin-left: 6px; background: #18181b; color: #fff; border-color: #18181b;">默认</span>
                    </div>
                    <div v-if="row.brand" style="font-size: 11px; color: #71717a;">{{ row.brand }}</div>
                  </template>
                </el-table-column>
                <el-table-column label="含税单价" width="110" align="right">
                  <template #default="{ row }"><b>¥{{ fmtMoney(row.effective_unit_price, 6) }}</b></template>
                </el-table-column>
                <el-table-column label="供应商最小购买换算" width="145" align="center">
                  <template #default="{ row }">
                    <span class="mono-tag">
                      1{{ row.pack_unit || '盘' }} = {{ Math.round(Number(row.pack_qty || 1)) }}{{ activeDetail.material.unit || 'PCS' }}
                    </span>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="136" align="center">
                  <template #default="{ row }">
                    <el-button v-if="!row.is_preferred" link size="small" @click="setDefaultSupplier(row)">设为默认</el-button>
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
          <AuditMetaBar :record="activeDetail.material" />
        </template>
        <el-empty v-else description="请从左侧选择一条物料查看详情与供应商 MPQ 报价" />
      </div>
    </div>

    <!-- 新增物料弹窗 -->
    <el-dialog v-model="createMatVisible" title="新增物料主档" width="520px">
      <el-form label-width="105px">
        <el-form-item label="物料名称 *"><el-input v-model="createMatForm.part_name" placeholder="如：贴片电阻 / 传感器" /></el-form-item>
        <el-form-item label="规格型号 *"><el-input v-model="createMatForm.spec" placeholder="如：10K 1% R0402" /></el-form-item>
        <el-form-item label="封装 / 品牌">
          <div style="display: flex; gap: 8px; width: 100%;">
            <el-input v-model="createMatForm.footprint" placeholder="封装（选填）" />
            <el-input v-model="createMatForm.brand" placeholder="品牌（选填）" />
          </div>
        </el-form-item>
        <el-form-item label="基本单位 / MPQ">
          <div style="display: flex; gap: 8px; width: 100%;">
            <el-input v-model="createMatForm.unit" placeholder="PCS" style="width: 90px;" />
            <el-input-number v-model="createMatForm.pack_qty" :min="1" :precision="0" :controls="false" placeholder="最小包装量" style="flex: 1;" />
            <el-select v-model="createMatForm.pack_unit" style="width: 85px;">
              <el-option v-for="u in packUnits" :key="u" :label="u" :value="u" />
            </el-select>
          </div>
        </el-form-item>
        <el-form-item label="核定单价 (¥)"><el-input-number v-model="createMatForm.std_price" :min="0" :precision="6" :controls="false" style="width: 100%;" /></el-form-item>
        <el-form-item label="默认供应商"><el-input v-model="createMatForm.default_supplier" placeholder="选填" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createMatVisible = false">取消</el-button>
        <el-button type="primary" :loading="creatingMat" @click="submitCreateMaterial">确认新增</el-button>
      </template>
    </el-dialog>

    <!-- 快速新增供应商弹窗 -->
    <el-dialog v-model="quickSupVisible" title="快速新增供应商" width="440px" append-to-body>
      <el-form label-width="104px">
        <el-form-item label="供应商名称" required>
          <el-input v-model="quickSupForm.supplier" placeholder="如：立创商城 / 深圳晶芯电子" @keyup.enter="submitQuickSupplier" />
        </el-form-item>
        <el-form-item label="联系人">
          <el-input v-model="quickSupForm.contacts" placeholder="选填" />
        </el-form-item>
        <el-form-item label="联系电话">
          <el-input v-model="quickSupForm.telephone" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="quickSupVisible = false">取消</el-button>
        <el-button type="primary" :loading="quickSupSaving" @click="submitQuickSupplier">保存并选用</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const packUnits = ['盘', '盒', '卷', '袋', '箱', '个']
const validity = ref('0')
const listLoading = ref(false)
const detailLoading = ref(false)
const savingMeta = ref(false)
const savingQuote = ref(false)

const query = ref('')
const materials = ref([])
const supplierOptions = ref([])
const activeDetail = ref(null)
const activeTab = ref('quotes')
const showQuoteForm = ref(false)
let origPrice = 0

const createMatVisible = ref(false)
const creatingMat = ref(false)
const createMatForm = reactive({
  part_name: '',
  spec: '',
  footprint: '',
  brand: '',
  unit: 'PCS',
  pack_qty: 1,
  pack_unit: '盘',
  std_price: 0,
  default_supplier: ''
})

function openCreateMaterial() {
  createMatForm.part_name = ''
  createMatForm.spec = ''
  createMatForm.footprint = ''
  createMatForm.brand = ''
  createMatForm.unit = 'PCS'
  createMatForm.pack_qty = 1
  createMatForm.pack_unit = '盘'
  createMatForm.std_price = 0
  createMatForm.default_supplier = ''
  createMatVisible.value = true
}

async function submitCreateMaterial() {
  if (!createMatForm.part_name.trim() && !createMatForm.spec.trim()) {
    return ElMessage.warning('请填写物料名称或规格型号')
  }
  creatingMat.value = true
  try {
    const res = await apiHttp.post('/erp-bom/master-materials', { ...createMatForm })
    ElMessage.success('已新增物料主档')
    createMatVisible.value = false
    await loadMaterials()
    if (res?.material?.id) await loadDetail(res.material.id)
  } catch (e) {
    ElMessage.error(e.message || '新增物料失败')
  } finally {
    creatingMat.value = false
  }
}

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
  tax_included: true
})

const quickSupVisible = ref(false)
const quickSupSaving = ref(false)
const quickSupTarget = ref('quote')
const quickSupForm = reactive({ supplier: '', contacts: '', telephone: '' })

function openQuickSupplier(target = 'quote') {
  quickSupTarget.value = target
  quickSupForm.supplier = ''
  quickSupForm.contacts = ''
  quickSupForm.telephone = ''
  quickSupVisible.value = true
}

async function loadSuppliers() {
  try {
    const r = await apiHttp.get('/erp-bom/suppliers')
    supplierOptions.value = r?.items || []
  } catch {
    // ignore
  }
}

async function submitQuickSupplier() {
  const name = quickSupForm.supplier.trim()
  if (!name) return ElMessage.warning('请填写供应商名称')
  quickSupSaving.value = true
  try {
    await apiHttp.post('/erp-v2/partners', {
      supplier: name,
      partner_role: '供应商',
      contacts: quickSupForm.contacts.trim(),
      telephone: quickSupForm.telephone.trim()
    })
    await loadSuppliers()
    if (quickSupTarget.value === 'meta') {
      metaForm.default_supplier = name
    } else {
      quoteForm.supplier_name = name
    }
    ElMessage.success(`已新增供应商「${name}」并自动选中`)
    quickSupVisible.value = false
  } catch (e) {
    ElMessage.error(e.message || '新增供应商失败')
  } finally {
    quickSupSaving.value = false
  }
}

async function loadMaterials() {
  listLoading.value = true
  try {
    const res = await apiHttp.get('/erp-bom/master-materials', { params: { q: query.value || '', is_valid: validity.value } })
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
  showQuoteForm.value = true
}

async function saveQuote() {
  if (!activeDetail.value || !quoteForm.supplier_name.trim()) {
    return ElMessage.warning('请填写供应商名称')
  }
  if (!quoteForm.raw_price || Number(quoteForm.raw_price) <= 0) {
    return ElMessage.warning('含税单价必须大于 0')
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

async function setDefaultSupplier(q) {
  if (!activeDetail.value) return
  const mid = activeDetail.value.material.id
  try {
    await apiHttp.post(`/erp-bom/master-materials/${mid}/quotes`, { ...q, is_preferred: true })
    ElMessage.success(`已将「${q.supplier_name}」设为默认供应商，并同步核定单价与最小包装`)
    await loadDetail(mid)
    await loadMaterials()
  } catch (e) {
    ElMessage.error(e.message || '设置默认供应商失败')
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

async function invalidateMaterial(id) {
  try {
    await apiHttp.delete(`/erp-bom/master-materials/${id}`)
    ElMessage.success('物料已置为失效')
    if (activeDetail.value?.material?.id === id) activeDetail.value = null
    await loadMaterials()
  } catch (e) {
    ElMessage.error(e.message || '失效操作失败')
  }
}

onMounted(() => {
  loadMaterials()
  loadSuppliers()
})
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

.meta-readonly-val {
  font-size: 14px;
  font-weight: 600;
  color: #18181b;
  padding: 4px 0 2px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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

.inline-add-sup {
  border: none;
  background: none;
  padding: 0;
  font-size: 11px;
  color: #18181b;
  font-weight: 500;
  cursor: pointer;
}

.inline-add-sup:hover {
  text-decoration: underline;
}
</style>
