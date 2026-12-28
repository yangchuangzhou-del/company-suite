<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">质检管理</h2>
        <p class="page-subtitle">IQC 来料检验与 FQC 成品检验判定工作台</p>
      </div>
      <div class="filter-right">
        <el-select v-model="qcType" placeholder="全部类型" clearable style="width: 120px;" @change="loadList">
          <el-option label="全部类型" value="" />
          <el-option label="IQC 来料检" value="IQC" />
          <el-option label="FQC 成品检" value="FQC" />
        </el-select>
        <el-button @click="loadList">刷新</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="list" v-loading="loading" empty-text="暂无质检任务">
        <el-table-column prop="qc_no" label="质检单号" width="170">
          <template #default="{ row }"><span class="mono-code">{{ row.qc_no }}</span></template>
        </el-table-column>
        <el-table-column prop="qc_type" label="类型" width="85" align="center">
          <template #default="{ row }"><span class="mono-tag">{{ row.qc_type }}</span></template>
        </el-table-column>
        <el-table-column prop="source_bill_no" label="来源单号" width="165">
          <template #default="{ row }"><span class="mono-code">{{ row.source_bill_no || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="material_name" label="物料 / 成品" min-width="160" show-overflow-tooltip />
        <el-table-column prop="inspect_qty" label="送检数量" width="90" align="right" />
        <el-table-column label="合格 / 不良" width="110" align="right">
          <template #default="{ row }">{{ row.pass_qty || 0 }} / {{ row.fail_qty || 0 }}</template>
        </el-table-column>
        <el-table-column label="状态" width="95" align="center">
          <template #default="{ row }">
            <span class="status-pill">
              <span class="status-dot" :class="row.status === 'PASSED' ? 'ok' : row.status === 'FAILED' ? 'danger' : 'warn'" />
              {{ { PENDING: '待检验', PASSED: '已合格', FAILED: '不合格' }[row.status] || row.status }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="create_time" label="创建时间" width="152" />
        <el-table-column label="操作" width="95" align="center" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.status === 'PENDING'" link @click="openJudge(row)">质检判定</el-button>
            <span v-else style="color: #a1a1aa; font-size: 12px;">已完结</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="judgeVisible" :title="activeRow ? `质检判定 — ${activeRow.qc_no}` : '质检判定'" width="440px">
      <el-form label-width="95px">
        <el-form-item label="送检数量">
          <b>{{ activeRow?.inspect_qty || 0 }}</b>
        </el-form-item>
        <el-form-item label="合格数量">
          <el-input-number v-model="judgeForm.pass_qty" :min="0" :max="Number(activeRow?.inspect_qty || 0)" :precision="0" style="width: 100%;" @change="syncFailQty" />
        </el-form-item>
        <el-form-item label="不良数量">
          <el-input-number v-model="judgeForm.fail_qty" :min="0" :max="Number(activeRow?.inspect_qty || 0)" :precision="0" style="width: 100%;" />
        </el-form-item>
        <el-form-item label="判定备注">
          <el-input v-model="judgeForm.remark" type="textarea" :rows="2" placeholder="选填：不良原因或检验说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="judgeVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitJudge">提交判定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { apiHttp } from '@/api/http'

const loading = ref(false)
const saving = ref(false)
const list = ref([])
const qcType = ref('')
const judgeVisible = ref(false)
const activeRow = ref(null)
const judgeForm = reactive({ pass_qty: 0, fail_qty: 0, remark: '' })

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-v2/quality-inspections', { params: { qc_type: qcType.value || '' } })
    list.value = res?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载质检单失败')
  } finally {
    loading.value = false
  }
}

function openJudge(row) {
  activeRow.value = row
  judgeForm.pass_qty = Math.round(Number(row.inspect_qty || 0))
  judgeForm.fail_qty = 0
  judgeForm.remark = ''
  judgeVisible.value = true
}

function syncFailQty() {
  const total = Math.round(Number(activeRow.value?.inspect_qty || 0))
  judgeForm.fail_qty = Math.max(0, total - Number(judgeForm.pass_qty || 0))
}

async function submitJudge() {
  if (!activeRow.value) return
  saving.value = true
  try {
    await apiHttp.post(`/erp-v2/quality-inspections/${activeRow.value.id}/judge`, {
      pass_qty: judgeForm.pass_qty,
      fail_qty: judgeForm.fail_qty,
      remark: judgeForm.remark
    })
    ElMessage.success('质检判定已提交')
    judgeVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '判定失败')
  } finally {
    saving.value = false
  }
}

onMounted(loadList)
</script>
