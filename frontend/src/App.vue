<template>
  <PortalLogin v-if="!isAuthenticated" @success="onLoginSuccess" />

  <el-container v-else class="app-layout">
    <!-- PC 左侧浅色导航栏（与景芯智ERP 同款视觉风格） -->
    <el-aside v-if="!isMobile" width="192px" class="app-aside">
      <div class="logo-box">
        <span class="logo-icon">🚀</span>
        <span class="logo-title">速卖通全托管</span>
      </div>

      <el-menu :default-active="activeView" class="aside-menu" @select="handleSelectView">
        <el-menu-item v-for="item in menuItems" :key="item.key" :index="item.key">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>
      </el-menu>

      <div class="aside-footer">
        <div class="db-pill">
          <span class="dot"></span> {{ appMode === 'server' ? '服务器协同模式' : 'MariaDB 同构就绪' }}
        </div>
      </div>
    </el-aside>

    <!-- 右侧主区：顶部 #1890FF 蓝色导航 + 灰底白卡片内容区 -->
    <el-container class="main-container">
      <el-header class="top-header" height="59px">
        <div class="header-left">
          <el-button
            v-if="isMobile"
            text
            @click="mobileDrawer = true"
            class="mobile-menu-btn"
          >☰</el-button>
          <span class="header-subtitle">{{ isMobile ? '速卖通全托管' : '跨境财务核算 × 景芯智ERP 跨系统协同' }}</span>
        </div>

        <div class="header-right">
          <div
            v-if="licenseMode !== 'off'"
            class="header-license-pill"
            :class="!licenseStatus.valid ? 'lic-err' : (licenseStatus.is_trial ? 'lic-trial' : 'lic-ok')"
            @click="openLicenseModal"
            title="点击查看授权额度、机器码或升级激活"
          >
            <span>{{ !licenseStatus.valid ? '🔒 未激活' : (licenseStatus.is_trial ? '⏳ 试用' : '👑 ' + licenseStatus.plan_name) }}</span>
            <span class="lic-sep">·</span>
            <span>{{ licenseStatus.days_remaining >= 9999 ? '永久' : `${licenseStatus.days_remaining || 0}天` }}</span>
          </div>

          <span v-if="!isMobile" class="header-user">欢迎您，{{ currentUser.username || currentUser.loginName || '已登录' }}</span>
          <button type="button" class="header-action-link" @click="openChangePwd">改密</button>
          <button type="button" class="header-action-link" @click="handleLogout">退出登录</button>
        </div>
      </el-header>

      <el-alert
        v-if="currentUser.loginName === 'admin'"
        type="warning"
        show-icon
        :closable="false"
        title="当前为平台运维账号 admin（不绑定日常店铺与仓库业务），请退出后使用企业管理员主账号 jsh 或员工子账号登录。"
      />

      <el-main class="app-main">
        <component :is="currentViewComponent" :key="componentKey" />
      </el-main>
    </el-container>

    <!-- 手机端抽屉菜单 -->
    <el-drawer v-model="mobileDrawer" direction="ltr" size="210px" :with-header="false">
      <div class="mobile-drawer-body">
        <div class="logo-box">
          <span class="logo-icon">🚀</span>
          <span class="logo-title">速卖通全托管</span>
        </div>
        <el-menu :default-active="activeView" class="aside-menu" @select="(idx) => { handleSelectView(idx); mobileDrawer = false }">
          <el-menu-item v-for="item in menuItems" :key="item.key" :index="item.key">
            <span>{{ item.label }}</span>
          </el-menu-item>
        </el-menu>
      </div>
    </el-drawer>

    <!-- 正版授权管理与激活弹窗 -->
    <LicenseModal
      v-model:visible="licenseModalVisible"
      :license="licenseStatus"
      @activated="handleLicenseActivated"
    />

    <!-- 一键修改当前账号密码弹窗 -->
    <el-dialog v-model="changePwdVisible" title="🔑 修改登录密码（BCrypt 安全加密）" width="420px">
      <el-form :model="pwdForm" label-width="88px" size="default">
        <el-form-item label="当前账号">
          <el-input :model-value="currentUser.loginName || currentUser.username" disabled />
        </el-form-item>
        <el-form-item label="原密码">
          <el-input v-model="pwdForm.old_password" type="password" show-password placeholder="请输入当前原密码" />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="pwdForm.new_password" type="password" show-password placeholder="至少 6 位，禁止设为 123456" />
        </el-form-item>
        <el-form-item label="确认新密码">
          <el-input v-model="pwdForm.confirm_password" type="password" show-password placeholder="再次输入新密码" @keyup.enter="submitChangePwd" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="changePwdVisible = false">取消</el-button>
        <el-button type="primary" :loading="pwdSubmitting" @click="submitChangePwd">确认修改</el-button>
      </template>
    </el-dialog>
  </el-container>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted } from 'vue'
