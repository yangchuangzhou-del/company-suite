<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">BOM 表清单</h2>
        <p class="page-subtitle">统一维护产品配方、单套物料成本与标准出厂价</p>
      </div>
      <div class="filter-right">
        <el-input
          v-model="keyword"
          placeholder="搜索 BOM 名称 / 编码"
          clearable
          style="width: 240px;"
          @keyup.enter="loadList"
          @clear="loadList"
        />
        <el-button @click="loadList">刷新</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="filteredList" v-loading="loading" empty-text="暂无 BOM 清单" @row-click="(r) => openDetail(r.id)">
        <el-table-column prop="bom_name" label="BOM 名称" min-width="180">
          <template #default="{ row }">
            <span style="font-weight: 600;">{{ row.bom_name }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="material_bar_code" label="关联成品条码" width="150">
          <template #default="{ row }">
            <span class="mono-code">{{ row.material_bar_code || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="item_count" label="物料项数" width="90" align="right" />
        <el-table-column label="单套 BOM 成本" width="135" align="right">
          <template #default="{ row }">¥{{ fmtMoney(row.total_cost, 4) }}</template>
        </el-table-column>
        <el-table-column label="核定出厂价" width="135" align="right">
          <template #default="{ row }">
            <span style="font-weight: 600;">¥{{ fmtMoney(row.factory_cost, 4) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="update_time" label="更新时间" width="165" />
        <el-table-column label="操作" width="110" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click.stop="openDetail(row.id)">查看明细</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="drawerVisible" :title="activeBom ? `BOM 明细 — ${activeBom.bom_name}` : 'BOM 明细'" size="72%">
      <div v-loading="detailLoading">
        <template v-if="activeBom">
          <el-descriptions :column="4" border size="small" style="margin-bottom: 16px;">
            <el-descriptions-item label="BOM 名称">{{ activeBom.bom_name }}</el-descriptions-item>
            <el-descriptions-item label="物料项数">{{ (activeBom.items || []).length }}</el-descriptions-item>
            <el-descriptions-item label="单套成本">¥{{ fmtMoney(activeBom.total_cost, 4) }}</el-descriptions-item>
            <el-descriptions-item label="核定出厂价">¥{{ fmtMoney(activeBom.factory_cost, 4) }}</el-descriptions-item>
          </el-descriptions>

          <el-table :data="activeBom.items || []" size="small" max-height="540">
            <el-table-column type="index" label="#" width="46" align="center" />
            <el-table-column prop="part_name" label="物料名称" min-width="130" show-overflow-tooltip />
            <el-table-column prop="spec" label="规格型号" min-width="150" show-overflow-tooltip />
            <el-table-column prop="designator" label="位号" width="95" show-overflow-tooltip />
            <el-table-column label="最小包装" width="105" align="center">
              <template #default="{ row }">
                <span v-if="Number(row.pack_qty || 1) > 1" class="mono-tag">
                  {{ Number(row.pack_qty) }}/{{ row.pack_unit || '盘' }}
                </span>
                <span v-else style="color: #a1a1aa;">1/{{ row.unit || 'PCS' }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="unit_qty" label="单套用量" width="82" align="right" />
            <el-table-column prop="loss_rate" label="损耗%" width="72" align="right" />
            <el-table-column label="全厂库存" width="90" align="right">
              <template #default="{ row }">{{ fmtNum(row.live_stock) }}</template>
            </el-table-column>
            <el-table-column label="单价 (¥)" width="105" align="right">
              <template #default="{ row }">¥{{ fmtMoney(row.unit_price, 6) }}</template>
            </el-table-column>
            <el-table-column prop="source_channel" label="供应商" width="110" show-overflow-tooltip />
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp, fmtMoney, fmtNum } from '@/api/http'

const loading = ref(false)
const list = ref([])
const keyword = ref('')

const drawerVisible = ref(false)
const detailLoading = ref(false)
const activeBom = ref(null)

const filteredList = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return list.value
  return list.value.filter(
    (x) =>
      String(x.bom_name || '').toLowerCase().includes(q) ||
      String(x.material_bar_code || '').toLowerCase().includes(q)
  )
})

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-bom')
    list.value = res?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载 BOM 失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(id) {
  drawerVisible.value = true
  detailLoading.value = true
  try {
    activeBom.value = await apiHttp.get(`/erp-bom/${id}`)
  } catch (e) {
    ElMessage.error(e.message || '加载 BOM 详情失败')
  } finally {
    detailLoading.value = false
  }
}

onMounted(loadList)
</script>
