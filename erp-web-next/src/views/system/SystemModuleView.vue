<template>
  <div class="page-shell">
    <div class="page-header">
      <div class="page-title-group">
        <h2 class="page-title">{{ cfg.title }}</h2>
        <p class="page-subtitle">{{ cfg.subtitle }}</p>
      </div>
      <el-button @click="loadData">刷新</el-button>
    </div>

    <div class="surface-card">
      <el-table
        :data="rows"
        v-loading="loading"
        :row-key="cfg.isTree ? 'id' : undefined"
        :default-expand-all="Boolean(cfg.isTree)"
        empty-text="暂无数据"
      >
        <el-table-column
          v-for="col in cfg.columns"
          :key="col.prop"
          :prop="col.prop"
          :label="col.label"
          :width="col.width"
          :min-width="col.minWidth"
          :align="col.align || 'left'"
          show-overflow-tooltip
        >
          <template #default="{ row }">
            <span v-if="col.status" class="status-pill">
              <span class="status-dot" :class="isEnabledVal(row[col.prop]) ? 'ok' : 'info'" />
              {{ isEnabledVal(row[col.prop]) ? '正常' : '停用' }}
            </span>
            <span v-else-if="col.mono" class="mono-code">{{ row[col.prop] || '-' }}</span>
            <span v-else>{{ row[col.prop] ?? '-' }}</span>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-if="!cfg.isTree"
        background
        layout="total, prev, pager, next"
        :total="total"
        :page-size="pageSize"
        v-model:current-page="page"
        @current-change="loadData"
      />
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { erpHttp } from '@/api/http'

const props = defineProps({ moduleKey: { type: String, required: true } })

const SYS_CONFIGS = {
  USER: {
    title: '用户管理',
    subtitle: '系统登录账号、所属角色与启用状态管理',
    url: '/user/list',
    columns: [
      { prop: 'loginName', label: '登录账号', width: 140, mono: true },
      { prop: 'username', label: '姓名', width: 130 },
      { prop: 'roleName', label: '角色', minWidth: 140 },
      { prop: 'phonenum', label: '手机号', width: 135 },
      { prop: 'status', label: '状态', width: 90, align: 'center', status: true }
    ]
  },
  ROLE: {
    title: '角色管理',
    subtitle: 'RBAC 角色权限与数据范围定义',
    url: '/role/list',
    columns: [
      { prop: 'name', label: '角色名称', minWidth: 160 },
      { prop: 'type', label: '数据类型', width: 150 },
      { prop: 'description', label: '描述', minWidth: 220 },
      { prop: 'enabled', label: '状态', width: 90, align: 'center', status: true }
    ]
  },
  ORG: {
    title: '部门管理',
    subtitle: '企业组织架构与部门层级',
    url: '/organization/getOrganizationTree',
    isTree: true,
    columns: [
      { prop: 'title', label: '部门名称', minWidth: 220 },
      { prop: 'orgNo', label: '部门编号', width: 140, mono: true },
      { prop: 'sort', label: '排序', width: 90, align: 'right' }
    ]
  },
  PERSON: {
    title: '经手人管理',
    subtitle: '业务员与财务经手人列表',
    url: '/person/list',
    columns: [
      { prop: 'name', label: '姓名', minWidth: 150 },
      { prop: 'type', label: '类型', width: 130 },
      { prop: 'enabled', label: '状态', width: 90, align: 'center', status: true }
    ]
  },
  SYS_CONFIG: {
    title: '系统配置',
    subtitle: '企业名称、审核策略与库存控制开关',
    url: '/systemConfig/list',
    columns: [
      { prop: 'companyName', label: '公司名称', minWidth: 200 },
      { prop: 'companyContacts', label: '联系人', width: 120 },
      { prop: 'companyTel', label: '联系电话', width: 140 },
      { prop: 'depotFlag', label: '仓管权限', width: 95, align: 'center' },
      { prop: 'minusStockFlag', label: '负库存', width: 85, align: 'center' }
    ]
  },
  PLATFORM_CONFIG: {
    title: '平台配置',
    subtitle: '快递公司清单等全局平台参数',
    url: '/platformConfig/list',
    columns: [
      { prop: 'platformKey', label: '参数键', width: 210, mono: true },
      { prop: 'platformKeyInfo', label: '参数说明', width: 180 },
      { prop: 'platformValue', label: '参数值', minWidth: 240 }
    ]
  },
  DICT: {
    title: '字典管理',
    subtitle: '系统数据字典类型维护',
    url: '/dict/type/list',
    columns: [
      { prop: 'dictName', label: '字典名称', minWidth: 160 },
      { prop: 'dictType', label: '字典类型', width: 200, mono: true },
      { prop: 'remark', label: '备注', minWidth: 200 },
      { prop: 'status', label: '状态', width: 90, align: 'center', status: true }
    ]
  },
  LOG: {
    title: '日志管理',
    subtitle: '系统关键单据审核与操作审计日志',
    url: '/log/list',
    columns: [
      { prop: 'operation', label: '操作模块', width: 130 },
      { prop: 'userName', label: '操作员', width: 110 },
      { prop: 'clientIp', label: '客户端 IP', width: 130, mono: true },
      { prop: 'content', label: '操作内容', minWidth: 260 },
      { prop: 'createTimeStr', label: '操作时间', width: 155 }
    ]
  }
}

const cfg = computed(() => SYS_CONFIGS[props.moduleKey] || SYS_CONFIGS.USER)
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20

function isEnabledVal(v) {
  return v === true || v === 1 || String(v) === '0' || String(v) === 'true'
}

async function loadData() {
  loading.value = true
  try {
    if (cfg.value.isTree) {
      const res = await erpHttp.get(cfg.value.url, { params: { id: '' } })
      rows.value = Array.isArray(res) ? res : (res?.data || [])
      total.value = rows.value.length
    } else {
      const res = await erpHttp.get(cfg.value.url, {
        params: { currentPage: page.value, pageSize, search: '{}' }
      })
      rows.value = res?.data?.rows || []
      total.value = Number(res?.data?.total || rows.value.length)
    }
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loading.value = false
  }
}

watch(
  () => props.moduleKey,
  () => {
    page.value = 1
    loadData()
  }
)

onMounted(loadData)
</script>
