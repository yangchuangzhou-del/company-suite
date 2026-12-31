<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">仓库列表</h2>
        <p class="page-subtitle">统一维护原料仓、半成品仓、成品仓、平台托管仓、编码与默认仓库</p>
      </div>
      <div class="filter-right">
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openModal(null)">+ 新增仓库</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.name" placeholder="仓库名称" clearable style="width: 170px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.remark" placeholder="备注" clearable style="width: 160px;" @keyup.enter="onSearch" @clear="onSearch" />
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无仓库">
        <el-table-column type="index" label="#" width="48" align="center" />
        <el-table-column prop="name" label="仓库名称" min-width="150">
          <template #default="{ row }">
            <span style="font-weight: 600;">{{ row.name }}</span>
            <span v-if="row.isDefault" class="mono-tag" style="margin-left: 6px;">默认</span>
          </template>
        </el-table-column>
        <el-table-column prop="depotCode" label="仓库编码" width="105">
          <template #default="{ row }"><span class="mono-code">{{ row.depotCode || '-' }}</span></template>
        </el-table-column>
        <el-table-column label="仓库类型" width="110" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ depotTypeLabel(row.depotType || row.depot_type) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="address" label="存放地点" min-width="150" show-overflow-tooltip />
        <el-table-column prop="warehousing" label="仓储费" width="85" align="right" />
        <el-table-column prop="truckage" label="搬运费" width="85" align="right" />
        <el-table-column prop="principalName" label="负责人" width="95" show-overflow-tooltip />
        <el-table-column prop="sort" label="排序" width="70" align="center" />
        <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'warn'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="185" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-button v-if="!row.isDefault" link @click="setDefault(row)">设为默认</el-button>
              <el-popconfirm title="确认将该仓库置为失效吗？" @confirm="invalidateRow(row)">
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
          :page-sizes="[10, 20, 50, 100]"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadList"
          @size-change="onSearch"
        />
      </div>
    </div>

    <el-dialog v-model="modalVisible" :title="form.id ? '编辑仓库' : '新增仓库'" width="780px">
      <el-form label-width="105px" size="large">
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 4px 20px;">
          <el-form-item label="仓库名称" required><el-input v-model="form.name" placeholder="如：原材料仓 / 成品仓" /></el-form-item>
          <el-form-item label="仓库编码" required><el-input v-model="form.depotCode" placeholder="货架前缀，如 R01 / F01" /></el-form-item>
          <el-form-item label="仓库类型">
            <el-select v-model="form.depotType" style="width: 100%;">
              <el-option label="原料仓" value="RAW" />
              <el-option label="半成品仓" value="SEMI" />
              <el-option label="成品仓" value="FINISHED" />
              <el-option label="综合仓" value="GENERAL" />
              <el-option label="平台托管仓" value="PLATFORM" />
            </el-select>
          </el-form-item>
          <el-form-item label="排序"><el-input v-model="form.sort" placeholder="数字越小越靠前" /></el-form-item>
          <el-form-item label="仓储费"><el-input-number v-model="form.warehousing" :precision="6" :controls="false" style="width: 100%;" /></el-form-item>
          <el-form-item label="搬运费"><el-input-number v-model="form.truckage" :precision="6" :controls="false" style="width: 100%;" /></el-form-item>
        </div>
        <el-form-item label="存放地点"><el-input v-model="form.address" placeholder="选填：厂区/楼层/库区详细地址" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="3" placeholder="选填仓库用途说明" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="modalVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })
const filters = reactive({ name: '', remark: '', isValid: '0' })

const modalVisible = ref(false)
const form = reactive({
  id: null,
  name: '',
  depotCode: '',
  depotType: 'GENERAL',
  address: '',
  warehousing: 0,
  truckage: 0,
  sort: '',
  remark: ''
})

function depotTypeLabel(t) {
  return { RAW: '原料仓', SEMI: '半成品仓', FINISHED: '成品仓', PLATFORM: '平台仓', GENERAL: '综合仓' }[String(t || 'GENERAL').toUpperCase()] || '综合仓'
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { name: '', remark: '', isValid: '0' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const res = await fetchLegacyList('depot', {
      currentPage: pagination.page,
      pageSize: pagination.size,
      search: JSON.stringify({ name: filters.name || '', remark: filters.remark || '' })
    }, filters.isValid)
    rows.value = res?.rows || []
    pagination.total = Number(res?.total || rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载仓库失败')
  } finally {
    loading.value = false
  }
}

function openModal(row) {
  Object.assign(form, {
    id: row?.id || null,
    name: row?.name || '',
    depotCode: row?.depotCode || '',
    depotType: row?.depotType || row?.depot_type || 'GENERAL',
    address: row?.address || '',
    warehousing: Number(row?.warehousing || 0),
    truckage: Number(row?.truckage || 0),
    sort: row?.sort || '',
    remark: row?.remark || ''
  })
  modalVisible.value = true
}

async function submitForm() {
  if (!form.name.trim()) return ElMessage.warning('请输入仓库名称')
  saving.value = true
  try {
    if (form.id) await erpHttp.put('/depot/update', { ...form })
    else await erpHttp.post('/depot/add', { ...form })
    ElMessage.success(form.id ? '仓库已更新' : '仓库已新增')
    modalVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '保存仓库失败')
  } finally {
    saving.value = false
  }
}

async function setDefault(row) {
  try {
    await erpHttp.post('/depot/updateIsDefault', { id: row.id })
    ElMessage.success('已设为默认仓库')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '设置默认失败')
  }
}

async function invalidateRow(row) {
  try {
    await erpHttp.delete('/depot/delete', { params: { id: row.id } })
    ElMessage.success('仓库已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(loadList)
</script>
