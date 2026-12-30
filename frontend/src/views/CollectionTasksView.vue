<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { ApiError } from '../api'
import { auth, clearIdentity } from '../auth'
import {
  actionNames, actions, needsUpdate, pollSeconds, readFilters, saveFilters, statusNames, taskHint,
  type CollectionSource, type CollectionTask, type CollectionTasksApi, type TaskAction,
} from '../collectionTasks'

const props = defineProps<{ client?: CollectionTasksApi }>()
const admin = computed(() => auth.session?.account.active && auth.session.account.role === 'ADMIN' ? auth.session : null)
const denied = ref(false)
const tasks = ref<CollectionTask[]>([])
const sources = ref<CollectionSource[]>([])
const sourceFilter = ref(''), statusFilter = ref('')
const visible = computed(() => tasks.value.filter(t =>
  (!sourceFilter.value || t.source_id === sourceFilter.value) && (!statusFilter.value || t.status === statusFilter.value)))
const running = computed(() => tasks.value.filter(needsUpdate).length)
const busy = ref(false), loading = ref(false)
const error = ref(''), notice = ref(''), pollError = ref('')
const expanded = ref(''), stopping = ref('')
let stopTrigger: HTMLElement | null = null
function askStop(id: string, event: Event) {
  stopTrigger = event.currentTarget as HTMLElement
  stopping.value = id
  nextTick(() => stopTrigger?.closest('article')?.querySelector<HTMLButtonElement>('.confirm .secondary-button')?.focus())
}
function cancelStop() {
  if (busy.value) return
  stopping.value = ''
  stopTrigger?.focus()
}
const creating = ref(false), source = ref(''), query = ref(''), limit = ref(10)
let requestKey = ''
let timer: number | undefined
let generation = 0
const online = ref(navigator.onLine)
const updated = ref(''), failures = ref(0)
const interval = computed(() => pollSeconds(failures.value))
let retryList = false, refreshPending = false

function sourceName(id?: string) {
  return sources.value.find(s => s.source_id === id)?.name ?? (id ? '来源 ' + id : '未提供来源')
}
function replace(task: CollectionTask) {
  tasks.value = tasks.value.map(t => t.task_id === task.task_id ? task : t)
  if (stopping.value === task.task_id && !actions[task.status].includes('stops')) stopping.value = ''
}
function fail(e: unknown) {
  notice.value = ''
  if (e instanceof ApiError) {
    if (e.status === 401) { clearIdentity(); return }
    if (e.status === 403) { denied.value = true; tasks.value = []; return }
    if (e.status === 409) { error.value = '任务状态已变化，请刷新后再试。'; return }
    if (e.status === 422) { error.value = '参数无效，请检查来源、关键词和采集条数。'; return }
  }
  error.value = '请求失败，请检查网络或服务状态后重试。'
}

// 后台刷新与写入串行。切换身份或离开页面后丢弃旧响应。
function schedule() {
  window.clearTimeout(timer)
  if (!online.value || document.hidden || denied.value || !admin.value) return
  if (!retryList && !running.value) {
    failures.value = 0
    pollError.value = ''
  }
  if (refreshPending) {
    void load()
  } else if (retryList || running.value) {
    timer = window.setTimeout(() => load(!retryList), interval.value * 1000)
  }
}

function syncAvailability() {
  online.value = navigator.onLine
  window.clearTimeout(timer)
  if (!online.value || document.hidden) return
  // 写入或刷新尚未结束时，合并为一次后续全量刷新。
  if (busy.value || loading.value) refreshPending = true
  else void load()
}
document.addEventListener('visibilitychange', syncAvailability)
window.addEventListener('online', syncAvailability)
window.addEventListener('offline', syncAvailability)

async function pollActive(client: CollectionTasksApi, current: number) {
  const active = tasks.value.filter(needsUpdate)
  const results = await Promise.allSettled(active.map(t => client.detail(t.task_id)))
  if (current !== generation) return
  const failed: string[] = []
  for (const [index, result] of results.entries()) {
    if (result.status === 'fulfilled') replace(result.value)
    else if (result.reason instanceof ApiError && [401, 403].includes(result.reason.status)) throw result.reason
    else failed.push('#' + active[index]!.task_id)
  }
  pollError.value = failed.length ? failed.join('、') + ' 暂未更新，将自动重试。' : ''
}

