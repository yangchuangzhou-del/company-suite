<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ cfg.title }}</h2>
        <p class="page-subtitle">{{ cfg.subtitle }}</p>
      </div>
      <div class="filter-right">
        <template v-if="mode === 'UNIT'">
          <el-button :disabled="selectedIds.length === 0" @click="batchSetUnitStatus(true)">启用</el-button>
          <el-button :disabled="selectedIds.length === 0" @click="batchSetUnitStatus(false)">禁用</el-button>
        </template>
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openModal(null)">+ 新增{{ cfg.shortName }}</el-button>
      </div>
    </div>

    <div v-if="mode !== 'CATEGORY'" class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.keyword" :placeholder="`搜索${cfg.shortName}名称`" clearable style="width: 190px;" @keyup.enter="onSearch" @clear="onSearch" />
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <!-- 计量单位 -->
      <el-table v-if="mode === 'UNIT'" :data="rows" v-loading="loading" empty-text="暂无计量单位" @selection-change="onSelectionChange">
        <el-table-column type="selection" width="42" />
        <el-table-column type="index" label="#" width="48" align="center" />
        <el-table-column prop="name" label="计量单位" min-width="150" />
        <el-table-column prop="basicUnit" label="基本单位" width="110" />
        <el-table-column label="副单位" width="160">
          <template #default="{ row }">{{ row.otherUnit ? `${row.otherUnit}=${row.ratio || 1}${row.basicUnit || ''}` : '-' }}</template>
        </el-table-column>
        <el-table-column label="副单位2" width="160">
          <template #default="{ row }">{{ row.otherUnitTwo ? `${row.otherUnitTwo}=${row.ratioTwo || 1}${row.basicUnit || ''}` : '-' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'warn'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="135" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-popconfirm title="确认将该计量单位置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
            <span v-else style="color: #a1a1aa; font-size: 12px;">已失效</span>
          </template>
        </el-table-column>
      </el-table>

      <!-- 多属性 -->
      <el-table v-else-if="mode === 'ATTRIBUTE'" :data="rows" v-loading="loading" empty-text="暂无多属性">
        <el-table-column type="index" label="#" width="48" align="center" />
        <el-table-column prop="attributeName" label="属性名" width="160" />
        <el-table-column label="属性值" min-width="260">
          <template #default="{ row }">
            <div style="display: flex; gap: 6px; flex-wrap: wrap;">
              <span v-for="v in String(row.attributeValue || '').split('|').filter(Boolean)" :key="v" class="mono-tag">{{ v }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="有效状态" width="90" align="center">
          <template #default="{ row }">
            <span class="status-pill"><span class="status-dot" :class="isRowInvalid(row) ? 'danger' : 'ok'" />{{ isRowInvalid(row) ? '已失效' : '有效' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="135" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-popconfirm title="确认将该属性置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
            <span v-else style="color: #a1a1aa; font-size: 12px;">已失效</span>
          </template>
        </el-table-column>
      </el-table>

      <!-- 商品类别 -->
      <el-table v-else :data="rows" v-loading="loading" row-key="id" default-expand-all empty-text="暂无商品类别">
        <el-table-column prop="title" label="类别名称" min-width="200" />
        <el-table-column prop="serialNo" label="编号" width="140">
          <template #default="{ row }"><span class="mono-code">{{ row.serialNo || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="sort" label="排序" width="85" align="center" />
        <el-table-column prop="remark" label="备注" min-width="180" show-overflow-tooltip />
        <el-table-column label="操作" width="140" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openModal(row)">编辑</el-button>
            <el-popconfirm title="确认将该类别置为失效吗？" @confirm="invalidateRow(row)">
              <template #reference><el-button link type="danger">失效</el-button></template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="mode !== 'CATEGORY'" style="display: flex; justify-content: flex-end; margin-top: 14px;">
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

    <!-- 新增/编辑弹窗 -->
    <el-dialog v-model="modalVisible" :title="form.id ? `编辑${cfg.shortName}` : `新增${cfg.shortName}`" width="480px">
      <el-form v-if="mode === 'UNIT'" label-width="90px">
        <el-form-item label="基本单位" required><el-input v-model="form.basicUnit" placeholder="如：个 / PCS" /></el-form-item>
        <el-form-item label="副单位"><el-input v-model="form.otherUnit" placeholder="如：盘 / 箱" /></el-form-item>
        <el-form-item label="比例"><el-input-number v-model="form.ratio" :min="1" style="width: 100%;" /></el-form-item>
        <el-form-item label="副单位2"><el-input v-model="form.otherUnitTwo" placeholder="选填" /></el-form-item>
        <el-form-item label="比例2"><el-input-number v-model="form.ratioTwo" :min="1" style="width: 100%;" /></el-form-item>
      </el-form>
      <el-form v-else-if="mode === 'ATTRIBUTE'" label-width="90px">
        <el-form-item label="属性名" required><el-input v-model="form.attributeName" placeholder="如：颜色 / 尺寸" /></el-form-item>
        <el-form-item label="属性值" required><el-input v-model="form.attributeValue" placeholder="多个值用 | 分隔，如：红|蓝|黑" /></el-form-item>
      </el-form>
      <el-form v-else label-width="90px">
        <el-form-item label="类别名称" required><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="编号"><el-input v-model="form.serialNo" /></el-form-item>
        <el-form-item label="排序"><el-input v-model="form.sort" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="modalVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { erpHttp } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'

const props = defineProps({ mode: { type: String, default: '' } })
const route = useRoute()
const mode = computed(() => props.mode || route.meta?.mode || 'CATEGORY')

const CFG = {
  CATEGORY: { title: '商品类别', shortName: '商品类别', subtitle: '维护成品与物料层级分类树' },
  UNIT: { title: '计量单位', shortName: '计量单位', subtitle: '维护基本单位与多级包装换算比例' },
  ATTRIBUTE: { title: '多属性管理', shortName: '商品属性', subtitle: '维护颜色、尺码、封装等规格多属性字典' }
}
const cfg = computed(() => CFG[mode.value] || CFG.CATEGORY)

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const selectedIds = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })
const filters = reactive({ keyword: '', isValid: '0' })

const modalVisible = ref(false)
const form = reactive({
  id: null,
  basicUnit: '',
  otherUnit: '',
  ratio: 1,
  otherUnitTwo: '',
  ratioTwo: 1,
  attributeName: '',
  attributeValue: '',
  name: '',
  serialNo: '',
  sort: '',
  remark: ''
})

function onSelectionChange(sel) {
  selectedIds.value = (sel || []).filter((x) => !isRowInvalid(x)).map((x) => x.id)
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { keyword: '', isValid: '0' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    if (mode.value === 'CATEGORY') {
      const res = await erpHttp.get('/materialCategory/getMaterialCategoryTree', { params: { id: '' } })
      rows.value = Array.isArray(res) ? res : (res?.rows || [])
    } else if (mode.value === 'UNIT') {
      const res = await fetchLegacyList('unit', {
        currentPage: pagination.page,
        pageSize: pagination.size,
        search: JSON.stringify({ name: filters.keyword || '' })
      }, filters.isValid)
      rows.value = res?.rows || []
      pagination.total = Number(res?.total || rows.value.length)
    } else {
      const res = await fetchLegacyList('materialAttribute', {
        currentPage: pagination.page,
        pageSize: pagination.size,
        search: JSON.stringify({ name: filters.keyword || '' })
      }, filters.isValid)
      rows.value = res?.rows || []
      pagination.total = Number(res?.total || rows.value.length)
    }
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

function openModal(row) {
  Object.assign(form, {
    id: row?.id || null,
    basicUnit: row?.basicUnit || '',
    otherUnit: row?.otherUnit || '',
    ratio: Number(row?.ratio || 1),
    otherUnitTwo: row?.otherUnitTwo || '',
    ratioTwo: Number(row?.ratioTwo || 1),
    attributeName: row?.attributeName || '',
    attributeValue: row?.attributeValue || '',
    name: row?.title || row?.name || '',
    serialNo: row?.serialNo || '',
    sort: row?.sort || '',
    remark: row?.remark || ''
  })
  modalVisible.value = true
}

async function submitForm() {
  saving.value = true
  try {
    if (mode.value === 'UNIT') {
      if (!form.basicUnit.trim()) return ElMessage.warning('请填写基本单位')
      const payload = { id: form.id || undefined, basicUnit: form.basicUnit, otherUnit: form.otherUnit, ratio: form.ratio, otherUnitTwo: form.otherUnitTwo, ratioTwo: form.ratioTwo }
      if (form.id) await erpHttp.put('/unit/update', payload)
      else await erpHttp.post('/unit/add', payload)
    } else if (mode.value === 'ATTRIBUTE') {
      if (!form.attributeName.trim()) return ElMessage.warning('请填写属性名')
      const payload = { id: form.id || undefined, attributeName: form.attributeName, attributeValue: form.attributeValue }
      if (form.id) await erpHttp.put('/materialAttribute/update', payload)
      else await erpHttp.post('/materialAttribute/add', payload)
    } else {
      if (!form.name.trim()) return ElMessage.warning('请填写类别名称')
      const payload = { id: form.id || undefined, name: form.name, serialNo: form.serialNo, sort: form.sort, remark: form.remark }
      if (form.id) await erpHttp.put('/materialCategory/update', payload)
      else await erpHttp.post('/materialCategory/add', payload)
    }
    ElMessage.success(form.id ? '已更新' : '已新增')
    modalVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function batchSetUnitStatus(status) {
  try {
    await erpHttp.post('/unit/batchSetStatus', { status, ids: selectedIds.value.join(',') })
    ElMessage.success(status ? '已启用' : '已禁用')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

async function invalidateRow(row) {
  try {
    const endpoint = mode.value === 'UNIT' ? '/unit/delete' : mode.value === 'ATTRIBUTE' ? '/materialAttribute/delete' : '/materialCategory/delete'
    await erpHttp.delete(endpoint, { params: { id: row.id } })
    ElMessage.success('已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

watch(() => route.fullPath, () => {
  onReset()
})
onMounted(loadList)
</script>
