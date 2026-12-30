import { reactive } from 'vue'
import { ApiError, get, write } from './api'

export type Role = 'USER' | 'SCHOLAR' | 'ADMIN'
export interface Account {
  id: string
  login_name: string
  role: Role
  active: boolean
  created_at: string
}
export interface Session {
  account: Account
  csrf_token: string
  expires_at: string
}
export interface PortalGrant { id: string; scholar_id: string; name: string; public: boolean }

export const roleNames: Record<Role, string> = { USER: '普通用户', SCHOLAR: '学者', ADMIN: '管理员' }
export const auth = reactive<{ session: Session | null; ready: boolean; error: string }>({
  session: null, ready: false, error: '',
})
let pending: Promise<void> | null = null

export const assistantKey = 'aasp.assistant.v1'
export function clearIdentity() {
  auth.session = null
  try { sessionStorage.removeItem(assistantKey) } catch { /* 浏览器可能已禁用存储。 */ }
}

export async function refreshIdentity() {
  if (pending) return pending
  pending = (async () => {
    auth.error = ''
    try { auth.session = await get<Session>('/auth/me') }
    catch (error) {
      clearIdentity()
      if (!(error instanceof ApiError && error.status === 401)) {
        auth.error = '暂时无法连接账号服务，请稍后重试'
        throw error
      }
    } finally { auth.ready = true }
  })()
  try { await pending } finally { pending = null }
}

export async function signIn(login_name: string, password: string, register = false) {
  auth.session = await write<Session>(register ? '/auth/register' : '/auth/login', { login_name, password })
  auth.ready = true
  auth.error = ''
}

export async function signOut() {
  if (auth.session) {
    try { await write('/auth/logout', {}, auth.session.csrf_token) }
    catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) throw error
    }
  }
  clearIdentity()
}

export function safeNext(value: unknown) {
  return typeof value === 'string' && value.startsWith('/') && !value.startsWith('//')
    && !value.includes('\\') && !/[\u0000-\u001f]/.test(value) ? value : '/account'
}
