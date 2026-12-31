<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">BOM 表清单</h2>
        <p class="page-subtitle">统一维护产品工艺配方、通用物料与本品专属成本及多格式工程附件（不强绑定商品，由委外单指定产出目标）</p>
      </div>
      <div class="filter-right">
        <el-input
          v-model="keyword"
          placeholder="搜索 BOM 名称 / 编码"
          clearable
          style="width: 210px;"
          @keyup.enter="loadList"
          @clear="loadList"
        />
        <ValiditySelect v-model="validity" @change="loadList" />
        <el-button @click="downloadTemplate">下载模板</el-button>
        <el-button @click="loadList">刷新</el-button>
        <el-button type="primary" @click="openEditor(null)">新增 / 导入 BOM</el-button>
      </div>
    </div>

    <div class="surface-card">
      <el-table :data="filteredList" v-loading="loading" empty-text="暂无 BOM 清单" @row-click="(r) => openDetail(r.id)">
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="bom_name" label="BOM 名称" min-width="200">
          <template #default="{ row }">
            <span style="font-weight: 600;">{{ row.bom_name }}</span>
            <span v-if="isRowInvalid(row)" class="status-pill" style="margin-left: 8px;"><span class="status-dot danger" />已失效</span>
          </template>
        </el-table-column>
        <el-table-column label="费用构成 (单套)" min-width="180">
          <template #default="{ row }">
            <div style="display: flex; gap: 4px; flex-wrap: wrap;">
              <span v-for="c in (row.category_breakdown || [])" :key="c.category" class="mono-tag">
                {{ c.category }} ¥{{ fmtMoney(c.cost, 2) }} ({{ c.pct }}%)
              </span>
              <span v-if="!(row.category_breakdown || []).length" style="color: #a1a1aa;">-</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="item_count" label="物料项数" width="85" align="right" />
        <el-table-column label="单套 BOM 成本" width="140" align="right">
          <template #default="{ row }">
            <div class="tabular-nums" style="font-weight: 600;">¥{{ fmtMoney(row.total_cost, 4) }}</div>
            <div v-if="Number(row.unresolved_count || 0) > 0" style="font-size: 11px; color: #be123c;">缺单价 {{ row.unresolved_count }} 项</div>
          </template>
        </el-table-column>
        <el-table-column prop="update_time" label="更新时间" width="155" />
        <el-table-column label="操作" width="275" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click.stop="openDetail(row.id, 'items')">查看</el-button>
            <el-button v-if="!isRowInvalid(row)" link @click.stop="openEditor(row.id)">编辑</el-button>
            <el-button v-if="!isRowInvalid(row)" link @click.stop="cloneBom(row.id)">复制</el-button>
            <el-button link @click.stop="openDetail(row.id, 'attachments')">附件</el-button>
            <el-popconfirm v-if="!isRowInvalid(row)" title="确认将该 BOM 清单置为失效吗？" @confirm="invalidateBom(row.id)">
              <template #reference>
                <el-button link type="danger" @click.stop>失效</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 新增 / 导入 / 编辑 BOM 抽屉 -->
    <el-drawer v-model="editorVisible" :title="editorForm.id ? `编辑 BOM — ${editorForm.bom_name}` : '新增 / Excel 导入 BOM'" size="84%">
      <div v-loading="editorLoading">
        <div class="editor-top">
          <div class="field">
            <label>BOM 名称 *</label>
            <el-input v-model="editorForm.bom_name" placeholder="如：3.0 6in1 主板 BOM" style="width: 260px;" />
          </div>
          <div class="field">
            <label>Excel 导入解析</label>
            <div style="display: flex; gap: 8px;">
              <input ref="bomFileRef" type="file" accept=".xlsx,.xls,.csv" style="display: none;" @change="onBomExcelSelected" />
              <el-button :loading="importingExcel" @click="triggerBomExcel">选择 Excel / CSV 导入</el-button>
            </div>
          </div>
        </div>

        <!-- 列表 1：通用物料 -->
        <div class="scope-section-head">
          <div class="scope-section-title">
            <span class="mono-tag">通用物料</span>
            <span>共 <b>{{ sharedEditorItems.length }}</b> 项 · 单套小计 <b class="tabular-nums">¥{{ fmtMoney(sharedEditorCost, 4) }}</b></span>
          </div>
          <el-button size="small" @click="addEditorRow('SHARED')">+ 添加通用物料</el-button>
        </div>
        <el-table :data="sharedEditorItems" size="small" max-height="260" empty-text="暂无通用物料" style="margin-bottom: 16px;">
          <el-table-column type="index" label="#" width="42" align="center" />
          <el-table-column label="类型" width="84" align="center">
            <template #default><span class="mono-tag">通用物料</span></template>
          </el-table-column>
          <el-table-column label="名称" min-width="115">
            <template #default="{ row }"><el-input v-model="row.part_name" size="small" placeholder="如 电阻" /></template>
          </el-table-column>
          <el-table-column label="规格型号 *" min-width="145">
            <template #default="{ row }"><el-input v-model="row.spec" size="small" placeholder="如 10K 5% R0402" /></template>
          </el-table-column>
          <el-table-column label="位号" width="90">
            <template #default="{ row }"><el-input v-model="row.designator" size="small" placeholder="R1,R2" /></template>
          </el-table-column>
          <el-table-column label="单位" width="66">
            <template #default="{ row }"><el-input v-model="row.unit" size="small" /></template>
          </el-table-column>
          <el-table-column label="单套用量" width="84">
            <template #default="{ row }"><el-input-number v-model="row.unit_qty" :min="0.0001" :controls="false" size="small" style="width: 100%;" /></template>
          </el-table-column>
          <el-table-column label="损耗%" width="72">
            <template #default="{ row }"><el-input-number v-model="row.loss_rate" :min="0" :max="100" :controls="false" size="small" style="width: 100%;" /></template>
          </el-table-column>
          <el-table-column label="单价(¥)" width="96">
            <template #default="{ row }"><el-input-number v-model="row.unit_price" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" /></template>
          </el-table-column>
          <el-table-column label="供应商" width="145">
            <template #default="{ row }">
              <el-select v-model="row.source_channel" size="small" filterable allow-create default-first-option clearable placeholder="选择或输入供应商" style="width: 100%;">
                <el-option v-for="s in supplierOptions" :key="s.id" :label="s.supplier" :value="s.supplier" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="118" align="center" fixed="right">
            <template #default="{ row }">
              <el-button link size="small" @click="toggleEditorItemScope(row)">转本品专属</el-button>
              <el-button link type="danger" size="small" @click="removeEditorItem(row)">删</el-button>
            </template>
          </el-table-column>
        </el-table>

        <!-- 列表 2：本品专属 -->
        <div class="scope-section-head">
          <div class="scope-section-title">
            <span class="mono-tag">本品专属</span>
            <span>共 <b>{{ exclusiveEditorItems.length }}</b> 项 · 单套小计 <b class="tabular-nums">¥{{ fmtMoney(exclusiveEditorCost, 4) }}</b></span>
          </div>
          <el-button size="small" @click="addEditorRow('EXCLUSIVE')">+ 添加本品专属</el-button>
        </div>
        <el-table :data="exclusiveEditorItems" size="small" max-height="260" empty-text="暂无本品专属物料（可在上方列表点击「转本品专属」一键移入）">
          <el-table-column type="index" label="#" width="42" align="center" />
          <el-table-column label="类型" width="84" align="center">
            <template #default><span class="mono-tag">本品专属</span></template>
          </el-table-column>
          <el-table-column label="名称" min-width="115">
            <template #default="{ row }"><el-input v-model="row.part_name" size="small" placeholder="如 PCB / 外壳" /></template>
          </el-table-column>
          <el-table-column label="规格型号 *" min-width="145">
            <template #default="{ row }"><el-input v-model="row.spec" size="small" placeholder="如 专属规格型号" /></template>
          </el-table-column>
          <el-table-column label="位号" width="90">
            <template #default="{ row }"><el-input v-model="row.designator" size="small" placeholder="选填" /></template>
          </el-table-column>
          <el-table-column label="单位" width="66">
            <template #default="{ row }"><el-input v-model="row.unit" size="small" /></template>
          </el-table-column>
          <el-table-column label="单套用量" width="84">
            <template #default="{ row }"><el-input-number v-model="row.unit_qty" :min="0.0001" :controls="false" size="small" style="width: 100%;" /></template>
          </el-table-column>
          <el-table-column label="损耗%" width="72">
            <template #default="{ row }"><el-input-number v-model="row.loss_rate" :min="0" :max="100" :controls="false" size="small" style="width: 100%;" /></template>
          </el-table-column>
          <el-table-column label="单价(¥)" width="96">
            <template #default="{ row }"><el-input-number v-model="row.unit_price" :min="0" :precision="6" :controls="false" size="small" style="width: 100%;" /></template>
          </el-table-column>
          <el-table-column label="供应商" width="145">
            <template #default="{ row }">
              <el-select v-model="row.source_channel" size="small" filterable allow-create default-first-option clearable placeholder="选择或输入供应商" style="width: 100%;">
                <el-option v-for="s in supplierOptions" :key="s.id" :label="s.supplier" :value="s.supplier" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="118" align="center" fixed="right">
            <template #default="{ row }">
              <el-button link size="small" @click="toggleEditorItemScope(row)">转通用物料</el-button>
              <el-button link type="danger" size="small" @click="removeEditorItem(row)">删</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 16px;">
          <span style="font-size: 13px; color: #52525b;">
            共 <b>{{ editorForm.items.length }}</b> 项物料 · 预估单套成本 <b>¥{{ fmtMoney(editorEstCost, 4) }}</b>
          </span>
          <div style="display: flex; gap: 10px;">
            <el-button @click="editorVisible = false">取消</el-button>
            <el-button type="primary" :loading="editorSaving" @click="saveEditorBom">保存 BOM</el-button>
          </div>
        </div>
      </div>
    </el-drawer>

    <!-- BOM 详情与附件抽屉 -->
    <el-drawer v-model="drawerVisible" :title="activeBom ? `BOM 详情 — ${activeBom.bom_name}` : 'BOM 详情'" size="74%">
      <div v-loading="detailLoading">
        <template v-if="activeBom">
          <el-descriptions :column="3" border size="small" style="margin-bottom: 14px;">
            <el-descriptions-item label="BOM 名称">{{ activeBom.bom_name }}</el-descriptions-item>
            <el-descriptions-item label="物料项数">{{ (activeBom.items || []).length }}</el-descriptions-item>
            <el-descriptions-item label="单套成本">¥{{ fmtMoney(activeBom.total_cost, 4) }}</el-descriptions-item>
          </el-descriptions>

          <el-tabs v-model="activeTab">
            <el-tab-pane :label="`BOM 物料明细 (${(activeBom.items || []).length})`" name="items">
              <div class="scope-section-head">
                <div class="scope-section-title">
                  <span class="mono-tag">通用物料</span>
                  <span>共 <b>{{ sharedDetailItems.length }}</b> 项</span>
                </div>
              </div>
              <el-table :data="sharedDetailItems" size="small" max-height="260" empty-text="暂无通用物料" style="margin-bottom: 16px;">
                <el-table-column type="index" label="#" width="44" align="center" />
                <el-table-column label="类型" width="84" align="center">
                  <template #default><span class="mono-tag">通用物料</span></template>
                </el-table-column>
                <el-table-column prop="part_name" label="物料名称" min-width="120" show-overflow-tooltip />
                <el-table-column prop="spec" label="规格型号" min-width="145" show-overflow-tooltip />
                <el-table-column prop="designator" label="位号" width="88" show-overflow-tooltip />
                <el-table-column label="最小包装" width="96" align="center">
                  <template #default="{ row }">
                    <span v-if="Number(row.pack_qty || 1) > 1" class="mono-tag">{{ Number(row.pack_qty) }}/{{ row.pack_unit || '盘' }}</span>
                    <span v-else style="color: #a1a1aa;">1/{{ row.unit || 'PCS' }}</span>
                  </template>
                </el-table-column>
                <el-table-column prop="unit_qty" label="单套用量" width="76" align="right" />
                <el-table-column label="全厂库存" width="82" align="right">
                  <template #default="{ row }">{{ fmtNum(row.live_stock) }}</template>
                </el-table-column>
                <el-table-column label="单价 (¥)" width="98" align="right">
                  <template #default="{ row }">¥{{ fmtMoney(row.unit_price, 6) }}</template>
                </el-table-column>
                <el-table-column prop="source_channel" label="供应商" width="105" show-overflow-tooltip />
                <el-table-column label="操作" width="92" align="center" fixed="right">
                  <template #default="{ row }">
                    <el-button link size="small" :loading="scopeToggling" @click="toggleDetailItemScope(row)">转本品专属</el-button>
                  </template>
                </el-table-column>
              </el-table>

              <div class="scope-section-head">
                <div class="scope-section-title">
                  <span class="mono-tag">本品专属</span>
                  <span>共 <b>{{ exclusiveDetailItems.length }}</b> 项</span>
                </div>
              </div>
              <el-table :data="exclusiveDetailItems" size="small" max-height="260" empty-text="暂无本品专属物料">
                <el-table-column type="index" label="#" width="44" align="center" />
                <el-table-column label="类型" width="84" align="center">
                  <template #default><span class="mono-tag">本品专属</span></template>
                </el-table-column>
                <el-table-column prop="part_name" label="物料名称" min-width="120" show-overflow-tooltip />
                <el-table-column prop="spec" label="规格型号" min-width="145" show-overflow-tooltip />
                <el-table-column prop="designator" label="位号" width="88" show-overflow-tooltip />
                <el-table-column label="最小包装" width="96" align="center">
                  <template #default="{ row }">
                    <span v-if="Number(row.pack_qty || 1) > 1" class="mono-tag">{{ Number(row.pack_qty) }}/{{ row.pack_unit || '盘' }}</span>
                    <span v-else style="color: #a1a1aa;">1/{{ row.unit || 'PCS' }}</span>
                  </template>
                </el-table-column>
                <el-table-column prop="unit_qty" label="单套用量" width="76" align="right" />
                <el-table-column label="全厂库存" width="82" align="right">
                  <template #default="{ row }">{{ fmtNum(row.live_stock) }}</template>
                </el-table-column>
                <el-table-column label="单价 (¥)" width="98" align="right">
                  <template #default="{ row }">¥{{ fmtMoney(row.unit_price, 6) }}</template>
                </el-table-column>
                <el-table-column prop="source_channel" label="供应商" width="105" show-overflow-tooltip />
                <el-table-column label="操作" width="92" align="center" fixed="right">
                  <template #default="{ row }">
                    <el-button link size="small" :loading="scopeToggling" @click="toggleDetailItemScope(row)">转通用物料</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>

            <el-tab-pane :label="`附件资料 (${attachments.length})`" name="attachments">
              <div class="upload-bar">
                <el-input v-model="uploadRemark" placeholder="附件说明（选填：如原理图 / PCB Gerber / 规格书 / 工艺单）" style="flex: 1; min-width: 240px;" />
                <input
                  ref="fileInputRef"
                  type="file"
                  multiple
                  style="display: none;"
                  accept=".pdf,.xls,.xlsx,.csv,.doc,.docx,.txt,.md,.png,.jpg,.jpeg,.webp,.svg,.zip,.rar,.7z,.gbr,.gerber,.pcb,.sch,.dxf,.dwg,.step,.stp,.stl,.bin,.hex"
                  @change="onFilesSelected"
                />
                <el-button type="primary" :loading="uploading" @click="triggerFilePicker">上传多格式附件</el-button>
              </div>
              <div style="font-size: 12px; color: #71717a; margin-bottom: 12px;">
                支持一次选择多个不同格式文件：PDF、Excel/CSV、Word、PNG/JPG/SVG、Gerber/PCB/SCH、DXF/DWG/STEP、ZIP/7Z/RAR、BIN/HEX（单文件 ≤ 50MB）。
              </div>
              <el-table :data="attachments" v-loading="attLoading" size="small" empty-text="暂未上传工程或文档附件">
                <el-table-column prop="file_name" label="文件名" min-width="210" show-overflow-tooltip>
                  <template #default="{ row }"><span style="font-weight: 500;">{{ row.file_name }}</span></template>
                </el-table-column>
                <el-table-column label="格式" width="84" align="center">
                  <template #default="{ row }"><span class="mono-tag">{{ String(row.file_ext || '').toUpperCase() }}</span></template>
                </el-table-column>
                <el-table-column label="大小" width="90" align="right">
                  <template #default="{ row }">{{ fmtSize(row.file_size) }}</template>
                </el-table-column>
                <el-table-column prop="remark" label="说明" min-width="140" show-overflow-tooltip />
                <el-table-column prop="create_user" label="上传人" width="95" />
                <el-table-column prop="create_time" label="上传时间" width="150" />
                <el-table-column label="操作" width="115" align="center" fixed="right">
                  <template #default="{ row }">
                    <el-button link @click="downloadAttachment(row)">下载</el-button>
                    <el-popconfirm title="确认移除该附件吗？" @confirm="removeAttachment(row.id)">
                      <template #reference><el-button link type="danger">删除</el-button></template>
                    </el-popconfirm>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
          </el-tabs>
          <AuditMetaBar :record="activeBom" />
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import axios from 'axios'
import { apiHttp, getToken, fmtMoney, fmtNum } from '@/api/http'
import { isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'
import AuditMetaBar from '@/components/AuditMetaBar.vue'

const loading = ref(false)
const list = ref([])
const supplierOptions = ref([])
const keyword = ref('')
const validity = ref('0')

async function cloneBom(id) {
  try {
    await apiHttp.post(`/erp-bom/${id}/clone`)
    ElMessage.success('BOM 清单已复制')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '复制 BOM 失败')
  }
}

