<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-head">
        <div class="login-mark">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
            <rect x="3" y="3" width="8" height="8" rx="1.5" fill="currentColor" />
            <rect x="13" y="3" width="8" height="8" rx="1.5" stroke="currentColor" stroke-width="2" />
            <rect x="3" y="13" width="8" height="8" rx="1.5" stroke="currentColor" stroke-width="2" />
            <rect x="13" y="13" width="8" height="8" rx="1.5" fill="currentColor" fill-opacity="0.3" />
          </svg>
        </div>
        <div>
          <h1 class="login-title">景芯智 ERP</h1>
          <p class="login-sub">企业业财与生产协同工作台</p>
        </div>
      </div>

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        @submit.prevent="handleLogin"
      >
        <el-form-item label="账号" prop="loginName">
          <el-input
            v-model="form.loginName"
            placeholder="请输入用户名"
            size="large"
            autocomplete="username"
            @keyup.enter="handleLogin"
          />
        </el-form-item>

        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="请输入密码"
            size="large"
            autocomplete="current-password"
            @keyup.enter="handleLogin"
          />
        </el-form-item>

        <el-button
          type="primary"
          size="large"
          :loading="submitting"
          style="width: 100%; margin-top: 8px; height: 40px;"
          @click="handleLogin"
        >
          登录工作台
        </el-button>
      </el-form>

      <div class="login-foot">
        <span>© 2026 景芯智 ERP</span>
        <span>极简版 v2.0</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { loginWithPassword } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const formRef = ref(null)
const submitting = ref(false)

const form = reactive({
  loginName: '',
  password: ''
})

const rules = {
  loginName: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }]
}

async function handleLogin() {
  if (!formRef.value) return
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  submitting.value = true
  try {
    await loginWithPassword(form.loginName, form.password)
    ElMessage.success('欢迎回来')
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/dashboard'
    router.replace(redirect)
  } catch (e) {
    ElMessage.error(e.message || '登录失败')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #fafafa;
  padding: 24px;
}

.login-card {
  width: 100%;
  max-width: 380px;
  background: #ffffff;
  border: 1px solid #e4e4e7;
  border-radius: 14px;
  padding: 32px 28px 24px;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03), 0 12px 32px rgba(0, 0, 0, 0.04);
}

.login-head {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 26px;
}

.login-mark {
  width: 36px;
  height: 36px;
  border-radius: 9px;
  background: #18181b;
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.login-title {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: #18181b;
}

.login-sub {
  margin: 2px 0 0;
  font-size: 12px;
  color: #71717a;
}

.login-foot {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid #f1f1f4;
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: #a1a1aa;
}
</style>
