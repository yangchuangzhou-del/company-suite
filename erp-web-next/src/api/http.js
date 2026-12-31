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

const inFlightWrites = new Set()

function _writeKey(config) {
  const m = String(config?.method || 'get').toUpperCase()
  if (m === 'GET' || m === 'HEAD' || m === 'OPTIONS') return ''
  if (config?.data instanceof FormData) return ''
  const url = `${config?.baseURL || ''}${config?.url || ''}`
  let body = ''
  try {
    body = typeof config?.data === 'string' ? config.data : JSON.stringify(config?.data || {})
  } catch {
    body = ''
  }
  return `${m}:${url}:${body}`
}

function attachInterceptors(instance) {
  instance.interceptors.request.use((config) => {
    const token = getToken()
    if (token) {
      config.headers['X-Access-Token'] = token
    }
    const wk = _writeKey(config)
    if (wk) {
      if (inFlightWrites.has(wk)) {
        return Promise.reject(new Error('操作正在处理中，请勿重复点击'))
      }
      inFlightWrites.add(wk)
      config._writeKey = wk
    }
    return config
  })

  instance.interceptors.response.use(
    (res) => {
      if (res?.config?._writeKey) inFlightWrites.delete(res.config._writeKey)
      return res.data
    },
    (err) => {
      if (err?.config?._writeKey) inFlightWrites.delete(err.config._writeKey)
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

export function roundDec(val, scale = 6) {
  const n = Number(val)
  if (!Number.isFinite(n)) return 0
  const factor = Math.pow(10, scale)
  return Math.round((n + Math.sign(n) * Number.EPSILON) * factor) / factor
}

export function sumDec(values = [], scale = 6) {
  const factor = Math.pow(10, scale)
  let totalInt = 0
  for (const v of values) {
    const n = Number(v || 0)
    if (Number.isFinite(n)) {
      totalInt += Math.round((n + Math.sign(n) * Number.EPSILON) * factor)
    }
  }
  return totalInt / factor
}

export function fmtMoney(val, digits = 6) {
  const n = roundDec(val || 0, 6)
  if (!Number.isFinite(n)) return (0).toFixed(6)
  return n.toFixed(6)
}

export const fmtSmartMoney = fmtMoney

export function fmtNum(val, digits = 0) {
  const n = Number(val || 0)
  if (!Number.isFinite(n)) return '0'
  return digits > 0 ? n.toFixed(digits) : String(Math.round(n))
}
