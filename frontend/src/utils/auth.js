export function readVueLs(key) {
  try {
    const raw = localStorage.getItem(`pro__${key}`)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (parsed && typeof parsed === 'object' && 'value' in parsed) {
      if (parsed.expire && Date.now() > Number(parsed.expire)) {
        localStorage.removeItem(`pro__${key}`)
        return null
      }
      return parsed.value
    }
    return parsed
  } catch {
    return null
  }
}

export function writeVueLs(key, value, ttlMs = 7 * 24 * 60 * 60 * 1000) {
  localStorage.setItem(
    `pro__${key}`,
    JSON.stringify({ value, expire: Date.now() + ttlMs })
  )
}

export function getSharedAccessToken() {
  // 优先读取主系统(景芯智ERP)写入的同域 Access-Token，确保主页面重新登录后新标签页自动同步新 Token
  const erpToken = readVueLs('Access-Token')
  const erpUid = readVueLs('Login_userId')
  const direct = localStorage.getItem('cs_access_token')
  if (erpToken && typeof erpToken === 'string' && erpUid) {
    if (erpToken !== direct) {
      localStorage.setItem('cs_access_token', erpToken)
    }
    return erpToken
  }
  if (direct) return direct
  if (erpToken && typeof erpToken === 'string') {
    localStorage.setItem('cs_access_token', erpToken)
    return erpToken
  }
  return ''
}

export function getSharedUserInfo() {
  try {
    const direct = localStorage.getItem('cs_user_info')
    if (direct) {
      const parsed = JSON.parse(direct)
      if (parsed && (parsed.loginName || parsed.username || parsed.id)) {
        return parsed
      }
    }
  } catch {}
  const erpUser = readVueLs('Login_Userinfo')
  if (erpUser && typeof erpUser === 'object') {
    localStorage.setItem('cs_user_info', JSON.stringify(erpUser))
    return erpUser
  }
  return {}
}

export function saveSharedAuth(token, user) {
  const uid = user?.id ?? user?.userId
  const uname = user?.username || user?.loginName || ''
  localStorage.setItem('cs_access_token', token)
  localStorage.setItem('cs_user_info', JSON.stringify(user))
  localStorage.setItem('cs_last_login_name', user?.loginName || '')
  writeVueLs('Access-Token', token)
  if (uid != null) {
    writeVueLs('Login_userId', uid)
  }
  writeVueLs('Login_loginName', user?.loginName || '')
  writeVueLs('Login_Username', uname)
  writeVueLs('Login_Userinfo', { ...user, id: uid })
}

export function clearSharedAuth() {
  localStorage.removeItem('cs_access_token')
  localStorage.removeItem('cs_user_info')
  localStorage.removeItem('pro__Access-Token')
  localStorage.removeItem('pro__Login_userId')
  localStorage.removeItem('pro__Login_loginName')
  localStorage.removeItem('pro__Login_Username')
  localStorage.removeItem('pro__Login_Userinfo')
}
