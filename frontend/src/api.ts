export const typeNames: Record<string, string> = { paper: '论文', patent: '专利', project: '科研项目', award: '获奖' }
export const detailNames: Record<string, string> = {
  doi: 'DOI', source_identifiers: '来源标识', journal_or_conference: '期刊或会议', publication_date: '发表日期',
  volume: '卷', issue: '期', pages: '页码', publication_type: '论文类型', patent_no: '专利号',
  application_no: '申请号', publication_no: '公开号', country_region: '国家或地区', patent_type: '专利类型',
  application_date: '申请日期', grant_date: '授权日期', classification_codes: '分类号', applicant_names: '申请人',
  legal_status: '法律状态', status_observed_at: '状态观测时间', approval_no: '项目批准号',
  project_category: '项目类别', funding_body: '资助主体', funding_amount: '公开经费', funding_currency: '币种',
  host_institution_names: '依托机构', principal_source_name: '来源负责人', start_date: '开始日期',
  end_date: '结束日期', project_status: '项目状态', award_name: '奖项名称', award_level: '获奖等级',
  award_year: '获奖年度', awarding_body: '颁奖主体', certificate_or_notice_no: '证书或公告号',
  awarded_work_name: '获奖成果', recipient_institution_names: '完成单位',
}
export interface Achievement {
  excerpt?: string | null
  id: string
  title: string
  achievement_type: string
  year: number | null
  synthetic: boolean
  version: string
  updated_at: string
  open_access_status: string
}
export interface Detail extends Achievement {
  fields?: string[]
  abstract: string | null
  type_details: Record<string, unknown>
  authors: { id: string; name: string; order: number | null; role: string }[]
  sources: { name: string; url: string | null; ingested_at: string }[]
}
export interface Statistics {
  total: number
  by_type: Record<string, number>
  by_year: { year: number; count: number }[]
  by_field: { key: string; label: string; count: number }[]
  definition: string
  generated_at: string
}
export interface ProfileExtras {
  avatar: string; organization: string; position: string
  email: string; phone: string; showContact: boolean
}
export interface PublicScholar {
  profile?: ProfileExtras
  id: string; name: string; items: Achievement[]; portal_id: string; claimed: boolean
  public_bio: string | null; interests: string[]; homepage_url: string | null
}
export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message) }
}

async function checked(path: string, options: RequestInit): Promise<Response> {
  const response = await fetch('/api' + path, { ...options, credentials: 'same-origin' })
  if (!response.ok) {
    let message = '请求失败，请确认本地服务已启动'
    try {
      const data = await response.json()
      if (typeof data.detail === 'string') message = data.detail
    } catch { /* retain the readable fallback */ }
    const trace = response.headers.get('X-Trace-Id')
    if (response.status >= 500 && trace) message += '，请稍后重试。追踪号 ' + trace
    throw new ApiError(message, response.status)
  }
  return response
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  return (await checked(path, options)).json()
}

// 只合并仍在传输的公开统计，完成或失败后立即释放。可取消请求不能共享。
const pendingStats = new Map<string, Promise<unknown>>()
export function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  if (signal || (path !== '/statistics' && path !== '/statistics/institutions')) {
    return request<T>(path, { signal })
  }
  const pending = pendingStats.get(path)
  if (pending) return pending as Promise<T>
  const result = request<T>(path).finally(() => pendingStats.delete(path))
  pendingStats.set(path, result)
  return result
}

export function write<T>(path: string, body: unknown, csrf?: string, method = 'POST'): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', 'X-AASP-Client': 'web' }
  if (csrf) headers['X-CSRF-Token'] = csrf
  return request<T>(path, { method, headers, body: JSON.stringify(body) })
}

export async function readPaper(id: string, csrf: string, signal: AbortSignal,
  onChunk: (text: string, cached: boolean) => void) {
  const response = await checked('/me/ai/papers/' + id, {
    method: 'POST', signal, headers: { 'X-AASP-Client': 'web', 'X-CSRF-Token': csrf },
  })
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader()
  if (!reader) throw new Error()
  let buffer = ''
  try {
    while (true) {
      const part = await reader.read()
      if (part.done) throw new Error()
      buffer += part.value
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line.startsWith('data:')) continue
        const data = JSON.parse(line.slice(5))
        if (data.error) throw new ApiError(data.error, 503)
        if (data.done) return
        if (data.text) onChunk(data.text, !!data.cached)
      }
    }
  } finally { await reader.cancel() }
}

export interface FullText {
  pdf: boolean
  source: string | null
  html: string | null
  license: string | null
}
export async function paperFile(path: string, signal: AbortSignal) {
  const res = await checked(path + '/pdf', { signal })
  if (!res.headers.get('content-type')?.includes('application/pdf')) throw new Error()
  return res.blob()
}
