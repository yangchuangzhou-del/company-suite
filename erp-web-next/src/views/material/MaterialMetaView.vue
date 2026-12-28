<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ meta.title }}</h2>
        <p class="page-subtitle">{{ meta.subtitle }}</p>
      </div>
      <el-button @click="loadList">刷新</el-button>
    </div>

    <div class="surface-card">
      <el-table
        v-if="mode === 'CATEGORY'"
        :data="rows"
        row-key="id"
        default-expand-all
        v-loading="loading"
        empty-text="暂无商品类别"
      >
        <el-table-column prop="title" label="类别名称" min-width="220" />
        <el-table-column prop="serialNo" label="编号" width="140">
          <template #default="{ row }"><span class="mono-code">{{ row.serialNo || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="sort" label="排序" width="90" align="right" />
        <el-table-column prop="remark" label="备注" min-width="180" show-overflow-tooltip />
      </el-table>

      <el-table v-else-if="mode === 'UNIT'" :data="rows" v-loading="loading" empty-text="暂无计量单位">
        <el-table-column prop="name" label="单位名称" min-width="180">
          <template #default="{ row }"><span style="font-weight: 500;">{{ row.name }}</span></template>
        </el-table-column>
        <el-table-column prop="basicUnit" label="基本单位" width="120" />
        <el-table-column prop="otherUnit" label="副单位" width="120" />
        <el-table-column prop="ratio" label="换算比例" width="100" align="right" />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'info'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
      </el-table>

      <el-table v-else :data="rows" v-loading="loading" empty-text="暂无规格属性">
        <el-table-column prop="attributeName" label="属性名称" width="180">
          <template #default="{ row }"><span style="font-weight: 500;">{{ row.attributeName }}</span></template>
        </el-table-column>
        <el-table-column prop="attributeValue" label="属性值列表" min-width="320" show-overflow-tooltip />
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp } from '@/api/http'

const props = defineProps({ mode: { type: String, required: true } })

const META = {
  CATEGORY: { title: '商品类别', subtitle: '维护商品与物料多级分类树' },
  UNIT: { title: '计量单位', subtitle: '维护基本单位与多单位换算关系' },
  ATTRIBUTE: { title: '商品规格属性', subtitle: '维护多 SKU 商品的颜色、尺码与型号属性' }
}

const meta = computed(() => META[props.mode] || META.CATEGORY)
const loading = ref(false)
const rows = ref([])

async function loadList() {
  loading.value = true
  try {
    if (props.mode === 'CATEGORY') {
      const res = await erpHttp.get('/materialCategory/getMaterialCategoryTree', { params: { id: '' } })
      rows.value = Array.isArray(res) ? res : (res?.data || [])
    } else if (props.mode === 'UNIT') {
      const res = await erpHttp.get('/unit/list', { params: { currentPage: 1, pageSize: 50, search: '{}' } })
      rows.value = res?.data?.rows || []
    } else {
      const res = await erpHttp.get('/materialAttribute/list', { params: { currentPage: 1, pageSize: 50, search: '{}' } })
      rows.value = res?.data?.rows || []
    }
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

watch(() => props.mode, loadList)
onMounted(loadList)
</script>