async function load(poll = false) {
  const client = props.client
  if (!client || !admin.value || denied.value || busy.value || loading.value) return
  if (!online.value || document.hidden) return
  window.clearTimeout(timer)
  refreshPending = false
  const current = generation
  loading.value = true
  try {
    if (poll) {
      await pollActive(client, current)
      if (current !== generation) return
      if (pollError.value) { failures.value++; return }
    } else {
      const [options, rows] = await Promise.all([client.sources(), client.list()])
      if (current !== generation) return
      sources.value = options
      tasks.value = rows
      if (!options.some(s => s.source_id === sourceFilter.value)) sourceFilter.value = ''
      if (!options.some(s => s.source_id === source.value)) source.value = options[0]?.source_id ?? ''
      stopping.value = error.value = notice.value = pollError.value = ''
      retryList = false
    }
    failures.value = 0
    updated.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  } catch (e) {
    if (current !== generation) return
    retryList = true
    failures.value++
    fail(e)
  } finally {
    if (current === generation) { loading.value = false; schedule() }
  }
}

function resetFilters() { sourceFilter.value = ''; statusFilter.value = '' }
watch([sourceFilter, statusFilter], ([source, status]) => {
  if (admin.value) saveFilters(admin.value.account.id, source, status)
})
watch([source, query, limit], () => { requestKey = '' })
watch([admin, () => props.client], () => {
  generation++
  window.clearTimeout(timer)
  tasks.value = []; sources.value = []
  busy.value = loading.value = denied.value = creating.value = false
  pollError.value = error.value = notice.value = expanded.value = stopping.value = query.value = source.value = requestKey = ''
  limit.value = 10
  retryList = refreshPending = false
  failures.value = 0
  updated.value = ''
  const filters = admin.value && readFilters(admin.value.account.id)
  sourceFilter.value = filters?.source ?? ''
  statusFilter.value = filters?.status ?? ''
  void load()
}, { immediate: true, flush: 'sync' })
onUnmounted(() => {
  generation++
  window.clearTimeout(timer)
  document.removeEventListener('visibilitychange', syncAvailability)
  window.removeEventListener('online', syncAvailability)
  window.removeEventListener('offline', syncAvailability)
})

async function submit(command?: { task: CollectionTask; action: TaskAction | 'detail' }) {
  const session = admin.value, client = props.client
  if (!client || !session || denied.value || busy.value || loading.value) return
  const current = generation
  busy.value = true
  window.clearTimeout(timer)
  error.value = notice.value = stopping.value = pollError.value = ''
  try {
    if (!command) {
      if (!source.value || !query.value.trim() || !Number.isInteger(limit.value) || limit.value < 1 || limit.value > 25) {
        error.value = '请选择来源，填写关键词和 1–25 之间的整数。'
        return
      }
      // 网络中断时用原键重放同一份表单，避免重复创建。
      requestKey ||= crypto.randomUUID()
      const created = await client.create({
        source_id: source.value, request_key: requestKey, parameters: { query: query.value.trim(), limit: limit.value },
      }, session.csrf_token)
      if (current !== generation) return
      tasks.value = [created, ...tasks.value.filter(t => t.task_id !== created.task_id)]
      resetFilters()
      creating.value = false
      query.value = requestKey = ''
      notice.value = '已创建任务 #' + created.task_id
      return
    }
    const { task, action } = command
    const id = task.task_id
    const latest = await client.detail(id)
    if (current !== generation) return
    replace(latest)
    if (action === 'detail') { expanded.value = id; return }
    if (!latest.version || latest.status !== task.status || !actions[latest.status].includes(action)) {
      error.value = '任务 #' + id + ' 状态已变更或缺少版本，请核对详情。'
      return
    }
    const result = await client.command(id, action, latest.version, session.csrf_token)
    if (current !== generation) return
    replace(result)
    notice.value = '任务 #' + id + ' 已提交' + actionNames[action] + '请求。'
  } catch (e) {
    if (current !== generation) return
    if (command && e instanceof ApiError && e.status === 409) {
      const { task } = command
      try {
        const latest = await client.detail(task.task_id)
        if (current !== generation) return
        replace(latest)
        notice.value = '任务状态已变化，已刷新任务 #' + task.task_id + '，请核对后再操作。'
      } catch (retryError) { if (current === generation) fail(retryError) }
    } else fail(e)
  } finally {
    if (current === generation) { busy.value = false; schedule() }
  }
}

