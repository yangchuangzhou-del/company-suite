<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">合作伙伴</h2>
        <p class="page-subtitle">统一维护供应商、工厂、分销商、代理商、代工厂等合作伙伴档案与开票收款信息</p>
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
        <el-button type="primary" @click="openModal(null)">+ 新增合作伙伴</el-button>
      </div>
    </div>

    <div class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <el-select v-model="filters.partnerRole" placeholder="全部类型" clearable style="width: 130px;" @change="onSearch">
          <el-option label="全部类型" value="" />
          <el-option v-for="r in partnerRoleOptions" :key="r" :label="r" :value="r" />
        </el-select>
        <el-input v-model="filters.supplier" placeholder="合作伙伴名称" clearable style="width: 170px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.contacts" placeholder="联系人" clearable style="width: 140px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.telephone" placeholder="手机号码" clearable style="width: 145px;" @keyup.enter="onSearch" @clear="onSearch" />
        <el-input v-model="filters.phonenum" placeholder="联系电话" clearable style="width: 145px;" @keyup.enter="onSearch" @clear="onSearch" />
        <ValiditySelect v-model="filters.isValid" @change="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无合作伙伴" @selection-change="onSelectionChange">
        <el-table-column type="selection" width="42" />
        <el-table-column type="index" label="#" width="48" align="center" />
        <el-table-column label="类型" width="104" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ row.partnerRole || '供应商' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="supplier" label="名称" min-width="165" />
        <el-table-column prop="contacts" label="联系人" width="110" />
        <el-table-column prop="telephone" label="手机号码" width="128" />
        <el-table-column prop="phoneNum" label="联系电话" width="128" />
        <el-table-column prop="email" label="电子邮箱" min-width="145" show-overflow-tooltip />
        <el-table-column label="期末应付" width="115" align="right">
          <template #default="{ row }"><span class="tabular-nums">¥{{ fmtMoney(row.allNeedPay || 0, 2) }}</span></template>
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
              <el-popconfirm title="确认将该供应商置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference>
                  <el-button link type="danger">失效</el-button>
                </template>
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

    <el-dialog v-model="modalVisible" :title="form.id ? '编辑合作伙伴' : '新增合作伙伴'" width="640px">
      <el-form label-width="98px">
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0 14px;">
          <el-form-item label="类型" required>
            <el-select
              v-model="form.partnerRole"
              filterable
              allow-create
              default-first-option
              placeholder="选择或输入类型（可配置）"
              style="width: 100%;"
              @change="onPartnerRoleChange"
            >
              <el-option v-for="r in partnerRoleOptions" :key="r" :label="r" :value="r" />
            </el-select>
          </el-form-item>
          <el-form-item label="名称" required><el-input v-model="form.supplier" placeholder="输入合作伙伴名称" /></el-form-item>
          <el-form-item label="联系人"><el-input v-model="form.contacts" /></el-form-item>
          <el-form-item label="手机号码"><el-input v-model="form.telephone" /></el-form-item>
          <el-form-item label="联系电话"><el-input v-model="form.phoneNum" /></el-form-item>
          <el-form-item label="电子邮箱"><el-input v-model="form.email" /></el-form-item>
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
import { apiHttp, erpHttp, fmtMoney } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'

const DEFAULT_PARTNER_ROLES = ['供应商', '工厂', '分销商', '代理商', '代工厂']

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const selectedIds = ref([])
const partnerRoleOptions = ref([...DEFAULT_PARTNER_ROLES])
const pagination = reactive({ page: 1, size: 20, total: 0 })

const filters = reactive({ partnerRole: '', supplier: '', contacts: '', telephone: '', phonenum: '', isValid: '0' })

const modalVisible = ref(false)
const form = reactive({
  id: null,
  partnerRole: '供应商',
  supplier: '',
  contacts: '',
  telephone: '',
  phoneNum: '',
  email: '',
  taxNum: '',
  bankName: '',
  accountNumber: '',
  address: '',
  description: '',
  type: '供应商'
})

function loadPartnerRoles() {
  erpHttp.get('/platformConfig/getInfoByKey', { params: { platformKey: 'partner_role_list' } }).then((res) => {
    const val = res?.data?.platformValue
    if (val) {
      const list = String(val).split(',').map((s) => s.trim()).filter(Boolean)
      if (list.length) partnerRoleOptions.value = Array.from(new Set([...DEFAULT_PARTNER_ROLES, ...list]))
    }
  }).catch(() => {})
}

function onPartnerRoleChange(val) {
  const v = String(val || '').trim()
  if (!v || partnerRoleOptions.value.includes(v)) return
  partnerRoleOptions.value = [...partnerRoleOptions.value, v]
  erpHttp.post('/platformConfig/updatePlatformConfigByKey', {
    platformKey: 'partner_role_list',
    platformValue: partnerRoleOptions.value.join(',')
  }).catch(() => {})
}

function onSelectionChange(sel) {
  selectedIds.value = (sel || []).filter((x) => !isRowInvalid(x)).map((x) => x.id)
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { partnerRole: '', supplier: '', contacts: '', telephone: '', phonenum: '', isValid: '0' })
  onSearch()
}

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/partners', {
      params: {
        partner_role: filters.partnerRole || '',
        q: filters.supplier || '',
        contacts: filters.contacts || '',
        telephone: filters.telephone || '',
        phonenum: filters.phonenum || '',
        is_valid: filters.isValid,
        page: pagination.page,
        page_size: pagination.size
      }
    })
    rows.value = res?.items || []
    pagination.total = Number(res?.total || rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载合作伙伴失败')
  } finally {
    loading.value = false
  }
}

function openModal(row) {
  Object.assign(form, {
    id: row?.id || null,
    partnerRole: row?.partnerRole || '供应商',
    supplier: row?.supplier || '',
    contacts: row?.contacts || '',
    telephone: row?.telephone || '',
    phoneNum: row?.phoneNum || '',
    email: row?.email || '',
    taxNum: row?.taxNum || '',
    bankName: row?.bankName || '',
    accountNumber: row?.accountNumber || '',
    address: row?.address || '',
    description: row?.description || '',
    type: '供应商'
  })
  modalVisible.value = true
}

async function submitForm() {
  if (!String(form.partnerRole || '').trim()) return ElMessage.warning('请选择合作伙伴类型')
  if (!form.supplier.trim()) return ElMessage.warning('请输入合作伙伴名称')
  saving.value = true
  try {
    if (form.id) await apiHttp.put(`/erp-v2/partners/${form.id}`, { ...form })
    else await apiHttp.post('/erp-v2/partners', { ...form })
    ElMessage.success(form.id ? '合作伙伴已更新' : '合作伙伴已新增')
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
    await apiHttp.post('/erp-v2/partners/batch-status', { status, ids: selectedIds.value.join(',') })
    ElMessage.success(status ? '已启用' : '已禁用')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

async function batchInvalidate() {
  try {
    await apiHttp.delete('/erp-v2/partners', { params: { ids: selectedIds.value.join(',') } })
    ElMessage.success('已批量置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

async function invalidateRow(row) {
  try {
    await apiHttp.delete('/erp-v2/partners', { params: { ids: String(row.id) } })
    ElMessage.success('已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

onMounted(() => {
  loadPartnerRoles()
  loadList()
})
</script>
