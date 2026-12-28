import axios from 'axios'
import { ElMessage } from 'element-plus'

const TOKEN_KEY = 'cs_erp_next_token'
const USER_KEY = 'cs_erp_next_user'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function setSession(token, user) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user))
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}

export function getSavedUser() {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

function attachInterceptors(instance) {
  instance.interceptors.request.use((config) => {
    const token = getToken()
    if (token) {
      config.headers['X-Access-Token'] = token
    }
    return config
  })

  instance.interceptors.response.use(
    (res) => res.data,
    (err) => {
      const status = err?.response?.status
      const detail =
        err?.response?.data?.detail ||
        err?.response?.data?.message ||
        err?.response?.data?.data?.message ||
        err?.message ||
        '请求失败'
      if (status === 401) {
        clearSession()
        if (!window.location.hash.includes('/login')) {
          ElMessage.warning('登录已过期，请重新登录')
          window.location.hash = '#/login'
        }
      }
      return Promise.reject(new Error(typeof detail === 'string' ? detail : JSON.stringify(detail)))
    }
  )
  return instance
}

/** Java jshERP native REST API (/dev/jshERP-boot) */
export const erpHttp = attachInterceptors(
  axios.create({
    baseURL: '/dev/jshERP-boot',
    timeout: 30000
  })
)

/** Python FastAPI gateway & V2 domain/BOM/Finance REST API (/api) */
export const apiHttp = attachInterceptors(
  axios.create({
    baseURL: '/api',
    timeout: 30000
  })
)

export function fmtMoney(val, digits = 2) {
  const n = Number(val || 0)
  return Number.isFinite(n) ? n.toFixed(digits) : (0).toFixed(digits)
}

export function fmtNum(val, digits = 0) {
  const n = Number(val || 0)
  if (!Number.isFinite(n)) return '0'
  return digits > 0 ? n.toFixed(digits) : String(Math.round(n))
}