// Editor (Create / Import / Edit BOM)
const editorVisible = ref(false)
const editorLoading = ref(false)
const editorSaving = ref(false)
const importingExcel = ref(false)
const bomFileRef = ref(null)
const editorForm = reactive({
  id: null,
  bom_name: '',
  material_bar_code: '',
  source_file: '',
  items: []
})

// Detail & Attachments
const drawerVisible = ref(false)
const detailLoading = ref(false)
const activeBom = ref(null)
const activeTab = ref('items')
const attLoading = ref(false)
const uploading = ref(false)
const attachments = ref([])
const uploadRemark = ref('')
const fileInputRef = ref(null)

const filteredList = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return list.value
  return list.value.filter(
    (x) =>
      String(x.bom_name || '').toLowerCase().includes(q) ||
      String(x.material_bar_code || '').toLowerCase().includes(q)
  )
})

const scopeToggling = ref(false)

const sharedEditorItems = computed(() =>
  (editorForm.items || []).filter((it) => String(it.item_scope || 'SHARED').toUpperCase() !== 'EXCLUSIVE')
)
const exclusiveEditorItems = computed(() =>
  (editorForm.items || []).filter((it) => String(it.item_scope || 'SHARED').toUpperCase() === 'EXCLUSIVE')
)
const sharedEditorCost = computed(() =>
  sharedEditorItems.value.reduce((s, it) => s + Number(it.unit_qty || 0) * (1 + Number(it.loss_rate || 0) / 100) * Number(it.unit_price || 0), 0)
)
const exclusiveEditorCost = computed(() =>
  exclusiveEditorItems.value.reduce((s, it) => s + Number(it.unit_qty || 0) * (1 + Number(it.loss_rate || 0) / 100) * Number(it.unit_price || 0), 0)
)
const sharedDetailItems = computed(() =>
  (activeBom.value?.items || []).filter((it) => String(it.item_scope || 'SHARED').toUpperCase() !== 'EXCLUSIVE')
)
const exclusiveDetailItems = computed(() =>
  (activeBom.value?.items || []).filter((it) => String(it.item_scope || 'SHARED').toUpperCase() === 'EXCLUSIVE')
)

