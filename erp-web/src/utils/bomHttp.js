import Vue from 'vue'
import axios from 'axios'
import { ACCESS_TOKEN } from '@/store/mutation-types'

export const bomHttp = axios.create({ timeout: 90000 })

bomHttp.interceptors.request.use(config => {
  const token = Vue.ls.get(ACCESS_TOKEN) || localStorage.getItem('cs_access_token')
  if (token) {
    config.headers = config.headers || {}
    config.headers['X-Access-Token'] = token
  }
  return config
})

export function bomErrMsg (err, fallback) {
  return (err && err.response && err.response.data && err.response.data.detail) || fallback || '操作失败'
}

export function fmtBomNum (val, digits) {
  const n = Number(val || 0)
  return isNaN(n) ? '0.0000' : n.toFixed(digits !== undefined ? digits : 4)
}

export function triggerBlobDownload (blobData, filename) {
  const blob = new Blob([blobData], {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  })
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  window.URL.revokeObjectURL(url)
}
