<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, get, write } from '../api'
import { auth, clearIdentity, roleNames, type Account } from '../auth'

const router = useRouter()
const draft = ref(''), keyword = ref(''), active = ref('')
let opener: HTMLElement | null = null
function search(clear = false) {
  if (busy.value || saving.value) return
  if (clear) draft.value = active.value = ''
  keyword.value = draft.value.trim()
  page.value = 1
  selected.value = null
  notice.value = ''
  void load()
}
const items = ref<Account[]>([]), total = ref(0), page = ref(1)
const busy = ref(true), saving = ref(false), error = ref(''), notice = ref('')
const selected = ref<Account | null>(null), reason = ref('')

async function fail(e: unknown) {
  if (e instanceof ApiError && e.status === 401) { clearIdentity(); await router.replace({ name: 'login', query: { next: '/admin/accounts' } }) }
  else if (e instanceof ApiError && e.status === 403) await router.replace('/forbidden')
  else error.value = e instanceof TypeError ? '网络连接中断，请检查连接后重试。' : (e as Error).message
}
async function load() {
  busy.value = true; error.value = ''
  try {
    const params = new URLSearchParams({ page:String(page.value) })
    if (keyword.value) params.set('q', keyword.value)
    if (active.value) params.set('active', active.value)
    const result = await get<{ items: Account[]; total: number }>('/admin/accounts?' + params)
    if (!result.items.length && page.value > 1 && result.total <= (page.value - 1) * 20) {
      page.value = Math.max(1, Math.ceil(result.total / 20))
      await load()
      return
    }
    items.value = result.items; total.value = result.total
  } catch (e) { items.value = []; total.value = 0; await fail(e) }
  finally { busy.value = false }
}
function choose(account: Account) {
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
  selected.value = account; reason.value = ''; error.value = ''; notice.value = ''
  nextTick(() => document.getElementById('status-reason')?.focus())
}
function cancel() {
  if (saving.value) return
  selected.value = null
  opener?.focus()
}
async function save() {
  if (!selected.value || !auth.session) return
  saving.value = true; error.value = ''
  try {
    const updated = await write<Account>('/admin/accounts/' + selected.value.id + '/status', {
      active: !selected.value.active, reason: reason.value.trim(),
    }, auth.session.csrf_token, 'PATCH')
    notice.value = `已${updated.active ? '启用' : '停用'}账号 ${updated.login_name}`
    selected.value = null
    await load()
    await nextTick()
    document.getElementById('account-notice')?.focus()
  } catch (e) { await fail(e) }
  finally { saving.value = false }
}
async function paginate(delta: number) { page.value += delta; selected.value = null; await load() }
onMounted(load)
</script>

<template>
  <section>
    <div class="hero"><div class="eyebrow">Account administration</div><h1>账号管理</h1><p>管理用户账号的使用状态。停用账号将立即撤销其全部登录会话。</p></div>
    <form class="admin-search" role="search" aria-label="账号检索" @submit.prevent="search()">
      <input v-model="draft" type="search" aria-label="登录账号" maxlength="40" placeholder="输入登录账号" :disabled="busy || saving">
      <select v-model="active" aria-label="账号状态" :disabled="busy || saving" @change="search()">
        <option value="">全部状态</option><option value="true">正常</option><option value="false">已停用</option>
      </select>
      <button class="primary" :disabled="busy || saving">查询</button>
      <button type="button" class="text-button" :disabled="busy || saving" @click="search(true)">重置</button>
    </form>
    <p v-if="error" role="alert" class="form-error">{{ error }}
      <button v-if="!selected" class="secondary-button" @click="load">重新加载</button>
    </p>
    <p id="account-notice" tabindex="-1" v-if="notice" role="status" class="form-success">{{ notice }}</p>
    <p v-if="busy" role="status" class="loading">正在读取账号…</p>
    <div v-else-if="items.length" class="account-list" aria-label="用户账号列表">
      <article v-for="account in items" :key="account.id" class="managed-account" :aria-label="account.login_name">
        <div><h2>{{ account.login_name }}</h2><span class="role-badge">{{ roleNames[account.role] }}</span></div>
        <span :class="account.active ? 'status-active' : 'status-disabled'">{{ account.active ? '正常' : '已停用' }}</span>
        <time :datetime="account.created_at">{{ new Date(account.created_at).toLocaleDateString('zh-CN') }} 注册</time>
        <span v-if="account.role === 'ADMIN'" class="form-hint">管理员账号</span>
        <button v-else class="secondary-button" :disabled="saving" @click="choose(account)">{{ account.active ? '停用' : '启用' }}</button>
        <section @keydown.esc.prevent="cancel" v-if="selected?.id === account.id" class="account-panel status-confirm" aria-labelledby="status-title">
          <h2 id="status-title">{{ selected.active ? '停用' : '启用' }}账号 {{ selected.login_name }}</h2>
          <form @submit.prevent="save"><fieldset :disabled="saving">
            <label for="status-reason">操作原因</label>
            <textarea id="status-reason" v-model="reason" required minlength="2" maxlength="500" rows="3" placeholder="请输入操作原因"></textarea>
            <div class="form-actions"><button type="submit" :class="selected.active ? 'danger-button' : 'primary'">{{ saving ? '正在保存…' : selected.active ? '确认停用' : '确认启用' }}</button><button type="button" class="secondary-button" @click="cancel">取消</button></div>
          </fieldset></form>
        </section>
      </article>
    </div>
    <p v-else-if="!error" class="empty">{{ keyword || active ? '没有匹配的账号，请调整条件或重置。' : '暂无用户账号。' }}</p>
    <div class="pagination"><button :disabled="page === 1 || busy || saving" @click="paginate(-1)">上一页</button><span aria-live="polite">第 {{ page }} 页 · 共 {{ total }} 个账号</span><button :disabled="page * 20 >= total || busy || saving" @click="paginate(1)">下一页</button></div>
  </section>
</template>
