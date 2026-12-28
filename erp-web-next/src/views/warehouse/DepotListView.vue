<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">仓库列表</h2>
        <p class="page-subtitle">统一管理本厂原料仓、成品仓与平台托管仓</p>
      </div>
      <el-button @click="loadList">刷新</el-button>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无仓库">
        <el-table-column prop="name" label="仓库名称" min-width="160">
          <template #default="{ row }"><span style="font-weight: 600;">{{ row.name }}</span></template>
        </el-table-column>
        <el-table-column label="仓库分类" width="120" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ depotTypeLabel(row.depotType) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="address" label="仓库地址" min-width="200" show-overflow-tooltip />
        <el-table-column prop="principalName" label="负责人" width="110" />
        <el-table-column label="默认" width="80" align="center">
          <template #default="{ row }">{{ row.isDefault ? '默认' : '-' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="row.enabled ? 'ok' : 'info'" />
              {{ row.enabled ? '启用' : '停用' }}
            </span>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp } from '@/api/http'

const loading = ref(false)
const rows = ref([])

function depotTypeLabel(t) {
  return { RAW: '原料仓', FINISHED: '成品仓', PLATFORM: '平台仓', GENERAL: '通用仓' }[t || 'GENERAL'] || t
}

async function loadList() {
  loading.value = true
  try {
    const res = await erpHttp.get('/depot/list', { params: { currentPage: 1, pageSize: 50, search: JSON.stringify({}) } })
    rows.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载仓库失败')
  } finally {
    loading.value = false
  }
}

onMounted(loadList)
</script>
