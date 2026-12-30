import { computed, ref, watch } from 'vue'
import { auth, type PortalGrant } from './auth'
import { get, type Achievement } from './api'

export interface Entry {
  id: string
  title: string
  kind: 'paper' | 'scholar'
  year?: number | null
  type?: string
  folder?: string
  time: number
}
export interface Library {
  saved: Entry[]
  history: Entry[]
  following: Entry[]
  folders: string[]
}
export const defaultFolder = '默认收藏夹'
const empty = (): Library => ({ saved: [], history: [], following: [], folders: [defaultFolder] })
export const library = ref(empty())
export const storageError = ref('')
export const myPortals = ref<PortalGrant[] | null>(null)
export async function loadPortals() {
  const account = auth.session?.account
  if (account?.role !== 'SCHOLAR') {
    myPortals.value = []
    return
  }
  myPortals.value = null
  try {
    const { items } = await get<{ items: PortalGrant[] }>('/me/portals')
    if (account === auth.session?.account) myPortals.value = items
  } catch { /* 授权未确认时不显示可能指向本人门户的关注按钮。 */ }
}
watch(() => auth.session?.account, loadPortals, { immediate:true })

const key = computed(() => {
  const account = auth.session?.account
  return account?.id && account.role !== 'ADMIN' ? 'aasp.library.v1.' + account.id : ''
})
export const personal = computed(() => !!key.value)
const stored = ref<string | null>()
export const canBackup = computed(() => stored.value !== undefined)
function read() {
  stored.value = undefined
  library.value = empty()
  storageError.value = ''
  if (!key.value) return
  try {
    const data = localStorage.getItem(key.value)
    if (data) {
      const parsed = JSON.parse(data)
      if (!['saved','history','following','folders'].every(k => Array.isArray(parsed[k]))) throw Error()
      library.value = parsed
    }
    stored.value = data
  } catch {
    storageError.value = '无法读取本机记录，请检查浏览器存储设置。'
  }
}
watch(key, read, { immediate: true, flush:'sync' })
window.addEventListener('storage', event => {
  if (event.key === key.value || !event.key) read()
})

export function change(update: (next: Library) => void) {
  if (!key.value) return false
  const next: Library = JSON.parse(JSON.stringify(library.value))
  update(next)
  try {
    if (stored.value === undefined) return false
    if (localStorage.getItem(key.value) !== stored.value) {
      read()
      storageError.value = '本机记录已变化，请核对后重新操作。'
      return false
    }
    const serialized = JSON.stringify(next)
    localStorage.setItem(key.value, serialized)
    stored.value = serialized
    library.value = next
    storageError.value = ''
    return true
  } catch {
    storageError.value = '本机保存失败，请检查浏览器存储空间。'
    return false
  }
}

export function paperEntry(item: Achievement): Entry {
  return { id:item.id, title:item.title, kind:'paper', year:item.year, type:item.achievement_type, time:Date.now() }
}
export function visit(entry: Entry) {
  change(next => {
    next.history = [entry, ...next.history.filter(e => e.kind !== entry.kind || e.id !== entry.id)].slice(0, 200)
  })
}
export function savePaper(entry: Entry) {
  change(next => {
    const exists = next.saved.some(e => e.id === entry.id)
    if (exists) next.saved = next.saved.filter(e => e.id !== entry.id)
    else next.saved.unshift({ ...entry, time:Date.now(), folder:defaultFolder })
  })
}
export function follow(id: string, name: string) {
  change(next => {
    if (next.following.some(e => e.id === id)) next.following = next.following.filter(e => e.id !== id)
    else next.following.unshift({ id, title:name, kind:'scholar', time:Date.now() })
  })
}
