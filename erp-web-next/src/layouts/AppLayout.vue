<template>
  <div class="shell-root">
    <!-- Minimalist Light Sidebar -->
    <aside class="shell-sidebar" :class="{ collapsed }">
      <div class="brand-bar" @click="$router.push('/dashboard')">
        <div class="brand-mark">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
            <rect x="3" y="3" width="8" height="8" rx="1.5" fill="currentColor" />
            <rect x="13" y="3" width="8" height="8" rx="1.5" stroke="currentColor" stroke-width="2" />
            <rect x="3" y="13" width="8" height="8" rx="1.5" stroke="currentColor" stroke-width="2" />
            <rect x="13" y="13" width="8" height="8" rx="1.5" fill="currentColor" fill-opacity="0.3" />
          </svg>
        </div>
        <span v-if="!collapsed" class="brand-name">景芯智 ERP</span>
      </div>

      <nav class="nav-scroll">
        <div v-for="group in visibleNavGroups" :key="group.key" class="nav-group">
          <div
            v-if="!collapsed && group.items.length > 1"
            class="nav-group-header"
            :class="{ active: isGroupActive(group) }"
            @click="toggleGroup(group.key)"
          >
            <span>{{ group.title }}</span>
            <span v-if="group.key === 'finance' && pendingPrepayPoCount > 0" class="nav-badge">{{ pendingPrepayPoCount }}</span>
            <el-icon class="group-arrow" :class="{ open: openGroups[group.key] }"><ArrowRight /></el-icon>
          </div>
          <div v-show="collapsed || group.items.length === 1 || openGroups[group.key]" class="nav-group-items">
            <router-link
              v-for="item in group.items"
              :key="item.path"
              :to="item.path"
              class="nav-item"
              :class="{ active: route.path === item.path }"
              :title="collapsed ? item.title : ''"
            >
              <el-icon class="nav-icon"><component :is="item.icon" /></el-icon>
              <span v-if="!collapsed" class="nav-label">{{ item.title }}</span>
              <span v-if="!collapsed && item.path === '/finance/money-out' && pendingPrepayPoCount > 0" class="nav-badge">{{ pendingPrepayPoCount }}</span>
            </router-link>
          </div>
        </div>
      </nav>

      <div class="sidebar-footer">
        <button class="collapse-btn" @click="collapsed = !collapsed" :title="collapsed ? '展开侧栏' : '收起侧栏'">
          <el-icon><component :is="collapsed ? 'Expand' : 'Fold'" /></el-icon>
          <span v-if="!collapsed">收起导航</span>
        </button>
      </div>
    </aside>

    <!-- Main Workspace -->
    <div class="shell-main">
      <header class="shell-topbar">
        <div class="topbar-left">
          <span class="crumb-group">{{ route.meta?.group || '工作台' }}</span>
          <span class="crumb-sep">/</span>
          <span class="crumb-current">{{ route.meta?.title || '首页概览' }}</span>
        </div>

        <div class="topbar-right">
          <el-select
            v-model="quickTarget"
            filterable
            clearable
            placeholder="快速跳转页面..."
            size="small"
            style="width: 190px;"
            @change="onQuickJump"
          >
            <el-option
              v-for="opt in allMenuOptions"
              :key="opt.path"
              :label="`${opt.group} · ${opt.title}`"
              :value="opt.path"
            />
          </el-select>

          <el-dropdown trigger="click" @command="onUserCommand">
            <div class="user-trigger">
              <div class="user-avatar">{{ userInitial }}</div>
              <span class="user-name">{{ displayName }}</span>
              <el-icon class="user-caret"><ArrowDown /></el-icon>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>
                  <span style="color: #71717a; font-size: 12px;">账号：{{ authState.user?.loginName || 'jsh' }}</span>
                </el-dropdown-item>
                <el-dropdown-item divided command="logout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="shell-content">
        <div class="content-inner">
          <router-view />
        </div>
      </main>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NAV_GROUPS } from '@/router'
import { authState, logoutSession, loadPermissions, hasMenuPrefix } from '@/stores/auth'
import { apiHttp } from '@/api/http'

const route = useRoute()
const router = useRouter()
const collapsed = ref(false)
const quickTarget = ref('')
const pendingPrepayPoCount = ref(0)
const openGroups = reactive({
  production: true
})

const visibleNavGroups = computed(() =>
  NAV_GROUPS.map((g) => ({
    ...g,
    items: g.items.filter((it) => hasMenuPrefix(it.permPrefix || g.permPrefix))
  })).filter((g) => g.items.length > 0)
)

async function refreshPendingPrepayBadge() {
  if (!hasMenuPrefix('0704')) {
    pendingPrepayPoCount.value = 0
    return
  }
  try {
    const r = await apiHttp.get('/erp-v2/finance/payables')
    pendingPrepayPoCount.value = (r?.pending || []).filter(
      (x) => x.kind === 'PURCHASE_ORDER' && Number(x.finance_status) === 0
    ).length
  } catch {
    // ignore
  }
}

