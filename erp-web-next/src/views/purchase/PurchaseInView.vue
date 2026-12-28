<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">采购入库</h2>
        <p class="page-subtitle">审核状态前置筛选；已审核单据自动锁定复选框，批量审核入库绝不覆盖历史数据</p>
      </div>
      <div class="filter-right">
        <el-input v-model="filters.number" placeholder="入库单号" clearable style="width: 165px;" @keyup.enter="loadList" @clear="loadList" />
        <el-select v-model="filters.status" placeholder="审核状态" clearable style="width: 120px;" @change="loadList">
          <el-option label="全部状态" value="" />
          <el-option label="未审核" value="0" />
          <el-option label="已审核" value="1" />
          <el-option label="审核不通过" value="4" />
        </el-select>
        <el-input v-model="filters.linkNumber" placeholder="采购单号" clearable style="width: 165px;" @keyup.enter="loadList" @clear="loadList" />
        <el-button @click="loadList">查询</el-button>
        <el-button type="primary" :disabled="selectedUnaudit.length === 0" @click="openBatchAudit">
          批量审核入库{{ selectedUnaudit.length ? ` (${selectedUnaudit.length})` : '' }}
        </el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table
        :data="rows"
        v-loading="loading"
        empty-text="暂无采购入库单"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="44" :selectable="isRowSelectable" />
        <el-table-column label="入库 / 采购单号" min-width="185">
          <template #default="{ row }">
            <div class="mono-code" style="font-weight: 600;">{{ row.number }}</div>
            <div v-if="row.linkNumber" style="font-size: 11px; color: #71717a;">采购：{{ row.linkNumber }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="organName" label="供应商" min-width="120" show-overflow-tooltip />
        <el-table-column prop="materialsList" label="商品信息" min-width="210" show-overflow-tooltip />
        <el-table-column label="金额" width="105" align="right">
          <template #default="{ row }">¥{{ fmtMoney(Math.abs(Number(row.totalPrice || 0)), 2) }}</template>
        </el-table-column>
        <el-table-column label="审核状态" width="98" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="String(row.status) === '1' ? 'ok' : String(row.status) === '4' ? 'danger' : 'warn'" />
              {{ { '0': '未审核', '1': '已审核', '4': '不通过' }[String(row.status)] || row.status }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="operTimeStr" label="单据日期" width="155" />
        <el-table-column label="操作" width="90" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDetail(row)">查看</el-button>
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

    <!-- 批量审核入库弹窗 -->
    <el-dialog v-model="batchVisible" :title="`批量审核入库 — 共 ${selectedUnaudit.length} 条未审核单据`" width="460px">
      <el-form label-width="96px">
        <el-form-item label="审核结果">
          <el-radio-group v-model="batchForm.status">
            <el-radio-button value="1">审核通过</el-radio-button>
            <el-radio-button value="4">审核不通过</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="batchForm.status === '1'" label="入库仓库">
          <el-select v-model="batchForm.depotId" placeholder="请选择入库仓库" style="width: 100%;">
            <el-option v-for="d in depotList" :key="d.id" :label="d.depotName || d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="batchForm.status === '1'" label="收货方式">
          <el-radio-group v-model="batchForm.deliveryMethod">
            <el-radio-button value="EXPRESS">快递物流</el-radio-button>
            <el-radio-button value="SELF_DELIVERY">供应商送货上门</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="batchForm.status === '1' && batchForm.deliveryMethod === 'EXPRESS'" label="实收快递单号">
          <el-input v-model="batchForm.actualTrackingNo" placeholder="选填" />
        </el-form-item>
        <el-form-item v-if="batchForm.status === '4'" label="不通过原因">
          <el-input v-model="batchForm.auditRemark" type="textarea" :rows="3" placeholder="请填写不通过原因（必填）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="batchVisible = false">取消</el-button>
        <el-button type="primary" :loading="batchSaving" @click="submitBatchAudit">确认提交</el-button>
      </template>
    </el-dialog>

    <!-- 入库单详情抽屉 -->
    <el-drawer v-model="detailVisible" :title="detailHead ? `采购入库 — ${detailHead.number}` : '单据详情'" size="60%">
      <div v-loading="detailLoading">
        <template v-if="detailHead">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 14px;">
            <el-descriptions-item label="入库单号">{{ detailHead.number }}</el-descriptions-item>
            <el-descriptions-item label="关联采购单">{{ detailHead.linkNumber || '-' }}</el-descriptions-item>
            <el-descriptions-item label="供应商">{{ detailHead.organName || '-' }}</el-descriptions-item>
            <el-descriptions-item label="审核状态">{{ String(detailHead.status) === '1' ? '已审核' : '未审核' }}</el-descriptions-item>
          </el-descriptions>
          <el-table :data="detailItems" size="small">
            <el-table-column prop="depotName" label="仓库" width="110" />
            <el-table-column prop="name" label="物料名称" min-width="140" />
            <el-table-column prop="standard" label="规格" min-width="120" />
            <el-table-column prop="operNumber" label="数量" width="80" align="right" />
            <el-table-column label="单价" width="95" align="right">
              <template #default="{ row }">¥{{ fmtMoney(row.unitPrice, 4) }}</template>
            </el-table-column>
            <el-table-column label="金额" width="100" align="right">
              <template #default="{ row }">¥{{ fmtMoney(row.allPrice, 2) }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp, fmtMoney } from '@/api/http'

const loading = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const selectedUnaudit = ref([])
const depotList = ref([])

const filters = reactive({ number: '', status: '', linkNumber: '' })

const batchVisible = ref(false)
const batchSaving = ref(false)
const batchForm = reactive({ status: '1', depotId: undefined, deliveryMethod: 'EXPRESS', actualTrackingNo: '', auditRemark: '' })

const detailVisible = ref(false)
const detailLoading = ref(false)
const detailHead = ref(null)
const detailItems = ref([])

function isRowSelectable(row) {
  return row && String(row.status) === '0' && row.deleteFlag !== '1'
}

function onSelectionChange(sel) {
  selectedUnaudit.value = (sel || []).filter(isRowSelectable)
}

async function loadDepots() {
  try {
    const res = await erpHttp.get('/depot/findDepotByCurrentUser')
    depotList.value = (res?.data || []).filter((d) => (d.depotType || 'GENERAL') !== 'PLATFORM')
  } catch {
    depotList.value = []
  }
}

async function loadList() {
  loading.value = true
  try {
    const search = JSON.stringify({
      type: '入库',
      subType: '采购',
      number: filters.number || undefined,
      status: filters.status || undefined,
      linkNumber: filters.linkNumber || undefined
    })
    const res = await erpHttp.get('/depotHead/list', {
      params: { currentPage: page.value, pageSize, search }
    })
    rows.value = res?.data?.rows || []
    total.value = Number(res?.data?.total || 0)
  } catch (e) {
    ElMessage.error(e.message || '加载采购入库单失败')
  } finally {
    loading.value = false
  }
}

function openBatchAudit() {
  batchForm.status = '1'
  batchForm.depotId = depotList.value[0]?.id
  batchForm.deliveryMethod = 'EXPRESS'
  batchForm.actualTrackingNo = ''
  batchForm.auditRemark = ''
  batchVisible.value = true
}

async function submitBatchAudit() {
  const ids = selectedUnaudit.value.map((r) => r.id).join(',')
  if (!ids) return
  if (batchForm.status === '1' && !batchForm.depotId) return ElMessage.warning('请选择入库仓库')
  if (batchForm.status === '4' && !batchForm.auditRemark.trim()) return ElMessage.warning('请填写不通过原因')
  batchSaving.value = true
  try {
    const res = await erpHttp.post('/depotHead/batchSetStatus', {
      status: batchForm.status,
      ids,
      depotId: batchForm.status === '1' ? batchForm.depotId : undefined,
      deliveryMethod: batchForm.status === '1' ? batchForm.deliveryMethod : undefined,
      actualTrackingNo: batchForm.status === '1' && batchForm.deliveryMethod === 'EXPRESS' ? batchForm.actualTrackingNo.trim() : '',
      auditRemark: batchForm.status === '4' ? batchForm.auditRemark.trim() : ''
    })
    if (res?.code === 200) {
      ElMessage.success(`已批量处理 ${selectedUnaudit.value.length} 条未审核单据`)
      batchVisible.value = false
      await loadList()
    } else {
      ElMessage.warning(res?.data?.message || '批量审核失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '批量审核异常')
  } finally {
    batchSaving.value = false
  }
}

async function openDetail(row) {
  detailHead.value = row
  detailVisible.value = true
  detailLoading.value = true
  try {
    const res = await erpHttp.get('/depotItem/getDetailList', { params: { headerId: row.id, mpList: '' } })
    detailItems.value = res?.data?.rows || []
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    detailLoading.value = false
  }
}

onMounted(() => {
  loadDepots()
  loadList()
})
</script>
