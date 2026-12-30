export type ClaimStatus = 'PENDING_VERIFICATION' | 'PENDING_REVIEW' | 'APPROVED' | 'REJECTED' | 'WITHDRAWN'
export const statusNames: Record<ClaimStatus, string> = {
  PENDING_VERIFICATION: '待验证', PENDING_REVIEW: '待审核', APPROVED: '已通过', REJECTED: '已驳回', WITHDRAWN: '已撤回',
}
export interface ClaimSummary {
  id: string; portal_id: string; scholar_id: string; scholar_name: string; status: ClaimStatus
  version: string; supplement_requested: boolean; created_at: string
  applicant_login?: string; claimed_institution?: string | null
}
export interface Material {
  version: number; created_at: string; note: string; links: { label: string; url: string }[]
}
export interface ClaimDetail extends ClaimSummary {
  claimed_name: string; claimed_institution: string; contact: string | null
  decision_reason: string | null; supplement_reason: string | null; reviewed_at: string | null
  materials: Material[]; applicant_login?: string
  review_history?: { action: string; reason: string; internal_note: string; created_at: string; version: string }[]
}
export interface EditablePortal {
  profile?: import('./api').ProfileExtras
  id: string; scholar_id: string; name: string; public: boolean; public_bio: string | null
  version: string; research_interests: string[]; homepage_url: string | null
}
export const actionNames: Record<string, string> = {
  verify: '验证通过', reject_verification: '验证不通过', request_materials: '要求补件', approve: '审核通过', reject: '审核驳回', withdraw: '撤回申请',
}
export function validateLinks(text:string) {
  if (!text.trim()) return ''
  try { materialInput('', text); return '' }
  catch (e) { return (e as Error).message }
}
export function materialInput(note: string, urls: string) {
  const values = urls.split('\n').map(value => value.trim()).filter(Boolean)
  if (values.length < 1 || values.length > 5) throw new Error('请填写 1–5 个 HTTPS 证明链接，每行一个')
  const links = values.map((value, i) => {
    let url: URL
    try { url = new URL(value) } catch { throw new Error('证明链接格式不正确') }
    if (url.protocol !== 'https:' || url.username || url.password) throw new Error('证明链接须使用 HTTPS，且不能包含用户名或密码')
    return { label: '证明链接 ' + (i + 1), url: value }
  })
  return { note, links }
}
