<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">客户管理</h2>
        <p class="page-subtitle">维护销售客户档案、联系方式与期初期末应收账款</p>
      </div>
      <div class="filter-right">
        <el-button :disabled="selectedIds.length === 0" @click="batchSetStatus(true)">启用</el-button>
        <el-button :disabled="selectedIds.length === 0" @click="batchSetStatus(false)">禁用</el-button>
        <el-popconfirm title="确认批量置为失效吗？" @confirm="batchInvalidate">
          <template #reference>
            <el-button :disabled="selectedIds.length === 0">批量失效</el-button>
          </template>
        </el-popconfirm>
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openModal(null)">+ 新增客户</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-input v-model="filters.supplier" placeholder="客户名称" clearable style="width: 170px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.contacts" placeholder="联系人" clearable style="width: 140px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.telephone" placeholder="手机号码" clearable style="width: 145px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.phonenum" placeholder="联系电话" clearable style="width: 145px;" @keyup.enter="onSearch" @clear="onSearch" />
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无客户" @selection-change="onSelectionChange">
        <el-table-column type="selection" width="42" />
        <el-table-column type="index" label="#" width="48" align="center" />
        <el-table-column prop="supplier" label="名称" min-width="165" />
        <el-table-column prop="contacts" label="联系人" width="110" />
        <el-table-column prop="telephone" label="手机号码" width="128" />
        <el-table-column prop="phoneNum" label="联系电话" width="128" />
        <el-table-column prop="email" label="电子邮箱" min-width="145" show-overflow-tooltip />
        <el-table-column label="期初应收" width="105" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.beginNeedGet || 0, 2) }}</span></template>
        </el-table-column>
        <el-table-column label="期末应收" width="105" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.allNeedGet || 0, 2) }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="92" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill">
              <span class="status-dot" :class="row.enabled ? 'ok' : 'warn'" />
              {{ row.enabled ? '启用' : '停用' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="135" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-popconfirm title="确认将该客户置为失效吗？" @confirm="invalidateRow(row)">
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

    <el-dialog v-model="modalVisible" :title="form.id ? '编辑客户' : '新增客户'" width="620px">
      <el-form label-width="95px">
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0 14px;">
          <el-form-item label="名称" required><el-input v-model="form.supplier" /></el-form-item>
          <el-form-item label="联系人"><el-input v-model="form.contacts" /></el-form-item>
          <el-form-item label="手机号码"><el-input v-model="form.telephone" /></el-form-item>
          <el-form-item label="联系电话"><el-input v-model="form.phoneNum" /></el-form-item>
          <el-form-item label="电子邮箱"><el-input v-model="form.email" /></el-form-item>
          <el-form-item label="期初应收"><el-input-number v-model="form.beginNeedGet" :precision="2" :controls="false" style="width: 100%;" /></el-form-item>
          <el-form-item label="纳税人识别号"><el-input v-model="form.taxNum" /></el-form-item>
          <el-form-item label="开户行"><el-input v-model="form.bankName" /></el-form-item>
          <el-form-item label="账号"><el-input v-model="form.accountNumber" /></el-form-item>
        </div>
        <el-form-item label="地址"><el-input v-model="form.address" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.description" type="textarea" :rows="2" /></el-form-item>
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
import { erpHttp, fmtMoney } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const selectedIds = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })

const filters = reactive({ supplier: '', contacts: '', telephone: '', phonenum: '', isValid: '0' })

const modalVisible = ref(false)
const form = reactive({
  id: null,
  supplier: '',
  contacts: '',
  telephone: '',
  phoneNum: '',
  email: '',
  beginNeedGet: 0,
  taxNum: '',
  bankName: '',
  accountNumber: '',
  address: '',
  description: '',
  type: '客户'
})

function onSelectionChange(sel) {
  selectedIds.value = (sel || []).filter((x) => !isRowInvalid(x)).map((x) => x.id)
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { supplier: '', contacts: '', telephone: '', phonenum: '', isValid: '0' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const search = {
      type: '客户',
      supplier: filters.supplier || '',
      contacts: filters.contacts || '',
      telephone: filters.telephone || '',
      phonenum: filters.phonenum || ''
    }
    const res = await fetchLegacyList('supplier', {
      currentPage: pagination.page,
      pageSize: pagination.size,
      search: JSON.stringify(search)
    }, filters.isValid)
    rows.value = res?.rows || []
    pagination.total = Number(res?.total || rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载客户失败')
  } finally {
    loading.value = false
  }
}

function openModal(row) {
  Object.assign(form, {
    id: row?.id || null,
    supplier: row?.supplier || '',
    contacts: row?.contacts || '',
    telephone: row?.telephone || '',
    phoneNum: row?.phoneNum || '',
    email: row?.email || '',
    beginNeedGet: Number(row?.beginNeedGet || 0),
    taxNum: row?.taxNum || '',
    bankName: row?.bankName || '',
    accountNumber: row?.accountNumber || '',
    address: row?.address || '',
    description: row?.description || '',
    type: '客户'
  })
  modalVisible.value = true
}

async function submitForm() {
  if (!form.supplier.trim()) return ElMessage.warning('请输入客户名称')
  saving.value = true
  try {
    if (form.id) await erpHttp.put('/supplier/update', { ...form })
    else await erpHttp.post('/supplier/add', { ...form })
    ElMessage.success(form.id ? '客户已更新' : '客户已新增')
    modalVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function batchSetStatus(status) {
  try {
    await erpHttp.post('/supplier/batchSetStatus', { status, ids: selectedIds.value.join(',') })
    ElMessage.success(status ? '已启用' : '已禁用')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

async function batchInvalidate() {
  try {
    await erpHttp.delete('/supplier/deleteBatch', { params: { ids: selectedIds.value.join(',') } })
    ElMessage.success('已批量置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

async function invalidateRow(row) {
  try {
    await erpHttp.delete('/supplier/delete', { params: { id: row.id } })
    ElMessage.success('已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(loadList)
</script>
