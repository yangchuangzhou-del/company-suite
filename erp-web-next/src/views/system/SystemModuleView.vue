<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ cfg.title }}</h2>
        <p class="page-subtitle">{{ cfg.subtitle }}</p>
      </div>
      <div class="filter-right">
        <template v-if="['USER', 'ROLE', 'PERSON'].includes(modKey)">
          <el-button :disabled="selectedIds.length === 0" @click="batchEnable(true)">启用</el-button>
          <el-button :disabled="selectedIds.length === 0" @click="batchEnable(false)">禁用</el-button>
        </template>
        <el-button @click="loadList">刷新</el-button>
        <el-button v-if="modKey === 'SYS_CONFIG'" type="primary" :loading="saving" @click="saveSysConfig">保存配置</el-button>
        <el-button v-else-if="modKey !== 'LOG'" type="primary" @click="openModal(null)">+ 新增{{ cfg.shortName }}</el-button>
      </div>
    </div>

    <div v-if="!['ORG', 'SYS_CONFIG'].includes(modKey)" class="surface-card" style="margin-bottom: 12px; padding: 14px 16px;">
      <div class="filter-bar" style="flex-wrap: wrap; gap: 8px;">
        <template v-if="modKey === 'USER'">
          <el-input v-model="filters.loginName" placeholder="登录名称" clearable style="width: 145px;" @keyup.enter="onSearch" @clear="onSearch" />
          <el-input v-model="filters.userName" placeholder="用户姓名" clearable style="width: 145px;" @keyup.enter="onSearch" @clear="onSearch" />
        </template>
        <template v-else-if="modKey === 'LOG'">
          <el-input v-model="filters.operation" placeholder="操作模块" clearable style="width: 145px;" @keyup.enter="onSearch" @clear="onSearch" />
          <el-input v-model="filters.content" placeholder="操作详情" clearable style="width: 170px;" @keyup.enter="onSearch" @clear="onSearch" />
          <el-input v-model="filters.userInfo" placeholder="操作员" clearable style="width: 125px;" @keyup.enter="onSearch" @clear="onSearch" />
          <el-input v-model="filters.clientIp" placeholder="操作IP" clearable style="width: 125px;" @keyup.enter="onSearch" @clear="onSearch" />
          <el-date-picker
            v-model="filters.dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            range-separator="~"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            style="width: 225px;"
            @change="onSearch"
          />
        </template>
        <template v-else>
          <el-input v-model="filters.name" :placeholder="`搜索${cfg.shortName}名称`" clearable style="width: 190px;" @keyup.enter="onSearch" @clear="onSearch" />
        </template>
        <ValiditySelect v-if="['USER', 'ROLE', 'PERSON', 'IN_OUT_ITEM'].includes(modKey)" v-model="filters.isValid" @change="onSearch" />
        <el-button type="primary" @click="onSearch">查询</el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>

    <div class="surface-card">
      <!-- 系统配置 (SYS_CONFIG) -->
      <div v-if="modKey === 'SYS_CONFIG'" v-loading="loading" style="max-width: 720px; padding: 8px 4px;">
        <el-form label-width="145px">
          <el-form-item label="公司名称"><el-input v-model="sysCfgForm.companyName" placeholder="企业全称" /></el-form-item>
          <el-form-item label="联系人"><el-input v-model="sysCfgForm.companyContacts" /></el-form-item>
          <el-form-item label="公司地址"><el-input v-model="sysCfgForm.companyAddress" /></el-form-item>
          <el-form-item label="公司电话"><el-input v-model="sysCfgForm.companyTel" /></el-form-item>
          <el-form-item label="仓库权限隔离">
            <el-switch v-model="sysCfgForm.depotFlag" active-value="1" inactive-value="0" />
            <span style="font-size: 12px; color: #71717a; margin-left: 10px;">开启后需为用户分配可见仓库</span>
          </el-form-item>
          <el-form-item label="客户权限隔离">
            <el-switch v-model="sysCfgForm.customerFlag" active-value="1" inactive-value="0" />
            <span style="font-size: 12px; color: #71717a; margin-left: 10px;">开启后需为用户分配可见客户</span>
          </el-form-item>
          <el-form-item label="允许负库存出库">
            <el-switch v-model="sysCfgForm.minusStockFlag" active-value="1" inactive-value="0" />
            <span style="font-size: 12px; color: #71717a; margin-left: 10px;">建议关闭以防止库存为负</span>
          </el-form-item>
          <el-form-item label="以销定购">
            <el-switch v-model="sysCfgForm.purchaseBySaleFlag" active-value="1" inactive-value="0" />
          </el-form-item>
        </el-form>
      </div>

      <!-- 平台配置 (PLATFORM_CONFIG) -->
      <el-table v-else-if="modKey === 'PLATFORM_CONFIG'" :data="rows" v-loading="loading" empty-text="暂无平台配置">
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="platformKey" label="配置键 (Key)" width="200">
          <template #default="{ row }"><span class="mono-code">{{ row.platformKey }}</span></template>
        </el-table-column>
        <el-table-column prop="platformKeyInfo" label="配置说明" min-width="180" show-overflow-tooltip />
        <el-table-column prop="platformValue" label="配置值 (Value)" min-width="220" show-overflow-tooltip />
        <el-table-column label="操作" width="100" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openModal(row)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>

      <!-- 字典管理 (DICT) -->
      <el-table v-else-if="modKey === 'DICT'" :data="rows" v-loading="loading" empty-text="暂无字典类型">
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="dictName" label="字典名称" min-width="150" />
        <el-table-column prop="dictType" label="字典类型" width="180">
          <template #default="{ row }"><span class="mono-code">{{ row.dictType }}</span></template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="180" show-overflow-tooltip />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span class="status-pill"><span class="status-dot" :class="String(row.status) === '0' ? 'ok' : 'warn'" />{{ String(row.status) === '0' ? '正常' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openDictDataDrawer(row)">字典项</el-button>
            <el-button link @click="openModal(row)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>

      <!-- 用户管理 -->
      <el-table v-else-if="modKey === 'USER'" :data="rows" v-loading="loading" empty-text="暂无用户" @selection-change="onSelectionChange">
        <el-table-column type="selection" width="42" />
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="loginName" label="登录名称" width="130"><template #default="{ row }"><span class="mono-code">{{ row.loginName }}</span></template></el-table-column>
        <el-table-column prop="username" label="用户姓名" width="120">
          <template #default="{ row }">{{ row.username || row.userName || '-' }}</template>
        </el-table-column>
        <el-table-column prop="userType" label="用户类型" width="105" />
        <el-table-column prop="roleName" label="角色" width="125" show-overflow-tooltip />
        <el-table-column prop="orgAbr" label="部门" width="120" show-overflow-tooltip />
        <el-table-column prop="phonenum" label="电话" width="125" />
        <el-table-column prop="email" label="邮箱" min-width="140" show-overflow-tooltip />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill"><span class="status-dot" :class="Number(row.status) === 0 ? 'ok' : 'warn'" />{{ Number(row.status) === 0 ? '正常' : '禁用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="190" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-popconfirm title="确认重置该用户密码为默认密码吗？" @confirm="resetUserPwd(row)">
                <template #reference><el-button link>重置密码</el-button></template>
              </el-popconfirm>
              <el-popconfirm title="确认将该用户置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
          </template>
        </el-table-column>
      </el-table>

      <!-- 角色管理 -->
      <el-table v-else-if="modKey === 'ROLE'" :data="rows" v-loading="loading" empty-text="暂无角色" @selection-change="onSelectionChange">
        <el-table-column type="selection" width="42" />
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="name" label="角色名称" width="150" />
        <el-table-column prop="type" label="数据类型" width="130" />
        <el-table-column prop="priceLimitStr" label="价格屏蔽" width="130" show-overflow-tooltip />
        <el-table-column prop="sort" label="排序" width="72" align="center" />
        <el-table-column prop="description" label="备注" min-width="160" show-overflow-tooltip />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'warn'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="135" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-popconfirm title="确认将该角色置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
          </template>
        </el-table-column>
      </el-table>

      <!-- 经手人管理 -->
      <el-table v-else-if="modKey === 'PERSON'" :data="rows" v-loading="loading" empty-text="暂无经手人" @selection-change="onSelectionChange">
        <el-table-column type="selection" width="42" />
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="name" label="姓名" width="150" />
        <el-table-column prop="type" label="类型" width="120" />
        <el-table-column prop="sort" label="排序" width="80" align="center" />
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <span v-if="isRowInvalid(row)" class="status-pill"><span class="status-dot danger" />已失效</span>
            <span v-else class="status-pill"><span class="status-dot" :class="row.enabled ? 'ok' : 'warn'" />{{ row.enabled ? '启用' : '停用' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="135" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="!isRowInvalid(row)">
              <el-button link @click="openModal(row)">编辑</el-button>
              <el-popconfirm title="确认将该经手人置为失效吗？" @confirm="invalidateRow(row)">
                <template #reference><el-button link type="danger">失效</el-button></template>
              </el-popconfirm>
            </template>
          </template>
        </el-table-column>
      </el-table>

      <!-- 机构 / 部门 -->
      <el-table v-else-if="modKey === 'ORG'" :data="rows" v-loading="loading" row-key="id" default-expand-all empty-text="暂无机构">
        <el-table-column prop="title" label="机构名称" min-width="200" />
        <el-table-column prop="orgNo" label="机构编号" width="140" />
        <el-table-column prop="sort" label="排序" width="80" align="center" />
        <el-table-column prop="remark" label="备注" min-width="160" show-overflow-tooltip />
        <el-table-column label="操作" width="135" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link @click="openModal(row)">编辑</el-button>
            <el-popconfirm title="确认将该机构置为失效吗？" @confirm="invalidateRow(row)">
              <template #reference><el-button link type="danger">失效</el-button></template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>

      <!-- 操作日志 -->
      <el-table v-else :data="rows" v-loading="loading" empty-text="暂无操作日志">
        <el-table-column type="index" label="#" width="46" align="center" />
        <el-table-column prop="operation" label="操作模块" width="140" />
        <el-table-column prop="content" label="操作详情" min-width="240" show-overflow-tooltip />
        <el-table-column prop="loginName" label="操作员账号" width="115" />
        <el-table-column prop="userName" label="操作员姓名" width="110" />
        <el-table-column prop="clientIp" label="操作IP" width="125" />
        <el-table-column prop="createTimeStr" label="操作时间" width="155" />
      </el-table>

      <div v-if="!['ORG', 'SYS_CONFIG'].includes(modKey)" style="display: flex; justify-content: flex-end; margin-top: 14px;">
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

    <!-- 通用系统基础档案编辑弹窗 -->
    <el-dialog v-model="modalVisible" :title="form.id ? `编辑${cfg.shortName}` : `新增${cfg.shortName}`" width="480px">
      <el-form v-if="modKey === 'USER'" label-width="85px">
        <el-form-item label="登录名称" required><el-input v-model="form.loginName" :disabled="!!form.id" /></el-form-item>
        <el-form-item label="用户姓名" required><el-input v-model="form.username" /></el-form-item>
        <el-form-item label="所属角色" required>
          <el-select v-model="form.roleId" placeholder="请选择角色" style="width: 100%;">
            <el-option v-for="r in roleOptions" :key="r.id" :label="r.name" :value="r.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="电话"><el-input v-model="form.phonenum" /></el-form-item>
        <el-form-item label="邮箱"><el-input v-model="form.email" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.description" /></el-form-item>
      </el-form>
      <el-form v-else-if="modKey === 'ROLE'" label-width="85px">
        <el-form-item label="角色名称" required><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="数据类型">
          <el-select v-model="form.type" style="width: 100%;">
            <el-option label="全部数据" value="全部数据" />
            <el-option label="本机构数据" value="本机构数据" />
            <el-option label="个人数据" value="个人数据" />
          </el-select>
        </el-form-item>
        <el-form-item label="排序"><el-input v-model="form.sort" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.description" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <el-form v-else-if="modKey === 'PERSON'" label-width="85px">
        <el-form-item label="姓名" required><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="类型" required>
          <el-select v-model="form.type" style="width: 100%;">
            <el-option label="销售员" value="销售员" />
            <el-option label="财务员" value="财务员" />
          </el-select>
        </el-form-item>
        <el-form-item label="排序"><el-input v-model="form.sort" /></el-form-item>
      </el-form>
      <el-form v-else-if="modKey === 'ORG'" label-width="85px">
        <el-form-item label="机构名称" required><el-input v-model="form.orgAbr" /></el-form-item>
        <el-form-item label="机构编号"><el-input v-model="form.orgNo" /></el-form-item>
        <el-form-item label="排序"><el-input v-model="form.sort" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" /></el-form-item>
      </el-form>
      <el-form v-else-if="modKey === 'PLATFORM_CONFIG'" label-width="95px">
        <el-form-item label="配置键" required><el-input v-model="form.platformKey" :disabled="!!form.id" /></el-form-item>
        <el-form-item label="配置说明"><el-input v-model="form.platformKeyInfo" /></el-form-item>
        <el-form-item label="配置值" required><el-input v-model="form.platformValue" type="textarea" :rows="3" /></el-form-item>
      </el-form>
      <el-form v-else-if="modKey === 'DICT'" label-width="85px">
        <el-form-item label="字典名称" required><el-input v-model="form.dictName" /></el-form-item>
        <el-form-item label="字典类型" required><el-input v-model="form.dictType" :disabled="!!form.id" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="modalVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>

    <!-- 字典项抽屉 -->
    <el-drawer v-model="dictDrawerVisible" :title="activeDict ? `字典项 — ${activeDict.dictName} (${activeDict.dictType})` : '字典项'" size="56%">
      <div style="display: flex; gap: 8px; margin-bottom: 12px;">
        <el-input v-model="newDictItem.dictLabel" placeholder="字典标签（如 顺丰速运）" />
        <el-input v-model="newDictItem.dictValue" placeholder="字典键值（如 SF）" />
        <el-button type="primary" @click="addDictItem">添加</el-button>
      </div>
      <el-table :data="dictItems" v-loading="dictLoading" size="small" empty-text="暂无字典项">
        <el-table-column prop="dictLabel" label="标签" />
        <el-table-column prop="dictValue" label="键值" />
        <el-table-column prop="dictSort" label="排序" width="75" align="center" />
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { erpHttp } from '@/api/http'
import { fetchLegacyList, isRowInvalid } from '@/api/erpList'
import ValiditySelect from '@/components/ValiditySelect.vue'

const props = defineProps({ moduleKey: { type: String, default: '' } })
const route = useRoute()
const modKey = computed(() => props.moduleKey || route.meta?.moduleKey || 'USER')

const CFG = {
  USER: { title: '用户管理', shortName: '用户', subtitle: '维护企业登录账号、角色分配、启停状态与密码重置', resource: 'user' },
  ROLE: { title: '角色管理', shortName: '角色', subtitle: '维护角色权限范围与数据隔离级别', resource: 'role' },
  PERSON: { title: '经手人管理', shortName: '经手人', subtitle: '维护销售员与财务经手人名单', resource: 'person' },
  ORG: { title: '部门管理', shortName: '部门', subtitle: '维护公司部门组织树结构', resource: 'organization' },
  SYS_CONFIG: { title: '系统配置', shortName: '配置', subtitle: '企业信息、仓库/客户权限隔离与库存业务开关', resource: 'systemConfig' },
  PLATFORM_CONFIG: { title: '平台配置', shortName: '平台参数', subtitle: '维护全局平台键值参数（如库区字典、系统名称等）', resource: 'platformConfig' },
  DICT: { title: '字典管理', shortName: '字典类型', subtitle: '维护业务下拉字典（如快递公司、采购平台等）', resource: 'dict/type' },
  LOG: { title: '日志管理', shortName: '日志', subtitle: '系统操作审计日志与登录追踪记录', resource: 'log' }
}
const cfg = computed(() => CFG[modKey.value] || CFG.USER)

const loading = ref(false)
const saving = ref(false)
const rows = ref([])
const roleOptions = ref([])
const selectedIds = ref([])
const pagination = reactive({ page: 1, size: 20, total: 0 })

const filters = reactive({
  loginName: '',
  userName: '',
  name: '',
  operation: '',
  content: '',
  userInfo: '',
  clientIp: '',
  dateRange: [],
  isValid: '0'
})

const sysCfgForm = reactive({
  id: null,
  companyName: '',
  companyContacts: '',
  companyAddress: '',
  companyTel: '',
  depotFlag: '0',
  customerFlag: '0',
  minusStockFlag: '0',
  purchaseBySaleFlag: '0'
})

const modalVisible = ref(false)
const form = reactive({
  id: null,
  loginName: '',
  username: '',
  roleId: undefined,
  phonenum: '',
  email: '',
  description: '',
  name: '',
  type: '',
  sort: '',
  remark: '',
  orgAbr: '',
  orgNo: '',
  platformKey: '',
  platformKeyInfo: '',
  platformValue: '',
  dictName: '',
  dictType: ''
})

const dictDrawerVisible = ref(false)
const dictLoading = ref(false)
const activeDict = ref(null)
const dictItems = ref([])
const newDictItem = reactive({ dictLabel: '', dictValue: '' })

function onSelectionChange(sel) {
  selectedIds.value = (sel || []).filter((x) => !isRowInvalid(x)).map((x) => x.id)
}

function onSearch() {
  pagination.page = 1
  loadList()
}

function onReset() {
  Object.assign(filters, { loginName: '', userName: '', name: '', operation: '', content: '', userInfo: '', clientIp: '', dateRange: [], isValid: '0' })
  onSearch()
}

async function loadRoles() {
  try {
    const res = await erpHttp.get('/role/allList')
    roleOptions.value = Array.isArray(res) ? res : (res?.data || [])
  } catch {
    roleOptions.value = []
  }
}

async function loadList() {
  loading.value = true
  try {
    if (modKey.value === 'SYS_CONFIG') {
      const res = await erpHttp.get('/systemConfig/getCurrentInfo')
      const d = res?.data || res || {}
      Object.assign(sysCfgForm, {
        id: d.id || null,
        companyName: d.companyName || '',
        companyContacts: d.companyContacts || '',
        companyAddress: d.companyAddress || '',
        companyTel: d.companyTel || '',
        depotFlag: String(d.depotFlag || '0'),
        customerFlag: String(d.customerFlag || '0'),
        minusStockFlag: String(d.minusStockFlag || '0'),
        purchaseBySaleFlag: String(d.purchaseBySaleFlag || '0')
      })
      return
    }
    if (modKey.value === 'ORG') {
      const res = await erpHttp.get('/organization/getOrganizationTree', { params: { id: '' } })
      rows.value = Array.isArray(res) ? res : (res?.data || res?.rows || [])
      return
    }
    if (modKey.value === 'PLATFORM_CONFIG') {
      const res = await erpHttp.get('/platformConfig/list', {
        params: { currentPage: pagination.page, pageSize: pagination.size, search: JSON.stringify({ platformKey: filters.name || '' }) }
      })
      const data = res?.data || res || {}
      rows.value = data?.rows || []
      pagination.total = Number(data?.total || rows.value.length)
      return
    }
    if (modKey.value === 'DICT') {
      const res = await erpHttp.get('/dict/type/list', {
        params: { currentPage: pagination.page, pageSize: pagination.size, search: JSON.stringify({ dictName: filters.name || '' }) }
      })
      const data = res?.data || res || {}
      rows.value = data?.rows || []
      pagination.total = Number(data?.total || rows.value.length)
      return
    }
    if (modKey.value === 'LOG') {
      const res = await erpHttp.get('/log/list', {
        params: {
          currentPage: pagination.page,
          pageSize: pagination.size,
          search: JSON.stringify({
            operation: filters.operation || '',
            content: filters.content || '',
            userInfo: filters.userInfo || '',
            clientIp: filters.clientIp || '',
            beginTime: filters.dateRange?.[0] || '',
            endTime: filters.dateRange?.[1] || ''
          })
        }
      })
      const data = res?.data || res || {}
      rows.value = data?.rows || []
      pagination.total = Number(data?.total || rows.value.length)
      return
    }
    if (modKey.value === 'USER') loadRoles()
    const search = modKey.value === 'USER'
      ? { loginName: filters.loginName || '', userName: filters.userName || '' }
      : { name: filters.name || '' }
    const res = await fetchLegacyList(cfg.value.resource, {
      currentPage: pagination.page,
      pageSize: pagination.size,
      search: JSON.stringify(search)
    }, filters.isValid)
    rows.value = res?.rows || []
    pagination.total = Number(res?.total || rows.value.length)
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

async function saveSysConfig() {
  saving.value = true
  try {
    if (sysCfgForm.id) await erpHttp.put('/systemConfig/update', { ...sysCfgForm })
    else await erpHttp.post('/systemConfig/add', { ...sysCfgForm })
    ElMessage.success('系统配置已保存')
  } catch (e) {
    ElMessage.error(e.message || '保存配置失败')
  } finally {
    saving.value = false
  }
}

function openModal(row) {
  Object.assign(form, {
    id: row?.id || row?.dictId || null,
    loginName: row?.loginName || '',
    username: row?.userName || row?.username || '',
    roleId: row?.roleId || roleOptions.value[0]?.id,
    phonenum: row?.phonenum || '',
    email: row?.email || '',
    description: row?.description || '',
    name: row?.name || '',
    type: row?.type || (modKey.value === 'PERSON' ? '销售员' : '全部数据'),
    sort: row?.sort || '',
    remark: row?.remark || '',
    orgAbr: row?.title || row?.orgAbr || '',
    orgNo: row?.orgNo || '',
    platformKey: row?.platformKey || '',
    platformKeyInfo: row?.platformKeyInfo || '',
    platformValue: row?.platformValue || '',
    dictName: row?.dictName || '',
    dictType: row?.dictType || ''
  })
  modalVisible.value = true
}

async function submitForm() {
  saving.value = true
  try {
    const res = cfg.value.resource
    if (modKey.value === 'USER') {
      const payload = {
        id: form.id || undefined,
        loginName: form.loginName,
        username: form.username,
        roleId: form.roleId,
        phonenum: form.phonenum,
        email: form.email,
        description: form.description,
        ...(form.id ? {} : { password: 'e10adc3949ba59abbe56e057f20f883e' })
      }
      if (form.id) await erpHttp.put('/user/updateUser', payload)
      else await erpHttp.post('/user/addUser', payload)
    } else if (modKey.value === 'DICT') {
      const payload = { dictId: form.id || undefined, dictName: form.dictName, dictType: form.dictType, remark: form.remark, status: '0' }
      if (form.id) await erpHttp.put('/dict/type/update', payload)
      else await erpHttp.post('/dict/type/add', payload)
    } else {
      if (form.id) await erpHttp.put(`/${res}/update`, { ...form })
      else await erpHttp.post(`/${res}/add`, { ...form })
    }
    ElMessage.success(form.id ? '已更新' : '已新增')
    modalVisible.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function openDictDataDrawer(row) {
  activeDict.value = row
  dictDrawerVisible.value = true
  dictLoading.value = true
  try {
    const res = await erpHttp.get(`/dict/data/type/${encodeURIComponent(row.dictType)}`)
    dictItems.value = Array.isArray(res) ? res : (res?.data || [])
  } catch {
    dictItems.value = []
  } finally {
    dictLoading.value = false
  }
}

async function addDictItem() {
  if (!newDictItem.dictLabel.trim() || !newDictItem.dictValue.trim()) return ElMessage.warning('请填写标签与键值')
  try {
    await erpHttp.post('/dict/data/add', {
      dictType: activeDict.value.dictType,
      dictLabel: newDictItem.dictLabel.trim(),
      dictValue: newDictItem.dictValue.trim(),
      dictSort: 10,
      status: '0'
    })
    newDictItem.dictLabel = ''
    newDictItem.dictValue = ''
    ElMessage.success('字典项已添加')
    await openDictDataDrawer(activeDict.value)
  } catch (e) {
    ElMessage.error(e.message || '添加失败')
  }
}

async function batchEnable(enable) {
  try {
    const res = cfg.value.resource
    const status = modKey.value === 'USER' ? (enable ? 0 : 2) : enable
    await erpHttp.post(`/${res}/batchSetStatus`, { status, ids: selectedIds.value.join(',') })
    ElMessage.success(enable ? '已启用' : '已禁用')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '状态更新失败')
  }
}

async function resetUserPwd(row) {
  try {
    await erpHttp.post('/user/resetPwd', { id: row.id, password: 'e10adc3949ba59abbe56e057f20f883e' })
    ElMessage.success('密码已重置为 123456')
  } catch (e) {
    ElMessage.error(e.message || '重置失败')
  }
}

async function invalidateRow(row) {
  try {
    await erpHttp.delete(`/${cfg.value.resource}/delete`, { params: { id: row.id } })
    ElMessage.success('已置为失效')
    await loadList()
  } catch (e) {
    ElMessage.error(e.message || '失效失败')
  }
}

watch(() => route.fullPath, () => {
  onReset()
})
onMounted(loadList)
</script>