function toggleDetails(task: CollectionTask) {
  if (expanded.value === task.task_id) expanded.value = ''
  else void submit({ task, action: 'detail' })
}
</script>

<template>
  <section class="collection">
    <div class="hero heading">
      <div><div class="eyebrow">Collection tasks</div><h1>采集任务管理</h1></div>
      <button v-if="admin && client && !denied" class="primary" :disabled="busy || !sources.length"
        :aria-expanded="creating" @click="creating = !creating">{{ creating ? '收起表单' : '＋ 新建采集任务' }}</button>
    </div>
    <p v-if="!admin || denied" class="form-error" role="alert">仅管理员可以管理采集任务，请检查登录状态和账号权限。</p>
    <p v-else-if="!client" class="empty">采集任务服务尚未接入。</p>
    <template v-else>
      <form v-if="creating" class="account-panel create" @submit.prevent="submit()">
        <h2>新建采集任务</h2>
        <fieldset :disabled="busy">
          <label>数据来源<select v-model="source" required><option v-for="s in sources" :key="s.source_id" :value="s.source_id">{{ s.name }}</option></select></label>
          <label>论文关键词<input v-model="query" placeholder="例如 software engineering" required maxlength="200" /></label>
          <label>采集条数<input v-model.number="limit" type="number" min="1" max="25" required /></label>
          <button class="primary" :disabled="loading || !query.trim()">创建任务</button>
        </fieldset>
        <p class="form-description">按关键词采集论文元数据，每次 1–25 条。</p>
      </form>
      <div class="filters">
        <select v-model="sourceFilter" aria-label="筛选来源"><option value="">全部来源</option>
          <option v-for="s in sources" :key="s.source_id" :value="s.source_id">{{ s.name }}</option>
        </select>
        <select v-model="statusFilter" aria-label="筛选状态"><option value="">全部状态</option>
          <option v-for="(name, code) in statusNames" :key="code" :value="code">{{ name }}</option>
        </select>
        <button v-if="sourceFilter || statusFilter" class="text-button" @click="resetFilters">重置</button>
        <span class="summary"><span aria-live="polite" aria-atomic="true">在线任务 {{ visible.length }} 项</span> · {{ updated ? '上次同步 ' + updated : '尚未同步' }}
          <span v-if="!online"> · 网络离线，已暂停刷新</span>
          <span v-else-if="failures"> · {{ interval }} 秒后重试</span>
          <span v-else-if="running"> · 每 {{ interval }} 秒刷新活动任务</span>
        </span>
        <button class="secondary-button" :disabled="busy || loading || !online" @click="load()">刷新</button>
      </div>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      <p v-if="pollError" class="form-error" role="alert">{{ pollError }}</p>
      <p v-if="notice" class="form-success" role="status">{{ notice }}</p>
      <p v-if="updated && !sources.length && !loading && !error" class="form-description">暂无可用数据来源，暂时无法新建任务。</p>
      <p v-if="loading && !tasks.length" class="loading" role="status">正在读取采集任务…</p>
      <p v-else-if="updated && !visible.length && !error" class="empty">{{ tasks.length ? '没有符合筛选条件的任务。' : '暂无采集任务。' }}</p>
      <div v-if="visible.length" class="queue">
        <div class="row titles" aria-hidden="true"><span>任务 / 来源</span><span>状态</span><span>采集进度</span><span>操作</span></div>
        <article v-for="t in visible" :key="t.task_id" :aria-label="'任务 ' + t.task_id">
          <div class="row">
            <div><strong>#{{ t.task_id }}</strong><div class="source">{{ sourceName(t.source_id) }}</div></div>
            <span class="badge" :class="t.status">{{ statusNames[t.status] }}</span>
            <div class="progress">
              <span v-if="t.total === null">已处理 {{ t.processed }} 条 · 总量未知</span>
              <span v-else-if="t.total === 0">空批次</span>
              <template v-else>
                <div class="counts"><span>{{ t.processed }} / {{ t.total }} 条</span><span>{{ Math.floor(t.processed * 100 / t.total) }}%</span></div>
                <progress :value="t.processed" :max="t.total" :aria-label="'任务 ' + t.task_id + ' 采集进度'"></progress>
              </template>
            </div>
            <div class="controls">
              <button class="text-button" :aria-expanded="expanded === t.task_id" :disabled="busy || loading"
                @click="toggleDetails(t)">{{ expanded === t.task_id ? '收起' : '详情' }}</button>
              <button v-for="a in actions[t.status]" :key="a" class="text-button" :class="{ danger: a === 'stops' }"
                :disabled="busy || loading" @click="a === 'stops' ? askStop(t.task_id, $event) : submit({ task: t, action: a })">{{ actionNames[a] }}</button>
            </div>
          </div>
          <div v-if="t.error_code || t.status === 'FAILED'" class="issue">
            #{{ t.task_id }} · {{ taskHint(t) }} <code>{{ t.error_code }}</code>
          </div>
          <div v-if="stopping === t.task_id" class="confirm" @keydown.esc.prevent="cancelStop">
            停止任务 #{{ t.task_id }} 后将无法恢复。确定停止吗？
            <button class="danger-button" :disabled="busy || loading" @click="submit({ task: t, action: 'stops' })">确认停止</button>
            <button class="secondary-button" @click="cancelStop">取消</button>
          </div>
          <div v-if="expanded === t.task_id" class="breakdown">
            <span>运行批次 {{ t.run_id ?? '暂无' }}</span>
            <template v-if="t.progress">
              <span>已发布 {{ t.progress.published }}</span><span>未变更 {{ t.progress.unchanged }}</span>
              <span>待复核 {{ t.progress.review_required }}</span><span>失败 {{ t.progress.failed }}</span>
            </template>
          </div>
        </article>
      </div>
    </template>
  </section>