const editorEstCost = computed(() =>
  (editorForm.items || []).reduce(
    (sum, it) => sum + Number(it.unit_qty || 0) * (1 + Number(it.loss_rate || 0) / 100) * Number(it.unit_price || 0),
    0
  )
)

function fmtSize(bytes) {
  const n = Number(bytes || 0)
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}

async function loadList() {
  loading.value = true
  try {
    const res = await apiHttp.get('/erp-bom', { params: { is_valid: validity.value } })
    list.value = res?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载 BOM 失败')
  } finally {
    loading.value = false
  }
}

async function downloadTemplate() {
  try {
    const resp = await axios.get('/api/erp-bom/template', {
      responseType: 'blob',
      headers: { 'X-Access-Token': getToken() }
    })
    const url = URL.createObjectURL(resp.data)
    const a = document.createElement('a')
    a.href = url
    a.download = 'BOM标准导入模板.xlsx'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('下载模板失败')
  }
}

async function openEditor(bomId) {
  editorVisible.value = true
  if (!bomId) {
    editorForm.id = null
    editorForm.bom_name = ''
    editorForm.material_bar_code = ''
    editorForm.source_file = ''
    editorForm.items = []
    return
  }
  editorLoading.value = true
  try {
    const d = await apiHttp.get(`/erp-bom/${bomId}`)
    editorForm.id = d.id
    editorForm.bom_name = d.bom_name || ''
    editorForm.material_bar_code = d.material_bar_code || ''
    editorForm.source_file = d.source_file || ''
    editorForm.items = (d.items || []).map((it) => ({
      part_name: it.part_name || '',
      spec: it.spec || '',
      designator: it.designator || '',
      unit: it.unit || 'PCS',
      unit_qty: Number(it.unit_qty || 1),
      loss_rate: Number(it.loss_rate || 0),
      unit_price: Number(it.unit_price || 0),
      source_channel: it.source_channel || '',
      category: it.category || 'ELECTRONICS',
      item_scope: it.item_scope || 'SHARED',
      supply_status: it.supply_status || 'NORMAL'
    }))
  } catch (e) {
    ElMessage.error(e.message || '加载 BOM 编辑数据失败')
  } finally {
    editorLoading.value = false
  }
}

