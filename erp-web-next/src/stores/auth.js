import { reactive } from 'vue'
import md5 from 'blueimp-md5'
import { erpHttp, apiHttp, getToken, setSession, clearSession, getSavedUser } from '@/api/http'

export const authState = reactive({
  token: getToken(),
  user: getSavedUser(),
  menus: [],
  permsLoaded: false,
  isAdmin: false,
  menuNumbers: [],
  btnMap: {}
})

let _permPromise = null

export async function loadPermissions(force = false) {
  if (!getToken()) return
  if (authState.permsLoaded && !force) return
  if (_permPromise && !force) return _permPromise
  _permPromise = apiHttp
    .get('/erp-v2/auth/permissions')
    .then((res) => {
      authState.isAdmin = Boolean(res?.is_admin)
      authState.menuNumbers = Array.isArray(res?.menu_numbers) ? res.menu_numbers : []
      authState.btnMap = res?.btn_map && typeof res.btn_map === 'object' ? res.btn_map : {}
      authState.permsLoaded = true
    })
    .catch(() => {
      authState.permsLoaded = true
    })
    .finally(() => {
      _permPromise = null
    })
  return _permPromise
}

export function hasMenuPrefix(prefix) {
  if (!prefix) return true
  if (!authState.permsLoaded) return true
  if (authState.isAdmin) return true
  const list = Array.isArray(prefix) ? prefix : [prefix]
  return list.some((p) => authState.menuNumbers.some((n) => String(n).startsWith(String(p))))
}

export function hasBtnPerm(prefix, btnCode = '') {
  if (!prefix) return true
  if (!authState.permsLoaded) return true
  if (authState.isAdmin) return true
  const matchedMenus = authState.menuNumbers.filter((n) => String(n).startsWith(String(prefix)))
  if (!matchedMenus.length) return false
  if (!btnCode) return true
  // 若角色配置了细粒度 btn_str，则严格按 btnCode 校验；若未配置按钮位但授予了菜单，默认放行该菜单基础操作
  const hasAnyBtnCfg = matchedMenus.some((m) => Array.isArray(authState.btnMap[m]) && authState.btnMap[m].length > 0)
  if (!hasAnyBtnCfg) return true
  return matchedMenus.some((m) => (authState.btnMap[m] || []).includes(String(btnCode)))
}

export async function loginWithPassword(loginName, password) {
  const res = await erpHttp.post('/user/login', {
    loginName: loginName.trim(),
    password: md5(password)
  })
  if (!res || res.code !== 200 || !res.data?.token) {
    throw new Error(res?.data?.message || res?.message || '用户名或密码错误')
  }
  const { token, user } = res.data
  authState.token = token
  authState.user = user || { loginName, username: loginName }
  authState.permsLoaded = false
  setSession(token, authState.user)
  await loadPermissions(true)
  return res.data
}

export async function logoutSession() {
  try {
    await erpHttp.get('/user/logout')
  } catch {
    // ignore network errors on logout
  }
  authState.token = ''
  authState.user = null
  authState.menus = []
  authState.permsLoaded = false
  authState.isAdmin = false
  authState.menuNumbers = []
  authState.btnMap = {}
  clearSession()
}
