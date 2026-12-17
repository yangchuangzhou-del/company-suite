<template>
  <div class="bridge-page">
    <div class="page-head">
      <div>
        <h3>SKU映射与库存请购</h3>
        <p class="sub">按速卖通店铺与商品名称检索，将跨店多链接 SKU 批量绑定至 ERP 商品（单品或组合装）并同步 ERP 价格</p>
      </div>
    </div>

    <el-card shadow="never" class="bridge-card">
      <div class="toolbar">
        <el-select
          v-model="selectedShopId"
          placeholder="搜索 / 选择速卖通店铺"
          clearable
          filterable
          size="small"
          style="width: 190px"
          @change="loadMappings"
        >
          <el-option v-for="s in shops" :key="s.shop_id" :label="s.shop_name" :value="s.shop_id" />
        </el-select>
        <el-input
          v-model="searchQ"
          placeholder="模糊查询商品名称 / 速卖通SKU编码 / 规格"
          clearable
          size="small"
          style="width: 270px"
          @keyup.enter="loadMappings"
        />
        <el-select v-model="listingStatus" clearable placeholder="上架状态" size="small" style="width: 115px">
          <el-option label="全部状态" value="" />
          <el-option label="在售" value="在售" />
          <el-option label="下架" value="下架" />
        </el-select>
        <el-checkbox v-model="onlyUnmapped" @change="loadMappings">仅看未绑定</el-checkbox>
        <el-button type="primary" size="small" @click="loadMappings">查询</el-button>
        <el-button
          type="success"
          size="small"
          :disabled="selectedSkuRows.length === 0"
          @click="openBatchBindDialog"
        >
          批量绑定同款ERP商品 ({{ selectedSkuRows.length }})
        </el-button>
        <el-button type="warning" size="small" :loading="busyAction" @click="handleSyncCostFromErp">同步ERP价格</el-button>
      </div>

      <el-table
        :data="displayedMappings"
        v-loading="loadingMap"
        stripe
        border
        size="small"
        @selection-change="onSkuSelectionChange"
        style="width: 100%"
      >
        <el-table-column type="selection" width="42" />
        <el-table-column prop="shop_name" label="店铺" width="120" show-overflow-tooltip />
        <el-table-column prop="sku_code" label="速卖通SKU编码" min-width="145">
          <template #default="{ row }">{{ row.sku_code || '-' }}</template>
        </el-table-column>
        <el-table-column prop="product_title" label="商品名称" min-width="220" show-overflow-tooltip />
        <el-table-column label="状态" width="76" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.listing_status" size="small" :type="row.listing_status === '在售' ? 'success' : 'info'">
              {{ row.listing_status }}
            </el-tag>
            <span v-else style="color: #94a3b8">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="color_spec" label="SKU名称" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.color_spec || '-' }}</template>
        </el-table-column>
        <el-table-column label="速卖通价格" width="110" align="right">
          <template #default="{ row }">{{ row.supply_price != null ? '¥' + Number(row.supply_price).toFixed(2) : '-' }}</template>
        </el-table-column>
        <el-table-column label="绑定ERP商品" min-width="220">
          <template #default="{ row }">
            <div v-if="row.mapped">
              <el-tag
                v-for="b in row.bindings"
                :key="b.id || b.erp_bar_code"
                size="small"
                type="success"
                style="margin: 2px"
              >
                {{ b.erp_bar_code }}{{ b.erp_name ? ' ' + b.erp_name : '' }} × {{ b.deduct_qty }}
              </el-tag>
            </div>
            <el-tag v-else size="small" type="info">未绑定</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="ERP价格" width="110" align="right">
          <template #default="{ row }">{{ row.erp_ref_cost != null ? '¥' + Number(row.erp_ref_cost).toFixed(2) : '-' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="95" fixed="right" align="center">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openBindDialog(row)">绑定ERP</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 手工绑定 / 跨店批量 N→1 单选 ERP 商品弹窗 -->
    <el-dialog v-model="bindDialogVisible" title="绑定 ERP 商品（单选 1 个 ERP 商品）" width="680px">
      <div v-if="editingSku || batchTargets.length > 0">
        <div
          v-if="batchTargets.length > 0"
          style="margin-bottom: 10px; padding: 8px 12px; background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; font-size: 12px;"
        >
          <div style="font-weight: 600; color: #1d4ed8; margin-bottom: 4px;">
            批量跨店多链接绑定：已选 {{ batchTargets.length }} 个速卖通 SKU（多店铺/多链接 → 仅单选 1 个 ERP 商品）
          </div>
          <div style="max-height: 72px; overflow-y: auto; display: flex; flex-wrap: wrap; gap: 4px;">
            <el-tag v-for="t in batchTargets" :key="t.sku_id" size="small" type="info">
              {{ t.shop_name || ('店#' + t.shop_id) }} · {{ t.color_spec || t.sku_code || t.sku_id }}
            </el-tag>
          </div>
        </div>
        <p v-else style="margin-bottom: 10px">
          <b>速卖通 SKU：</b>{{ editingSku.shop_name || ('店#' + editingSku.shop_id) }} / {{ editingSku.sku_code || editingSku.sku_id }} — {{ editingSku.product_title }}<span v-if="editingSku.color_spec">（{{ editingSku.color_spec }}）</span>
        </p>

        <div class="toolbar">
          <el-input
            v-model="erpSearchQ"
            placeholder="输入ERP商品名称或条码搜索"
            clearable
            size="small"
            style="flex: 1"
            @keyup.enter="searchErpMats"
          />
          <el-button size="small" type="primary" @click="searchErpMats">搜索ERP商品</el-button>
        </div>

        <el-table
          :data="erpSearchResults"
          size="small"
          border
          max-height="230"
          highlight-current-row
          @row-click="selectSingleErpMat"
          style="margin-bottom: 12px; cursor: pointer"
        >
          <el-table-column label="单选" width="58" align="center">
            <template #default="{ row }">
              <el-radio
                :model-value="selectedErpMat ? selectedErpMat.erp_material_extend_id : null"
                :value="row.materialExtendId"
                @change="() => selectSingleErpMat(row)"
                @click.stop
              >
                &nbsp;
              </el-radio>
            </template>
          </el-table-column>
          <el-table-column prop="barCode" label="ERP条码" width="145" />
          <el-table-column prop="name" label="名称" min-width="150" show-overflow-tooltip />
          <el-table-column prop="purchaseDecimal" label="ERP价格" width="110" align="right">
            <template #default="{ row }">
              {{ row.purchaseDecimal != null ? '¥' + Number(row.purchaseDecimal).toFixed(2) : '¥0.00' }}
            </template>
          </el-table-column>
        </el-table>

        <div
          style="padding: 10px 12px; border-radius: 6px; border: 1px solid #e2e8f0; background: #f8fafc; font-size: 13px;"
        >
          <span style="font-weight: 600; color: #334155;">当前已选 ERP 商品（仅允许单选）：</span>
          <template v-if="selectedErpMat">
            <el-tag type="success" size="small" style="margin-left: 6px;">
              {{ selectedErpMat.erp_bar_code }} · {{ selectedErpMat.erp_name || '未命名' }}
              <span v-if="selectedErpMat.purchase_decimal != null"> (¥{{ Number(selectedErpMat.purchase_decimal).toFixed(2) }})</span>
            </el-tag>
          </template>
          <span v-else style="color: #94a3b8; margin-left: 6px;">请点击上方列表单选 1 个 ERP 商品</span>
        </div>

        <div style="margin-top: 10px;">
          <el-checkbox v-model="bindSyncCost">保存绑定时立即将 ERP 价格回写为所选 SKU 的采购成本</el-checkbox>
        </div>
      </div>
      <template #footer>
        <el-button @click="bindDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :disabled="!selectedErpMat"
          :loading="busyAction"
          @click="saveSkuBinding"
        >
          {{ batchTargets.length > 0 ? `批量保存 (${batchTargets.length}个SKU)` : '保存绑定' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'

const shops = ref([])
const selectedShopId = ref(null)
const searchQ = ref('')
const listingStatus = ref('')
const onlyUnmapped = ref(false)
const mappings = ref([])
const displayedMappings = computed(() => {
  if (!listingStatus.value) return mappings.value
  return mappings.value.filter((r) => r.listing_status === listingStatus.value)
})
const loadingMap = ref(false)
const busyAction = ref(false)
const selectedSkuRows = ref([])

const bindDialogVisible = ref(false)
const editingSku = ref(null)
const batchTargets = ref([])
const bindSyncCost = ref(true)
const erpSearchQ = ref('')
const erpSearchResults = ref([])
const selectedErpMat = ref(null)

async function initMeta() {
  try {
    const sRes = await axios.get('/api/shops')
    shops.value = sRes.data || []
  } catch (e) {
    console.error(e)
  }
}

async function loadMappings() {
  loadingMap.value = true
  try {
    const res = await axios.get('/api/bridge/skus/mappings', {
      params: {
        shop_id: selectedShopId.value || undefined,
        q: searchQ.value,
        only_unmapped: onlyUnmapped.value || undefined,
      },
    })
    mappings.value = res.data?.items || []
    selectedSkuRows.value = []
  } finally {
    loadingMap.value = false
  }
}

async function handleSyncCostFromErp() {
  busyAction.value = true
  try {
    const res = await axios.post('/api/bridge/cost/sync-from-erp', null, { params: { shop_id: selectedShopId.value || undefined } })
    ElMessage.success(`已同步 ERP 价格：更新 ${res.data?.updated || 0} 个 SKU 的成本`)
    await loadMappings()
  } finally {
    busyAction.value = false
  }
}

function onSkuSelectionChange(rows) {
  selectedSkuRows.value = rows || []
}

function openBindDialog(row) {
  editingSku.value = row
  batchTargets.value = []
  erpSearchQ.value = ''
  const firstBinding = (row.bindings || [])[0]
  selectedErpMat.value = firstBinding
    ? {
        erp_material_id: firstBinding.erp_material_id,
        erp_material_extend_id: firstBinding.erp_material_extend_id,
        erp_bar_code: firstBinding.erp_bar_code,
        erp_name: firstBinding.erp_name,
        purchase_decimal: firstBinding.erp_purchase_price,
        deduct_qty: 1,
      }
    : null
  bindDialogVisible.value = true
  searchErpMats()
}

function openBatchBindDialog() {
  if (!selectedSkuRows.value.length) return
  editingSku.value = null
  batchTargets.value = [...selectedSkuRows.value]
  erpSearchQ.value = ''
  selectedErpMat.value = null
  bindDialogVisible.value = true
  searchErpMats()
}

async function searchErpMats() {
  const res = await axios.get('/api/bridge/materials/search', {
    params: { q: erpSearchQ.value },
  })
  erpSearchResults.value = res.data?.items || []
}

function selectSingleErpMat(mat) {
  if (!mat) return
  selectedErpMat.value = {
    erp_material_id: mat.materialId,
    erp_material_extend_id: mat.materialExtendId,
    erp_bar_code: mat.barCode,
    erp_name: mat.name,
    purchase_decimal: mat.purchaseDecimal,
    deduct_qty: 1,
  }
}

async function saveSkuBinding() {
  if (!selectedErpMat.value) {
    ElMessage.warning('请先单选 1 个 ERP 商品')
    return
  }
  const targets =
    batchTargets.value.length > 0
      ? batchTargets.value.map((r) => ({ sku_id: r.sku_id, shop_id: r.shop_id }))
      : editingSku.value
        ? [{ sku_id: editingSku.value.sku_id, shop_id: editingSku.value.shop_id }]
        : []
  if (!targets.length) return
  busyAction.value = true
  try {
    const res = await axios.post('/api/bridge/skus/batch-bind', {
      items: targets,
      bindings: [
        {
          erp_material_id: selectedErpMat.value.erp_material_id,
          erp_material_extend_id: selectedErpMat.value.erp_material_extend_id,
          erp_bar_code: selectedErpMat.value.erp_bar_code,
          erp_name: selectedErpMat.value.erp_name,
          deduct_qty: 1,
        },
      ],
      default_depot_id: null,
      sync_cost: bindSyncCost.value,
    })
    const d = res.data || {}
    ElMessage.success(
      `已绑定 ${d.bound_skus || targets.length} 个速卖通 SKU` +
        (d.cost_updated ? `，同步更新成本 ${d.cost_updated} 条 (¥${Number(d.ref_cost || 0).toFixed(2)})` : '')
    )
    bindDialogVisible.value = false
    await loadMappings()
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '绑定保存失败')
  } finally {
    busyAction.value = false
  }
}

onMounted(async () => {
  await initMeta()
  await loadMappings()
})
</script>

<style scoped>
.bridge-page {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.page-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  background: #fff;
  padding: 12px 16px;
  border-radius: 10px;
}
.page-head h3 {
  font-size: 16px;
  color: #0f172a;
}
.sub {
  font-size: 12px;
  color: #64748b;
  margin-top: 2px;
}
.head-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.bridge-card {
  border-radius: 10px;
}
.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}
</style>