import axios from 'axios'
import { ElMessage, ElMessageBox } from 'element-plus'

import PortalLogin from './components/PortalLogin.vue'
import LicenseModal from './components/LicenseModal.vue'
import { AE_PLUGIN_MENUS, AE_PLUGIN_VIEWS } from '@ae-plugin'
import ErpBridgeView from './views/ErpBridgeView.vue'
import { clearSharedAuth, getSharedAccessToken, getSharedUserInfo, saveSharedAuth } from './utils/auth'

const menuItems = [
  ...AE_PLUGIN_MENUS,
  { key: 'erp_bridge', label: 'ERP 联动与运维', icon: 'Connection' },
]

const isAuthenticated = ref(Boolean(getSharedAccessToken()))
const currentUser = ref(getSharedUserInfo())
const appMode = ref('desktop')
const licenseMode = ref('desktop')

const activeView = ref(menuItems[0]?.key || 'erp_bridge')
const mobileDrawer = ref(false)
const isMobile = ref(window.innerWidth < 768)

const licenseModalVisible = ref(false)
const licenseStatus = ref({
  valid: true,
  plan: 'TRIAL',
  plan_name: '授权检查中',
  days_remaining: 30,
  expire_at_str: '',
  max_shops: 1,
  max_users: 2,
  used_shops: 0,
  remaining_shops: 1,
  machine_id: '',
  is_trial: true,
})

const viewNonce = ref(0)
const componentKey = computed(() => `${activeView.value}-${viewNonce.value}`)

const currentViewComponent = computed(() => {
  const map = {
    ...AE_PLUGIN_VIEWS,
    erp_bridge: ErpBridgeView,
  }
  return map[activeView.value] || (menuItems[0] && map[menuItems[0].key]) || ErpBridgeView
})

function handleResize() {
  isMobile.value = window.innerWidth < 768
}

function handleSelectView(index) {
  activeView.value = index
}

async function verifySessionOnBoot() {
  const token = getSharedAccessToken()
  if (!token) {
    isAuthenticated.value = false
    return
  }
  try {
    const res = await axios.get('/api/auth/me')
    if (res.data?.user?.valid) {
      isAuthenticated.value = true
      currentUser.value = res.data.user
      saveSharedAuth(token, {
        id: res.data.user.userId,
        loginName: res.data.user.loginName,
        username: res.data.user.username,
        tenantId: res.data.user.tenantId,
      })
      appMode.value = res.data.app_mode || 'desktop'
      licenseMode.value = res.data.license_mode || 'desktop'
      fetchLicenseStatus()
    } else {
      isAuthenticated.value = false
    }
  } catch (err) {
    const status = err?.response?.status
    const licData = err?.response?.data?.license
    if (status === 403 && licData) {
      isAuthenticated.value = true
      licenseStatus.value = licData
      licenseModalVisible.value = true
    } else if (status === 401 || !status) {
      clearSharedAuth()
      isAuthenticated.value = false
    }
  }
}

const changePwdVisible = ref(false)
const pwdSubmitting = ref(false)
const pwdForm = reactive({ old_password: '', new_password: '', confirm_password: '' })

function openChangePwd() {
  pwdForm.old_password = ''
  pwdForm.new_password = ''
  pwdForm.confirm_password = ''
  changePwdVisible.value = true
}

async function submitChangePwd() {
  if (!pwdForm.old_password || !pwdForm.new_password) {
    ElMessage.warning('请填写原密码与新密码')
    return
  }
  if (pwdForm.new_password.length < 6) {
    ElMessage.warning('新密码长度至少为 6 位')
    return
  }
  if (pwdForm.new_password !== pwdForm.confirm_password) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  pwdSubmitting.value = true
  try {
    await axios.post('/api/auth/change-password', {
      old_password: pwdForm.old_password,
      new_password: pwdForm.new_password,
    })
    ElMessage.success('密码已更新并采用 BCrypt 加密保存，下次请使用新密码登录')
    changePwdVisible.value = false
  } catch (err) {
    ElMessage.error(err?.response?.data?.detail || '修改密码失败')
  } finally {
    pwdSubmitting.value = false
  }
}

function onLoginSuccess({ user, pwdSimple }) {
  currentUser.value = user
  isAuthenticated.value = true
  verifySessionOnBoot()
  if (pwdSimple) {
    ElMessageBox.confirm(
      '检测到当前账号仍在使用出厂默认弱密码（123456）。为了避免局域网或公网环境被他人试出，强烈建议立即修改密码！',
      '安全提醒：请修改初始密码',
      { confirmButtonText: '立即修改密码', cancelButtonText: '稍后再改', type: 'warning' }
    ).then(() => {
      openChangePwd()
    }).catch(() => {})
  }
}

