import { get, type Achievement } from './api'

type Page = { items: Achievement[]; total: number; partial?: boolean }

// 线上接口只接受单年。按年份顺序逐段取数，跨年时补齐当前页，不把当前页的命中数当成全库总数。
export async function searchPage(params: URLSearchParams, signal: AbortSignal): Promise<Page> {
  const read = (query: URLSearchParams) => get<Page>('/achievements?' + query, signal)
  if (!params.has('year_from') && !params.has('year_to')) return read(params)
  const start = Number(params.get('year_from'))
  const end = Number(params.get('year_to'))
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 1900 ||
    end > new Date().getFullYear() + 1 || start > end) throw new Error('年份范围无效')
  const order = params.get('sort') === 'oldest' ? 1 : -1
  const size = 10
  let offset = (Number(params.get('page') || 1) - 1) * size
  const query = new URLSearchParams(params)
  query.delete('year_from')
  query.delete('year_to')
  query.set('sort', order === 1 ? 'oldest' : 'newest')
  query.set('page_size', '100')
  query.set('page', '1')
  // 小结果集只请求一次，也避免跨度大、无匹配时逐年空查。
  const whole = await read(query)
  if (whole.total <= whole.items.length) {
    const hits = whole.items.filter(row => row.year !== null && row.year >= start && row.year <= end)
    return { items: hits.slice(offset, offset + size), total: hits.length }
  }
  let total = 0
  const items: Achievement[] = []
  query.set('page_size', String(size))
  const first = whole.items[0]?.year
  if (first == null) return { items, total }
  const from = order === 1 ? Math.max(first, start) : Math.min(first, end)
  const last = order === 1 ? end : start
  for (let year = from; year >= start && year <= end && !signal.aborted; year += order) {
    query.set('year', String(year))
    query.set('page', '1')
    let result = await read(query)
    total += result.total
    if (offset >= result.total) {
      offset -= result.total
      continue
    }
    if (items.length === size) return { items, total, partial: year !== last }
    let page = Math.floor(offset / size) + 1
    while (items.length < size && offset < result.total && !signal.aborted) {
      if (page > 1) {
        query.set('page', String(page))
        result = await read(query)
      }
      const chunk = result.items.slice(offset % size, offset % size + size - items.length)
      if (!chunk.length) throw new Error('分页数据发生变化')
      items.push(...chunk)
      offset += chunk.length
      page++
    }
    if (items.length === size && offset < result.total) return { items, total, partial: year !== last }
    offset = 0
    if (total === whole.total) break
    if (items.length === size && year === last) break
  }
  return { items, total }
}