function addEditorRow(scope = 'SHARED') {
  editorForm.items.push({
    part_name: '',
    spec: '',
    designator: '',
    unit: 'PCS',
    unit_qty: 1,
    loss_rate: 0,
    unit_price: 0,
    source_channel: '',
    category: 'ELECTRONICS',
    item_scope: scope === 'EXCLUSIVE' ? 'EXCLUSIVE' : 'SHARED',
    supply_status: 'NORMAL'
  })
}

function toggleEditorItemScope(row) {
  row.item_scope = String(row.item_scope || 'SHARED').toUpperCase() === 'EXCLUSIVE' ? 'SHARED' : 'EXCLUSIVE'
}

function removeEditorItem(row) {
  const idx = editorForm.items.indexOf(row)
  if (idx >= 0) editorForm.items.splice(idx, 1)
}

async function toggleDetailItemScope(row) {
  if (!activeBom.value?.id || scopeToggling.value) return
  const nextScope = String(row.item_scope || 'SHARED').toUpperCase() === 'EXCLUSIVE' ? 'SHARED' : 'EXCLUSIVE'
  row.item_scope = nextScope
  scopeToggling.value = true
  try {
    await apiHttp.post('/erp-bom', {
      id: activeBom.value.id,
      bom_name: activeBom.value.bom_name,
      material_bar_code: activeBom.value.material_bar_code || '',
      source_file: activeBom.value.source_file || '',
      items: (activeBom.value.items || []).map((it) => ({
        part_name: it.part_name || '',
        spec: it.spec || '',
        designator: it.designator || '',
        unit: it.unit || 'PCS',
        unit_qty: Number(it.unit_qty || 1),
        loss_rate: Number(it.loss_rate || 0),
        unit_price: Number(it.unit_price || 0),
        source_channel: it.source_channel || '',
        category: it.category || 'ELECTRONICS',
        item_scope: String(it.item_scope || 'SHARED').toUpperCase() === 'EXCLUSIVE' ? 'EXCLUSIVE' : 'SHARED',
        supply_status: it.supply_status || 'NORMAL'
      }))
    })
    ElMessage.success(`已变更为「${nextScope === 'EXCLUSIVE' ? '本品专属' : '通用物料'}」`)
    activeBom.value = await apiHttp.get(`/erp-bom/${activeBom.value.id}`)
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '变更类型失败')
  } finally {
    scopeToggling.value = false
  }
}

