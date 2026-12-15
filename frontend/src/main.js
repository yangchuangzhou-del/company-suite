import { createApp } from 'vue'
import axios from 'axios'
import ElementPlus, { ElMessage } from 'element-plus'
import 'element-plus/dist/index.css'
import zhCn from 'element-plus/dist/locale/zh-cn.mjs'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import App from './App.vue'
import { clearSharedAuth, getSharedAccessToken } from './utils/auth'

// 统一附加 SSO Token（自动共享管伊佳 ERP 同域登录态）
axios.interceptors.request.use((config) => {
  const token = getSharedAccessToken()
  if (token) {
    config.headers['X-Access-Token'] = token
  }
  return config
})

// 全局拦截 401 未登录与 403 授权校验
axios.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status
    const data = error?.response?.data
    if (status === 401) {
      clearSharedAuth()
      window.dispatchEvent(new CustomEvent('cs-auth-required'))
    } else if (status === 403 && data) {
      if (data.license_error) {
        window.dispatchEvent(new CustomEvent('ae-license-required', { detail: data.license || { valid: false, status_text: data.detail } }))
      } else if (data.detail) {
        ElMessage.warning(data.detail)
        window.dispatchEvent(new CustomEvent('ae-license-upgrade', { detail: data.detail }))
      }
    }
    return Promise.reject(error)
  }
)

const app = createApp(App)

for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}

app.use(ElementPlus, {
  locale: zhCn,
})

app.mount('#app')
