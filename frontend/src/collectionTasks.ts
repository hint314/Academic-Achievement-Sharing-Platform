import { get, write } from './api'

export const statusNames = {
  PENDING: '待执行', RUNNING: '运行中', PAUSED: '已暂停', RETRYING: '重试中',
  SUCCEEDED: '已完成', FAILED: '失败', STOPPED: '已停止',
} as const
export type TaskStatus = keyof typeof statusNames
export const actionNames = { pauses: '暂停', resumptions: '恢复', stops: '停止', retries: '重试' }
export type TaskAction = keyof typeof actionNames

export const actions: Record<TaskStatus, TaskAction[]> = {
  PENDING: ['stops'], RUNNING: ['pauses', 'stops'], PAUSED: ['resumptions', 'stops'],
  RETRYING: ['pauses', 'stops'], FAILED: ['retries'], SUCCEEDED: [], STOPPED: [],
}

export interface CollectionTask {
  task_id: string
  status: TaskStatus
  processed: number
  total: number | null
  error_code: string | null
  source_id?: string
  run_id?: string
  version?: string
  progress?: { published: number; unchanged: number; review_required: number; failed: number }
}
export interface CollectionSource { source_id: string; name: string }
export interface TaskInput {
  source_id: string
  request_key: string
  parameters: { query: string; limit: number }
}

export function needsUpdate(task: CollectionTask) {
  return ['PENDING', 'RUNNING', 'RETRYING'].includes(task.status)
}

export function pollSeconds(failures: number) {
  return Math.min(60, 3 * 2 ** failures)
}

// 只在当前标签页按账号保存筛选，不缓存任务数据。
export function readFilters(account: string) {
  try {
    const saved = JSON.parse(sessionStorage.getItem('collection.filters.' + account) ?? '{}')
    return {
      source: typeof saved.source === 'string' ? saved.source : '',
      status: typeof saved.status === 'string' && Object.hasOwn(statusNames, saved.status) ? saved.status : '',
    }
  } catch { return { source: '', status: '' } }
}

export function saveFilters(account: string, source: string, status: string) {
  const key = 'collection.filters.' + account
  try {
    if (source || status) sessionStorage.setItem(key, JSON.stringify({ source, status }))
    else sessionStorage.removeItem(key)
  } catch { /* 存储受限时仍允许在当前页面筛选。 */ }
}

export function taskHint(task: CollectionTask) {
  if (task.error_code === 'RECORD_INVALID') return '部分记录导入失败，请在详情核对失败条数并检查原始数据。'
  if (task.error_code === 'SOURCE_DISABLED') return '来源已停用或许可已变更，请先核对来源状态。'
  if (task.error_code === 'RATE_LIMITED') return '来源限流，请等待访问额度恢复。'
  if (task.error_code === 'TIMEOUT') return '来源响应超时，请稍后查看任务状态。'
  if (task.status === 'FAILED') return '采集失败，请核对来源和参数后重试。'
  return task.error_code ? '请根据任务编号和错误码检查采集日志。' : ''
}

// 列表和来源的响应结构仅在此处适配。
const path = '/admin/collection-tasks'
export const collectionTasksApi = {
  async sources() {
    return (await get<{ items: CollectionSource[] }>('/admin/collection-sources')).items
  },
  async list() {
    return (await get<{ items: CollectionTask[] }>(path)).items
  },
  detail(id: string) {
    return get<CollectionTask>(path + '/' + encodeURIComponent(id))
  },
  create(input: TaskInput, csrf: string) {
    return write<CollectionTask>(path, input, csrf)
  },
  command(id: string, action: TaskAction, version: string, csrf: string) {
    return write<CollectionTask>(path + '/' + encodeURIComponent(id) + '/' + action, {
      expected_version: version, command_key: crypto.randomUUID(),
    }, csrf)
  },
}
export type CollectionTasksApi = typeof collectionTasksApi
