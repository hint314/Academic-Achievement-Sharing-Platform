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

export function detailLink(item: Achievement, query: LocationQuery) {
  const { from: _from, ...filters } = query
  return { name: 'detail', params: { id: item.id }, query: filters }
}