async function handleLogout() {
  try {
    await axios.post('/api/auth/logout')
  } catch {}
  clearSharedAuth()
  isAuthenticated.value = false
}

async function fetchLicenseStatus() {
  if (licenseMode.value === 'off') return
  try {
    const res = await axios.get('/api/license/status')
    licenseStatus.value = res.data
    if (!res.data?.valid) {
      licenseModalVisible.value = true
    }
  } catch (err) {
    console.error('License status fetch error:', err)
  }
}

function handleLicenseActivated(newStatus) {
  licenseStatus.value = newStatus
  viewNonce.value += 1
}

function onLicenseRequired(ev) {
  if (ev?.detail) licenseStatus.value = ev.detail
  licenseModalVisible.value = true
}

function openLicenseModal() {
  fetchLicenseStatus()
  licenseModalVisible.value = true
}

function onAuthRequired() {
  isAuthenticated.value = false
}

onMounted(() => {
  window.addEventListener('resize', handleResize)
  window.addEventListener('cs-auth-required', onAuthRequired)
  window.addEventListener('ae-license-required', onLicenseRequired)
  window.addEventListener('ae-license-upgrade', openLicenseModal)
  window.addEventListener('ae-shops-updated', fetchLicenseStatus)
  verifySessionOnBoot()
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  window.removeEventListener('cs-auth-required', onAuthRequired)
  window.removeEventListener('ae-license-required', onLicenseRequired)
  window.removeEventListener('ae-license-upgrade', openLicenseModal)
  window.removeEventListener('ae-shops-updated', fetchLicenseStatus)
})
</script>

<style scoped>
.app-layout {
  height: 100vh;
  overflow: hidden;
  background-color: #f0f2f5;
}
.app-aside,
.mobile-drawer-body {
  background-color: #ffffff;
  color: rgba(0, 0, 0, 0.85);
  border-right: 1px solid #f0f0f0;
  display: flex;
  flex-direction: column;
  height: 100%;
  box-shadow: 2px 0 8px 0 rgba(29, 35, 41, 0.05);
}
.logo-box {
  height: 59px;
  padding: 0 14px;
  background-color: #1890ff;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.logo-icon {
  font-size: 20px;
}
.logo-title {
  font-size: 16px;
  font-weight: 700;
  color: #ffffff;
  letter-spacing: 0.3px;
  white-space: nowrap;
}
.aside-menu {
  background-color: #ffffff;
  border-right: none;
  flex: 1;
  overflow-y: auto;
  padding-top: 6px;
}
:deep(.el-menu-item) {
  color: rgba(0, 0, 0, 0.72);
  height: 42px;
  line-height: 42px;
  font-size: 14px;
  margin: 2px 0;
  padding-left: 18px !important;
}
:deep(.el-menu-item:hover) {
  background-color: #f5f9ff;
  color: #1890ff;
}
:deep(.el-menu-item.is-active) {
  background-color: #e6f7ff !important;
  color: #1890ff !important;
  font-weight: 600;
  border-right: 3px solid #1890ff;
}
.aside-footer {
  padding: 10px 14px;
  border-top: 1px solid #f0f0f0;
}
.db-pill {
  font-size: 12px;
  color: rgba(0, 0, 0, 0.45);
  display: flex;
  align-items: center;
  gap: 6px;
}
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background-color: #52c41a;
}
.main-container {
  background-color: #f0f2f5;
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.top-header {
  background-color: #1890ff;
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 18px;
  box-shadow: 0 1px 4px rgba(0, 21, 41, 0.08);
  flex-shrink: 0;
}
.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
}
.mobile-menu-btn {
  color: #fff !important;
  font-size: 18px;
  padding: 0 4px !important;
}
.header-subtitle {
  font-size: 14px;
  font-weight: 500;
  color: rgba(255, 255, 255, 0.94);
}
.header-right {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 13px;
}
.header-license-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 10px;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  background: rgba(255, 255, 255, 0.18);
  color: #ffffff;
  transition: background 0.2s;
}
.header-license-pill:hover {
  background: rgba(255, 255, 255, 0.28);
}
.header-license-pill.lic-err {
  background: #ff4d4f;
}
.header-license-pill.lic-trial {
  background: rgba(250, 173, 20, 0.9);
}
.lic-sep {
  opacity: 0.75;
}
.header-user {
  color: rgba(255, 255, 255, 0.92);
}
.header-action-link {
  background: transparent;
  border: none;
  color: #ffffff;
  font-size: 13px;
  cursor: pointer;
  padding: 2px 4px;
}
.header-action-link:hover {
  text-decoration: underline;
}
.app-main {
  padding: 12px 16px;
  flex: 1;
  overflow-y: auto;
  min-height: 0;
}
</style>
