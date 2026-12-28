import type { LocationQuery } from 'vue-router'
import type { Achievement } from './api'

export function publicUrl(value: string | null) {
  if (!value || !URL.canParse(value)) return
  const url = new URL(value)
  if (url.protocol === 'https:' && !url.username && !url.password) return url.href
}

export function updated(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '时间未知' : date.toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  })
}

export const accessNames: Record<string, string> = {
  OPEN: '开放获取', CLOSED: '非开放获取', UNKNOWN: '开放状态未知',
}

// 查询条件可包含重复的领域编号。只在公开页面之间传递检索页支持的参数。
export function searchQuery(query: LocationQuery) {
  const filters: LocationQuery = {}
  for (const key of ['q', 'include_secondary', 'institution', 'source', 'achievement_type', 'field_id', 'year', 'open_access', 'sort', 'page']) {
    if (query[key] !== undefined) filters[key] = query[key]
  }
  return filters
}

export function detailLink(item: Achievement, query: LocationQuery) {
  return { name: 'detail', params: { id: item.id }, query: searchQuery(query) }
}

export function fragments(text: string, query: LocationQuery) {
  const q = typeof query.q === 'string' ? query.q.trim() : ''
  if (!q || q.length > 200) return [text]
  const escaped = q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return text.split(new RegExp('(' + escaped + ')', 'gi'))
}
