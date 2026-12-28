import { reactive } from 'vue'
import md5 from 'blueimp-md5'
import { erpHttp, getToken, setSession, clearSession, getSavedUser } from '@/api/http'

export const authState = reactive({
  token: getToken(),
  user: getSavedUser(),
  menus: []
})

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
  setSession(token, authState.user)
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
  clearSession()
}