function triggerBomExcel() {
  if (bomFileRef.value) {
    bomFileRef.value.value = ''
    bomFileRef.value.click()
  }
}

async function onBomExcelSelected(ev) {
  const f = ev.target?.files?.[0]
  if (!f) return
  importingExcel.value = true
  try {
    const fd = new FormData()
    fd.append('file', f)
    if (editorForm.bom_name) fd.append('custom_name', editorForm.bom_name)
    const res = await apiHttp.post('/erp-bom/preview', fd, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
    const parsed = Array.isArray(res?.boms) && res.boms.length ? res.boms[0] : res
    if (!editorForm.bom_name && parsed?.bom_name) editorForm.bom_name = parsed.bom_name
    editorForm.source_file = parsed?.source_file || f.name
    editorForm.items = (parsed?.items || []).map((it) => ({
      part_name: it.part_name || '',
      spec: it.spec || '',
      designator: it.designator || '',
      unit: it.unit || 'PCS',
      unit_qty: Number(it.unit_qty || 1),
      loss_rate: Number(it.loss_rate || 0),
      unit_price: Number(it.unit_price || 0),
      source_channel: it.source_channel || '',
      category: it.category || 'ELECTRONICS',
      item_scope: it.item_scope || 'SHARED',
      supply_status: it.supply_status || 'NORMAL'
    }))
    ElMessage.success(`解析成功，共识别 ${editorForm.items.length} 条 BOM 物料`)
  } catch (e) {
    ElMessage.error(e.message || 'Excel 解析失败')
  } finally {
    importingExcel.value = false
  }
}

async function saveEditorBom() {
  const nameTrim = editorForm.bom_name.trim()
  if (!nameTrim) return ElMessage.warning('请填写 BOM 名称')
  const dup = list.value.find(
    (b) => !isRowInvalid(b)
      && Number(b.id) !== Number(editorForm.id || 0)
      && String(b.bom_name || '').trim().toLowerCase() === nameTrim.toLowerCase()
  )
  if (dup) return ElMessage.warning(`BOM 名称「${nameTrim}」已存在，请修改后再保存`)
  if (!editorForm.items.length) return ElMessage.warning('请至少导入或添加 1 条 BOM 物料')
  editorSaving.value = true
  try {
    await apiHttp.post('/erp-bom', {
      id: editorForm.id || undefined,
      bom_name: editorForm.bom_name.trim(),
      material_bar_code: editorForm.material_bar_code.trim(),
      source_file: editorForm.source_file || '',
      items: editorForm.items
    })
    ElMessage.success(editorForm.id ? 'BOM 已更新' : 'BOM 已新增保存')
    editorVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '保存 BOM 失败')
  } finally {
    editorSaving.value = false
  }
}

