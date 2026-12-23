import { get, write } from './api'

export const reviewStatusNames = {
  REVIEW_REQUIRED: '待复核',
  PASSED: '已批准',
  REJECTED: '已驳回',
} as const
export type ReviewStatus = keyof typeof reviewStatusNames

export const reviewKindNames = {
  CANDIDATE_DUPLICATE: '候选重复',
  SOURCE_CHANGE: '来源变更',
} as const
export type ReviewKind = keyof typeof reviewKindNames

export const reviewIssueNames: Record<string, string> = {
  CANDIDATE_DUPLICATE: '稳定标识命中已有成果',
  SOURCE_CHANGED_REVIEW_REQUIRED: '来源内容发生变化',
  TITLE_INVALID: '题名不符合规则',
  YEAR_INVALID: '年份不符合规则',
  DATE_INVALID: '出版日期无效或与年份不一致',
  URL_INVALID: '来源链接无效或未使用 HTTPS',
  SENSITIVE_FIELD: '来源包含敏感字段',
  ID_INVALID: '标识符格式无效',
  CLASSIFICATION_REQUIRED: '缺少领域分类',
  TYPE_REVIEW_REQUIRED: '类型需要复核',
}

export const blockingReasonNames: Record<string, string> = {
  ALREADY_DECIDED: '该记录已经完成复核。',
  UNSUPPORTED_REVIEW: '该问题不属于去重与来源变更复核。',
  REVIEW_STALE: '已有更新的来源修订，这条旧记录不能批准。',
  SOURCE_NOT_APPROVED: '来源已停用或许可未批准，当前不能批准。',
  TARGET_MISSING: '没有找到可更新的规范成果。',
  TARGET_MERGED: '目标成果已经合并，当前不能批准。',
  MAPPING_CONFLICT: '来源记录已经关联其他成果，请重新核对。',
  PROPOSAL_INVALID: '来源变更未通过质量检查，请核对问题明细。',
}

export interface ReviewAchievement {
  id: string
  title: string
  year: number | null
  achievement_type: string
  publication_status: string
  version: string
  updated_at: string
}

export interface ReviewDetail {
  id: string
  status: ReviewStatus
  version: string
  kind: ReviewKind
  issues: string[]
  proposed: Record<string, unknown>
  current: ReviewAchievement | null
  source_id: string
  source_name: string
  source_external_id: string
  source_url: string | null
  source_revision_id: string
  created_at: string
  reviewed_by: string | null
  reviewed_at: string | null
  review_reason: string | null
  approvable: boolean
  blocking_reasons: string[]
  protected_fields: string[]
}

export type ReviewField = 'title' | 'year'
export type ReviewFieldValue = string | number | null

export interface ReviewFieldDifference {
  field: ReviewField
  label: string
  before: ReviewFieldValue
  after: ReviewFieldValue
  changed: boolean
  protected: boolean
  will_apply: boolean
}

function fieldValue(value: unknown): ReviewFieldValue {
  if (value === null || value === undefined) return null
  if (typeof value === 'string' || typeof value === 'number') return value
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

export function reviewFieldDifferences(review: ReviewDetail): ReviewFieldDifference[] {
  const definitions: { field: ReviewField; label: string; current: unknown }[] = [
    { field: 'title', label: '题名', current: review.current?.title },
    { field: 'year', label: '年份', current: review.current?.year },
  ]
  return definitions.filter(item => Object.hasOwn(review.proposed, item.field)).map(item => {
    const before = fieldValue(item.current)
    const after = fieldValue(review.proposed[item.field])
    const changed = !Object.is(before, after)
    const protectedField = review.protected_fields.includes(item.field)
    return {
      field: item.field, label: item.label, before, after, changed, protected: protectedField,
      // 候选重复只增加来源映射；来源变更才可能修改规范字段。
      will_apply: review.kind === 'SOURCE_CHANGE' && review.approvable && changed && !protectedField,
    }
  })
}

export interface ReviewPage {
  items: ReviewDetail[]
  total: number
  page: number
  page_size: number
}

export interface ReviewReceipt {
  id: string
  status: 'PASSED' | 'REJECTED'
  version: string
}

export interface ReviewListOptions {
  status?: ReviewStatus | ''
  kind?: ReviewKind | ''
  page?: number
  page_size?: number
}

export interface ReviewDecision {
  command_key: string
  expected_version: string
  action: 'approve' | 'reject'
  reason: string
}

const path = '/admin/reviews'
export const reviewsApi = {
  list(options: ReviewListOptions = {}) {
    const query = new URLSearchParams()
    if (options.status) query.set('status', options.status)
    if (options.kind) query.set('kind', options.kind)
    query.set('page', String(options.page ?? 1))
    query.set('page_size', String(options.page_size ?? 20))
    return get<ReviewPage>(path + '?' + query.toString())
  },
  detail(id: string) {
    return get<ReviewDetail>(path + '/' + encodeURIComponent(id))
  },
  decide(id: string, decision: ReviewDecision, csrf: string) {
    return write<ReviewReceipt>(path + '/' + encodeURIComponent(id) + '/actions', decision, csrf)
  },
}
export type ReviewsApi = typeof reviewsApi
