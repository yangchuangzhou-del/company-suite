<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">商品列表</h2>
        <p class="page-subtitle">统一管理成品与原材料档案、条码、规格型号与实时库存</p>
      </div>
      <div class="filter-right">
        <el-input v-model="materialParam" placeholder="搜索条码 / 名称 / 规格" clearable style="width: 220px;" @keyup.enter="loadList" @clear="loadList" />
        <el-select v-model="materialType" placeholder="商品类型" clearable style="width: 120px;" @change="loadList">
          <el-option label="全部类型" value="" />
          <el-option label="成品" value="PRODUCT" />
          <el-option label="原材料" value="MATERIAL" />
        </el-select>
        <el-button @click="loadList">查询</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="rows" v-loading="loading" empty-text="暂无商品数据">
        <el-table-column prop="id" label="ID" width="68" align="right" />
        <el-table-column prop="mBarCode" label="条码" width="145">
          <template #default="{ row }"><span class="mono-code">{{ row.mBarCode || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="商品名称" min-width="160" show-overflow-tooltip>
          <template #default="{ row }"><span style="font-weight: 500;">{{ row.name }}</span></template>
        </el-table-column>
        <el-table-column prop="standard" label="规格" min-width="140" show-overflow-tooltip />
        <el-table-column label="类型" width="84" align="center">
          <template #default="{ row }">
            <span class="mono-tag">{{ row.materialType === 'PRODUCT' ? '成品' : '原料' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="unit" label="单位" width="64" align="center" />
        <el-table-column label="库存" width="85" align="right">
          <template #default="{ row }"><b>{{ fmtNum(row.stock) }}</b></template>
        </el-table-column>
        <el-table-column label="采购价" width="98" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.purchaseDecimal, 4) }}</template>
        </el-table-column>
        <el-table-column label="销售价" width="98" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.wholesaleDecimal || row.commodityDecimal, 2) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="86" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="row.enabled ? 'ok' : 'info'" />
              {{ row.enabled ? '启用' : '停用' }}
            </span>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        background
        layout="total, prev, pager, next"
        :total="total"
        :page-size="pageSize"
        v-model:current-page="page"
        @current-change="loadList"
      />
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney, fmtNum } from '@/api/http'

const loading = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const materialParam = ref('')
const materialType = ref('')

async function loadList() {
  loading.value = true
  try {
    const res = await erpHttp.get('/material/list', {
      params: {
        currentPage: page.value,
        pageSize,
        search: JSON.stringify({
          materialParam: materialParam.value || undefined,
          materialType: materialType.value || undefined
        })
      }
    })
    rows.value = res?.data?.rows || []
    total.value = Number(res?.data?.total || 0)
  } catch (e) {
    ElMessage.error(e.message || '加载商品列表失败')
  } finally {
    loading.value = false
  }
}

onMounted(loadList)
</script>
