<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">供应商管理</h2>
        <p class="page-subtitle">维护原材料与委外加工供应商档案</p>
      </div>
      <div class="filter-right">
        <el-input v-model="keyword" placeholder="搜索供应商名称" clearable style="width: 210px;" @keyup.enter="loadList" @clear="loadList" />
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openEdit(null)">新增供应商</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无供应商">
        <el-table-column prop="supplier" label="供应商名称" min-width="180">
          <template #default="{ row }"><span style="font-weight: 500;">{{ row.supplier }}</span></template>
        </el-table-column>
        <el-table-column prop="contacts" label="联系人" width="120" />
        <el-table-column prop="telephone" label="联系电话" width="140" />
        <el-table-column prop="address" label="地址" min-width="180" show-overflow-tooltip />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'info'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openEdit(row)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="dialogVisible" :title="form.id ? '编辑供应商' : '新增供应商'" width="460px">
      <el-form label-width="90px">
        <el-form-item label="名称 *"><el-input v-model="form.supplier" placeholder="供应商全称" /></el-form-item>
        <el-form-item label="联系人"><el-input v-model="form.contacts" placeholder="联系人姓名" /></el-form-item>
        <el-form-item label="联系电话"><el-input v-model="form.telephone" placeholder="手机号或座机" /></el-form-item>
        <el-form-item label="联系地址"><el-input v-model="form.address" placeholder="选填" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.description" type="textarea" :rows="2" placeholder="选填" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveForm">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp } from '@/api/http'

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const keyword = ref('')
const dialogVisible = ref(false)
const form = reactive({ id: null, supplier: '', contacts: '', telephone: '', address: '', description: '' })

async function loadList() {
  loading.value = true
  try {
    const res = await erpHttp.get('/supplier/list', {
      params: { currentPage: 1, pageSize: 50, search: JSON.stringify({ type: '供应商', supplier: keyword.value || '' }) }
    })
    rows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载供应商失败')
  } finally {
    loading.value = false
  }
}

function openEdit(row) {
  form.id = row?.id || null
  form.supplier = row?.supplier || ''
  form.contacts = row?.contacts || ''
  form.telephone = row?.telephone || ''
  form.address = row?.address || ''
  form.description = row?.description || ''
  dialogVisible.value = true
}

async function saveForm() {
  if (!form.supplier.trim()) return ElMessage.warning('请填写供应商名称')
  saving.value = true
  try {
    const payload = { ...form, type: '供应商' }
    const res = form.id ? await erpHttp.put('/supplier/update', payload) : await erpHttp.post('/supplier/add', payload)
    if (res?.code === 200) {
      ElMessage.success(form.id ? '已更新供应商' : '已新增供应商')
      dialogVisible.value = false
      await loadList()
    } else {
      ElMessage.warning(res?.data?.message || '保存失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '保存异常')
  } finally {
    saving.value = false
  }
}

onMounted(loadList)
</script>