async function loadAttachments(bomId) {
  attLoading.value = true
  try {
    const res = await apiHttp.get(`/erp-bom/${bomId}/attachments`)
    attachments.value = res?.items || []
  } catch (e) {
    ElMessage.error(e.message || '加载附件失败')
  } finally {
    attLoading.value = false
  }
}

async function openDetail(id, tab = 'items') {
  drawerVisible.value = true
  activeTab.value = tab
  detailLoading.value = true
  attachments.value = []
  try {
    activeBom.value = await apiHttp.get(`/erp-bom/${id}`)
    await loadAttachments(id)
  } catch (e) {
    ElMessage.error(e.message || '加载 BOM 详情失败')
  } finally {
    detailLoading.value = false
  }
}

function triggerFilePicker() {
  if (fileInputRef.value) {
    fileInputRef.value.value = ''
    fileInputRef.value.click()
  }
}

async function onFilesSelected(ev) {
  const files = Array.from(ev.target?.files || [])
  if (!files.length || !activeBom.value) return
  uploading.value = true
  try {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    fd.append('remark', uploadRemark.value || '')
    const res = await apiHttp.post(`/erp-bom/${activeBom.value.id}/attachments`, fd, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
    ElMessage.success(`成功上传 ${res?.count || files.length} 个附件`)
    uploadRemark.value = ''
    await loadAttachments(activeBom.value.id)
  } catch (e) {
    ElMessage.error(e.message || '上传附件失败')
  } finally {
    uploading.value = false
  }
}

async function downloadAttachment(row) {
  try {
    const resp = await axios.get(`/api/erp-bom/attachments/${row.id}/download`, {
      responseType: 'blob',
      headers: { 'X-Access-Token': getToken() }
    })
    const url = URL.createObjectURL(resp.data)
    const a = document.createElement('a')
    a.href = url
    a.download = row.file_name || 'attachment'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('下载附件失败')
  }
}

async function removeAttachment(attId) {
  try {
    await apiHttp.delete(`/erp-bom/attachments/${attId}`)
    ElMessage.success('已移除附件')
    if (activeBom.value) await loadAttachments(activeBom.value.id)
  } catch (e) {
    ElMessage.error(e.message || '删除附件失败')
  }
}

async function invalidateBom(bomId) {
  try {
    await apiHttp.delete(`/erp-bom/${bomId}`)
    ElMessage.success('BOM 已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效操作失败')
  }
}

onMounted(() => {
  loadList()
  apiHttp.get('/erp-bom/suppliers').then((r) => { supplierOptions.value = r?.items || [] }).catch(() => {})
})
</script>

<style scoped>
.editor-top {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.editor-top .field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.editor-top label {
  font-size: 11px;
  color: #71717a;
}

.upload-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.scope-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
  padding: 6px 10px;
  background: #fafafa;
  border: 1px solid #ececee;
  border-radius: 6px;
}

.scope-section-title {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: #52525b;
}
</style>
