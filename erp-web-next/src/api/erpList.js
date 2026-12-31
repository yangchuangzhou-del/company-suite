import { erpHttp, apiHttp } from '@/api/http'

/**
 * 统一查询传统 jsh_* 列表并自动解包 { rows, total }：
 * - isValid === '0'（默认）：走原有 /jshERP-boot/{resource}/list
 * - isValid === '1' / 'all'：走 /api/erp-v2/legacy-list/{resource}（严格租户隔离）
 */
export async function fetchLegacyList(resource, params = {}, isValid = '0') {
  const iv = String(isValid ?? '0')
  const raw = (iv === '0' || iv === '')
    ? await erpHttp.get(`/${resource}/list`, { params })
    : await apiHttp.get(`/erp-v2/legacy-list/${resource}`, { params: { ...params, isValid: iv } })
  if (raw && typeof raw === 'object' && raw.data && (Array.isArray(raw.data.rows) || typeof raw.data.total !== 'undefined')) {
    return raw.data
  }
  return raw || { rows: [], total: 0 }
}

export function isRowInvalid(row) {
  if (!row) return false
  return Number(row.is_valid ?? row.isValid ?? 0) === 1 || String(row.deleteFlag ?? row.delete_flag ?? '0') === '1'
}