</template>

<style scoped>
.collection { overflow-wrap: anywhere; }
.heading, .controls, .confirm, .breakdown, .counts { display: flex; align-items: center; flex-wrap: wrap; gap: 14px; }
.heading, .counts { justify-content: space-between; }
.heading h1 { margin-bottom: 0; }
.create { margin-bottom: 26px; }
.create fieldset { display: grid; grid-template-columns: 1fr 2fr 130px auto; align-items: end; gap: 16px; }
.create label { margin: 0; min-width: 0; }
.create input, .create select { margin-top: 6px; width: 100%; height: 50px; border: 1px solid #bdcfc5; padding: 9px 12px; border-radius: 4px; background: white; }
.create p { margin-bottom: 0; }
.filters { margin-bottom: 18px; }
.filters select, .filters button, .confirm button { font-size: 14px; padding: 8px 14px; }
.summary, .source, .titles { font-size: 13px; color: #526b64; }
.summary { margin-left: auto; }
.queue { background: white; border: 1px solid #dce4de; border-radius: 6px; overflow: hidden; font-size: 14px; }
.row { display: grid; grid-template-columns: 1fr 1fr 2fr 1.25fr; gap: 24px; align-items: center; padding: 18px 26px; }
.titles { background: #edf3ef; padding-block: 12px; }
article { border-top: 1px solid #dfe7e2; }
.badge { justify-self: start; font-size: 13px; background: #eef1f3; padding: 3px 10px; border-radius: 4px; }
.RUNNING { background: #e7f1fb; color: #245884; }
.PAUSED, .RETRYING { background: #fff2d9; color: #85541c; }
.SUCCEEDED { background: #e4f3eb; color: #235f58; }
.FAILED, .issue { background: #fff2ed; color: #963f36; }
.danger { color: #963f36; }
.controls { gap: 18px; }
.progress { max-width: 310px; font-variant-numeric: tabular-nums; }
progress { display: block; width: 100%; height: 9px; margin-top: 4px; accent-color: #24776b; }
.breakdown, .confirm, .issue { padding: 12px 18px; margin: 0 24px 18px; border-radius: 4px; }
.breakdown, .confirm { background: #f4f7f5; }
@media (max-width: 760px) {
  .create fieldset { grid-template-columns: 1fr; }
  .summary { margin-left: 0; }
  .row { grid-template-columns: minmax(0, 1fr) auto; gap: 10px; padding: 18px; }
  .titles { display: none; }
  .badge { justify-self: end; }
  .controls, .progress { grid-column: 1 / -1; max-width: none; }
  .controls button { min-height: 44px; }
  .breakdown, .confirm, .issue { margin-inline: 18px; }
}
</style>
