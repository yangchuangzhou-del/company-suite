<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">商品信息</h2>
        <p class="page-subtitle">成品、半成品与原材料统一主档，维护条码、价格、库存与启停状态</p>
      </div>
      <div class="filter-right">
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openModal('add')">+ 新增商品</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.materialId" placeholder="商品ID" clearable style="width: 95px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.materialParam" placeholder="条码 / 名称 / 助记码" clearable style="width: 185px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.materialType" placeholder="类型" style="width: 118px;" @change="onSearch">
          <el-option label="全部类型" value="ALL" />
          <el-option label="成品" value="PRODUCT" />
          <el-option label="半成品" value="SEMI" />
          <el-option label="原材料" value="MATERIAL" />
        </el-select>
        <el-input v-model="filters.standard" placeholder="规格" clearable style="width: 130px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.model" placeholder="型号" clearable style="width: 120px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.brand" placeholder="品牌" clearable style="width: 115px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-select v-model="filters.enabled" placeholder="启停状态" clearable style="width: 110px;" @change="onSearch">
          <el-option label="全部状态" value="" />
          <el-option label="启用" value="1" />
          <el-option label="停用" value="0" />
        </el-select>
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无商品数据">
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="mBarCode" label="条码" width="130">
          <template #default="{ row }"><span class="mono-code">{{ row.mBarCode || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="名称" min-width="170" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="mono-tag" style="margin-right: 6px;">#{{ row.id }}</span>
            <span style="font-weight: 500;">{{ row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="84" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ matTypeLabel(row.materialType) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="standard" label="规格" min-width="135" show-overflow-tooltip />
        <el-table-column prop="model" label="型号" width="100" show-overflow-tooltip />
        <el-table-column prop="brand" label="品牌" width="95" show-overflow-tooltip />
        <el-table-column prop="categoryName" label="类别" width="100" show-overflow-tooltip />
        <el-table-column prop="defaultSupplierName" label="默认供应商" width="115" show-overflow-tooltip />
        <el-table-column prop="unit" label="单位" width="70" align="center">
          <template #default="{ row }">{{ row.unit || row.unitName || '-' }}</template>
        </el-table-column>
        <el-table-column label="库存" width="82" align="right">
          <template #default="{ row }"><span class="tabular-nums" style="font-weight: 600;">{{ fmtNum(row.stock) }}</span></template>
        </el-table-column>
        <el-table-column label="成本价" width="125" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.purchaseDecimal || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="销售价" width="125" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.wholesaleDecimal || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="零售价" width="125" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.commodityDecimal || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="最低售价" width="125" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.lowDecimal || 0, 6) }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="86" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'warn'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="115" show-overflow-tooltip />
        <el-table-column label="操作" width="205" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal('edit', row)">编辑</el-button>
              <el-button link @click="openModal('copy', row)">复制</el-button>
              <el-button link @click="toggleEnabled(row)">{{ row.enabled ? '停用' : '启用' }}</el-button>
              <el-popconfirm
                v-if="!row.enabled && Number(row.stock || 0) <= 0"
                title="确认将该停用且零库存商品置为失效吗？"
                @confirm="invalidateRow(row)"
              >
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
            <span v-else style="color: #a1a1aa; font-size: 12px;">已失效</span>
          </template>
        </el-table-column>
      </el-table>

      <div style="display: flex; justify-content: flex-end; margin-top: 14px;">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.size"
          :page-sizes="[10, 20, 30, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadList"
          @size-change="onSearch"
        />
      </div>
    </div>

    <MaterialEditDrawer
      v-model="modalVisible"
      :mode="modalMode"
      :record="modalRecord"
      @saved="loadList"
    />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney, fmtNum } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import MaterialEditDrawer from '@/components/MaterialEditDrawer.vue'

const loading = ref(false)
const rows = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })

const filters = reactive({
  materialId: '',
  materialParam: '',
  materialType: 'PRODUCT',
  standard: '',
  model: '',
  brand: '',
  enabled: '',
  isValid: '0'
})

const modalVisible = ref(false)
const modalMode = ref('add')
const modalRecord = ref(null)

function matTypeLabel(t) {
  return { PRODUCT: '成品', SEMI: '半成品', MATERIAL: '原料' }[String(t || '').toUpperCase()] || '原料'
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { materialId: '', materialParam: '', materialType: 'PRODUCT', standard: '', model: '', brand: '', enabled: '', isValid: '0' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const search = {
      materialId: filters.materialId || '',
      materialParam: filters.materialParam || '',
      materialType: filters.materialType === 'ALL' ? '' : filters.materialType,
      standard: filters.standard || '',
      model: filters.model || '',
      brand: filters.brand || '',
      enabled: filters.enabled || '',
      mpList: ''
    }
    const res = await fetchLegacyList('material', {
      currentPage: pagination.page,
      pageSize: pagination.size,
      search: JSON.stringify(search)
    }, filters.isValid)
    rows.value = res?.rows || []
    pagination.total = Number(res?.total || rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载商品失败')
  } finally {
    loading.value = false
  }
}

function openModal(mode, row = null) {
  modalMode.value = mode
  modalRecord.value = row
  modalVisible.value = true
}

async function toggleEnabled(row) {
  try {
    await erpHttp.post('/material/batchSetStatus', { status: !row.enabled, ids: String(row.id) })
    ElMessage.success(row.enabled ? '已停用' : '已启用')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '状态切换失败')
  }
}

async function invalidateRow(row) {
  try {
    await erpHttp.delete('/material/delete', { params: { id: row.id } })
    ElMessage.success('商品已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(loadList)
</script>
