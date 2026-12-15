<template>
  <div class="login-wrap">
    <el-card class="login-card" shadow="always">
      <div class="login-header">
        <div class="login-badge">CompanySuite v2.0</div>
        <h2>企业进销存与跨境财务一体平台</h2>
        <p>统一账号登录 · 同时访问 AliExpress 财务核算与 ERP 进销存仓库</p>
      </div>

      <el-form :model="form" @submit.prevent="handleLogin" label-position="top">
        <el-form-item label="登录账号">
          <el-input v-model="form.loginName" placeholder="请输入企业管理员或员工账号（主账号：jsh）" size="large" clearable />
        </el-form-item>

        <el-form-item label="登录密码">
          <el-input v-model="form.password" type="password" show-password placeholder="请输入密码（默认：123456）" size="large" />
        </el-form-item>

        <el-form-item label="图形验证码">
          <div class="captcha-row">
            <el-input v-model="form.code" placeholder="输入右侧验证码" size="large" @keyup.enter="handleLogin" />
            <img v-if="captchaImg" :src="captchaImg" class="captcha-img" @click="loadCaptcha" title="点击刷新验证码" />
            <el-button v-else @click="loadCaptcha" size="large">刷新</el-button>
          </div>
        </el-form-item>

        <el-button type="primary" size="large" :loading="loading" class="login-btn" @click="handleLogin">
          立即登录工作台
        </el-button>
      </el-form>

      <div class="login-tip">
        <span>提示：企业管理员主账号为 <b>jsh</b>（初始密码 <b>123456</b>），员工请使用管理员在系统内开通的子账号登录；<code>admin</code> 仅用于平台维护。</span>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import axios from 'axios'
import md5 from 'blueimp-md5'
import { ElMessage } from 'element-plus'
import { saveSharedAuth } from '../utils/auth'

const emit = defineEmits(['success'])

const loading = ref(false)
const captchaImg = ref('')
const form = reactive({
  loginName: localStorage.getItem('cs_last_login_name') || '',
  password: '',
  code: '',
  uuid: '',
})

async function loadCaptcha() {
  try {
    const res = await axios.get('/api/auth/captcha')
    if (res.data?.code === 200) {
      form.uuid = res.data.data.uuid
      captchaImg.value = res.data.data.base64
    }
  } catch (e) {
    console.error('loadCaptcha failed', e)
  }
}

async function handleLogin() {
  if (!form.loginName.trim() || !form.password) {
    ElMessage.warning('请输入账号和密码')
    return
  }
  loading.value = true
  try {
    const res = await axios.post('/api/auth/login', {
      loginName: form.loginName.trim(),
      password: md5(form.password),
      code: form.code.trim(),
      uuid: form.uuid,
    })
    const body = res.data
    if (body?.code === 200 && body?.data?.msgTip === 'user can login') {
      const { token, user, pwdSimple } = body.data
      saveSharedAuth(token, user)

      if (pwdSimple) {
        ElMessage.warning('检测到当前仍使用初始弱密码，建议进入系统后立即修改密码！')
      } else {
        ElMessage.success('登录成功')
      }
      emit('success', { token, user, pwdSimple: Boolean(pwdSimple) })
    } else {
      const tip = body?.data?.message || body?.data?.msgTip || body?.data || '账号或密码不正确'
      const msgMap = {
        'user is not exist': '账号或密码不正确',
        'user password error': '账号或密码不正确',
        'user is black': '账号已被禁用',
        'tenant is black': '所属租户已被禁用',
        'tenant is expire': '租户试用期已结束',
      }
      ElMessage.error(msgMap[tip] || String(tip))
      form.code = ''
      await loadCaptcha()
    }
  } catch (err) {
    const detail = err?.response?.data?.data?.message || err?.response?.data?.detail || '登录请求失败'
    ElMessage.error(String(detail))
    form.code = ''
    await loadCaptcha()
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadCaptcha()
})
</script>

<style scoped>
.login-wrap {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f0f2f5 radial-gradient(circle at 50% 0%, #e6f7ff 0%, #f0f2f5 65%);
  padding: 16px;
}
.login-card {
  width: 100%;
  max-width: 420px;
  border-radius: 4px;
  border: 1px solid #e8e8e8;
}
.login-header {
  text-align: center;
  margin-bottom: 20px;
}
.login-badge {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 4px;
  background: #e6f7ff;
  color: #1890ff;
  border: 1px solid #91d5ff;
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 10px;
}
.login-header h2 {
  font-size: 20px;
  color: #0f172a;
  margin-bottom: 6px;
}
.login-header p {
  font-size: 12px;
  color: #64748b;
}
.captcha-row {
  display: flex;
  gap: 10px;
  width: 100%;
  align-items: center;
}
.captcha-img {
  height: 40px;
  border-radius: 6px;
  border: 1px solid #e2e8f0;
  cursor: pointer;
  flex-shrink: 0;
}
.login-btn {
  width: 100%;
  margin-top: 8px;
  font-weight: 600;
}
.login-tip {
  margin-top: 16px;
  padding: 10px 12px;
  background: #f8fafc;
  border-radius: 8px;
  font-size: 12px;
  color: #475569;
  line-height: 1.5;
}
</style>