onMounted(async () => {
  await loadPermissions()
  refreshPendingPrepayBadge()
  window.addEventListener('cs-finance-updated', refreshPendingPrepayBadge)
})

onBeforeUnmount(() => {
  window.removeEventListener('cs-finance-updated', refreshPendingPrepayBadge)
})

function isGroupActive(group) {
  return group.items.some((it) => it.path === route.path)
}

function toggleGroup(key) {
  openGroups[key] = !openGroups[key]
}

watch(
  () => route.path,
  (p) => {
    const matched = NAV_GROUPS.find((g) => g.items.some((it) => it.path === p))
    if (matched) {
      openGroups[matched.key] = true
    }
  },
  { immediate: true }
)

const allMenuOptions = computed(() =>
  visibleNavGroups.value.flatMap((g) => g.items.map((it) => ({ ...it, group: g.title })))
)

const displayName = computed(
  () => authState.user?.username || authState.user?.loginName || '管理员'
)

const userInitial = computed(() => (displayName.value || 'A').slice(0, 1).toUpperCase())

function onQuickJump(path) {
  if (path) {
    router.push(path)
    quickTarget.value = ''
  }
}

async function onUserCommand(cmd) {
  if (cmd === 'logout') {
    await logoutSession()
    router.replace('/login')
  }
}
</script>

<style scoped>
.shell-root {
  display: flex;
  width: 100%;
  height: 100vh;
  overflow: hidden;
  background: var(--bg-canvas);
}

.shell-sidebar {
  width: 224px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: #f9f9fa;
  border-right: 1px solid var(--border-hairline);
  transition: width 0.2s ease;
}

.shell-sidebar.collapsed {
  width: 60px;
}

.brand-bar {
  height: 52px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  border-bottom: 1px solid var(--border-hairline);
  cursor: pointer;
  user-select: none;
}

.brand-mark {
  width: 28px;
  height: 28px;
  border-radius: 7px;
  background: #18181b;
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.brand-name {
  font-size: 14px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: #18181b;
  white-space: nowrap;
}

.nav-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 12px 10px;
}

.nav-group {
  margin-bottom: 6px;
}

.nav-group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 32px;
  padding: 0 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  color: #52525b;
  cursor: pointer;
  user-select: none;
  transition: background-color 0.12s ease, color 0.12s ease;
}

.nav-group-header:hover {
  background: #f1f1f4;
  color: #18181b;
}

.nav-group-header.active {
  color: #18181b;
}

.group-arrow {
  font-size: 11px;
  color: #a1a1aa;
  transition: transform 0.18s ease;
}

.group-arrow.open {
  transform: rotate(90deg);
}

.nav-group-items {
  padding-top: 2px;
  padding-left: 6px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 9px;
  height: 34px;
  padding: 0 10px;
  margin-bottom: 2px;
  border-radius: 6px;
  color: #52525b;
  text-decoration: none;
  font-size: 13px;
  font-weight: 450;
  transition: background-color 0.12s ease, color 0.12s ease;
}

.nav-item:hover {
  background: #f1f1f4;
  color: #18181b;
}

.nav-item.active {
  background: #e9e9ec;
  color: #18181b;
  font-weight: 600;
}

.nav-icon {
  font-size: 15px;
  flex-shrink: 0;
  color: inherit;
}

.nav-label {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sidebar-footer {
  padding: 10px;
  border-top: 1px solid var(--border-hairline);
}

.collapse-btn {
  width: 100%;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 6px;
  color: #71717a;
  font-size: 12px;
  cursor: pointer;
}

.collapse-btn:hover {
  background: #f1f1f4;
  color: #18181b;
}

.shell-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100vh;
}

.shell-topbar {
  height: 52px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: rgba(255, 255, 255, 0.88);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--border-hairline);
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  white-space: nowrap;
  flex-shrink: 0;
}

.crumb-group {
  color: #71717a;
}

.crumb-sep {
  color: #d4d4d8;
}

.crumb-current {
  color: #18181b;
  font-weight: 600;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 14px;
}

.user-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 8px;
  border-radius: 6px;
  cursor: pointer;
  transition: background-color 0.12s ease;
}

.user-trigger:hover {
  background: #f4f4f5;
}

.user-avatar {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #18181b;
  color: #ffffff;
  font-size: 11px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
}

.user-name {
  font-size: 13px;
  color: #27272a;
  font-weight: 500;
}

.user-caret {
  font-size: 12px;
  color: #a1a1aa;
}

.shell-content {
  flex: 1;
  overflow-y: auto;
  padding: 20px 24px 32px;
}

.content-inner {
  max-width: 1480px;
  margin: 0 auto;
}

.nav-badge {
  margin-left: auto;
  margin-right: 4px;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: #18181b;
  color: #ffffff;
  font-size: 11px;
  font-weight: 600;
  line-height: 18px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
</style>
