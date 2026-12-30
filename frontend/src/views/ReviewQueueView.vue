<script setup lang="ts">
import CatalogPanel from '../components/CatalogPanel.vue'
import PortalRequests from '../components/PortalRequests.vue'
import ActionDialog from '../components/ActionDialog.vue'
import { computed, ref, watch } from 'vue'
import { ApiError } from '../api'
import { auth, clearIdentity } from '../auth'
import {
  blockingReasonNames, reviewIssueNames, reviewKindNames, reviewStatusNames,
  reviewFieldDifferences, type ReviewDetail, type ReviewFieldDifference,
  type ReviewKind, type ReviewStatus, type ReviewsApi,
} from '../reviews'

const props = defineProps<{ client?: ReviewsApi }>()
const admin = computed(() => auth.session?.account.active && auth.session.account.role === 'ADMIN' ? auth.session : null)
const desks = { queue: '复核队列', catalog: '领域管理与成果导入', requests: '审核学者成果申请' }
const desk = ref<keyof typeof desks>('queue')
const visited = ref(new Set<keyof typeof desks>())
function switchDesk(next: keyof typeof desks) {
  if (busy.value || confirmation.value) return
  visited.value.add(next)
  desk.value = next
}
const denied = ref(false)
const items = ref<ReviewDetail[]>([])
const total = ref(0), page = ref(1)
const statusFilter = ref<ReviewStatus | ''>('REVIEW_REQUIRED')
const kindFilter = ref<ReviewKind | ''>('')
const loading = ref(false), busy = ref(false), error = ref(''), notice = ref('')
const selectedId = ref(''), selected = ref<ReviewDetail | null>(null)
const reason = ref('')
const changesOnly = ref(false)
const confirmation = ref<'' | 'approve' | 'reject'>('')
const refreshRequired = ref(false)
let commandKey = '', commandSignature = ''

const pages = computed(() => Math.max(1, Math.ceil(total.value / 20)))
const pending = computed(() => selected.value?.status === 'REVIEW_REQUIRED')
const canApprove = computed(() => pending.value && selected.value?.approvable
  && reason.value.trim().length >= 4 && !busy.value && !refreshRequired.value)
const canReject = computed(() => pending.value && reason.value.trim().length >= 4
  && !busy.value && !refreshRequired.value)
const approveLabel = computed(() => selected.value?.kind === 'CANDIDATE_DUPLICATE' ? '批准并合并来源' : '批准并发布变更')
const differences = computed(() => selected.value ? reviewFieldDifferences(selected.value) : [])
const visibleDifferences = computed(() => changesOnly.value
  ? differences.value.filter(item => item.changed) : differences.value)
const changedCount = computed(() => differences.value.filter(item => item.changed).length)
const applicableChanges = computed(() => differences.value.filter(item => item.will_apply))
const protectedChanges = computed(() => differences.value.filter(item => item.changed && item.protected))
const confirmationTitle = computed(() => confirmation.value === 'reject'
  ? '确认驳回复核' : selected.value?.kind === 'CANDIDATE_DUPLICATE' ? '确认批准并合并来源' : '确认批准并发布变更')
const confirmationButton = computed(() => busy.value ? '正在提交…' : confirmation.value === 'reject'
  ? '确认驳回并保留原版' : selected.value?.kind === 'CANDIDATE_DUPLICATE' ? '确认批准并合并来源' : '确认批准并发布变更')

function proposedText(value: unknown) {
  return value === null || value === undefined || value === '' ? '未提供' : String(value)
}
function differenceState(item: ReviewFieldDifference) {
  if (!item.changed) return item.protected ? '受保护 · 未变化' : '未变化'
  if (item.will_apply) return '批准后应用'
  if (item.protected) return '受保护 · 不应用'
  return selected.value?.kind === 'CANDIDATE_DUPLICATE' ? '仅核对 · 不写入' : '发生变化'
}
function replaceDetail(detail: ReviewDetail) {
  items.value = items.value.map(item => item.id === detail.id ? detail : item)
  selected.value = detail
}
function fail(cause: unknown) {
  notice.value = ''
  if (cause instanceof ApiError) {
    if (cause.status === 401) { clearIdentity(); return }
    if (cause.status === 403) {
      denied.value = true; items.value = []; selected.value = null; selectedId.value = ''
      error.value = '仅管理员可以查看和处理去重与来源复核。'; return
    }
    if (cause.status === 404) { error.value = '复核记录不存在或不属于当前模块。'; return }
    if (cause.status === 409) { error.value = '复核状态或版本已经变化，请刷新后再核对。'; return }
    if (cause.status === 422) { error.value = '复核说明或操作参数不符合要求。'; return }
  }
  error.value = '请求失败，请检查网络或服务状态后重试。'
}

async function load(targetPage = page.value) {
  const client = props.client
  if (!client || !admin.value || denied.value || loading.value || busy.value) return
  loading.value = true
  error.value = notice.value = ''
  try {
    const result = await client.list({
      status: statusFilter.value, kind: kindFilter.value, page: targetPage, page_size: 20,
    })
    items.value = result.items
    total.value = result.total
    page.value = result.page
    const latest = result.items.find(item => item.id === selectedId.value)
    if (latest) {
      replaceDetail(latest)
      refreshRequired.value = false
    } else if (selectedId.value) {
      selectedId.value = ''; selected.value = null
      confirmation.value = ''; refreshRequired.value = false; commandKey = commandSignature = ''
    }
  } catch (cause) {
    fail(cause)
  } finally {
    loading.value = false
  }
}

async function openDetail(item: ReviewDetail) {
  const client = props.client
  if (!client || busy.value || loading.value) return
  if (selectedId.value === item.id) {
    selectedId.value = ''; selected.value = null; refreshRequired.value = false; return
  }
  selectedId.value = item.id
  selected.value = item
  error.value = notice.value = ''
  reason.value = ''
  changesOnly.value = false
  confirmation.value = ''
  refreshRequired.value = false
  commandKey = commandSignature = ''
  try {
    const latest = await client.detail(item.id)
    if (selectedId.value === item.id) {
      replaceDetail(latest)
      refreshRequired.value = false
    }
  } catch (cause) {
    if (selectedId.value === item.id) fail(cause)
  }
}

function signature(decision: 'approve' | 'reject') {
  const item = selected.value
  return [item?.id, item?.version, decision, reason.value.trim()].join('|')
}

const reasonInput = ref<HTMLTextAreaElement[]>([])
function prepareDecision(decision: 'approve' | 'reject') {
  const item = selected.value
  if (!item || !pending.value || busy.value) return
  if (refreshRequired.value) {
    error.value = '复核内容已经变化，请先点击“刷新”重新加载后再操作。'; return
  }
  if (reason.value.trim().length < 4) { error.value = '请填写至少 4 个字符的复核说明。'; return }
  if (decision === 'approve' && !item.approvable) {
    error.value = '当前记录存在阻断项，不能批准；请查看原因或驳回。'; return
  }
  error.value = notice.value = ''
  confirmation.value = decision
}

function cancelDecision() {
  if (busy.value) return
  confirmation.value = ''
  error.value = ''
}

async function decide(decision: 'approve' | 'reject') {
  const client = props.client, session = admin.value, item = selected.value
  if (!client || !session || !item || !pending.value || busy.value || refreshRequired.value) return
  if (confirmation.value !== decision) return
  if (reason.value.trim().length < 4) { error.value = '请填写至少 4 个字符的复核说明。'; return }
  if (decision === 'approve' && !item.approvable) {
    error.value = '当前记录存在阻断项，不能批准；请查看原因或驳回。'; return
  }
  busy.value = true
  error.value = notice.value = ''
  const currentSignature = signature(decision)
  if (commandSignature !== currentSignature) {
    commandSignature = currentSignature
    commandKey = crypto.randomUUID()
  }
  try {
    const receipt = await client.decide(item.id, {
      command_key: commandKey, expected_version: item.version,
      action: decision, reason: reason.value.trim(),
    }, session.csrf_token)
    notice.value = decision === 'approve' ? '复核已批准，结果已记录。' : '复核已驳回，原版本保持不变。'
    reason.value = commandKey = commandSignature = ''
    confirmation.value = ''
    const completed = { ...item, status: receipt.status, version: receipt.version }
    replaceDetail(completed)
    try {
      replaceDetail(await client.detail(receipt.id))
      refreshRequired.value = false
    } catch {
      // 写入已经成功，详情刷新失败不能让界面误以为需要再次提交。
      notice.value += ' 详情暂未刷新，请稍后点击“刷新”查看复核记录。'
    }
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 409) {
      // 冲突后旧确认立即失效，详情刷新成功前不允许继续操作。
      confirmation.value = ''; commandKey = commandSignature = ''
      refreshRequired.value = true
      try {
        const latest = await client.detail(item.id)
        replaceDetail(latest)
        refreshRequired.value = false
        notice.value = '记录已经变化，页面已刷新，请核对后重新操作。'
      } catch (retryError) {
        if (retryError instanceof ApiError && [401, 403].includes(retryError.status)) fail(retryError)
        else { error.value = ''; notice.value = '' }
      }
    } else fail(cause)
  } finally {
    busy.value = false
  }
}

watch(reason, () => {
  if (confirmation.value) {
    confirmation.value = ''
    error.value = '复核说明已经修改，请重新确认本次操作。'
  }
})

watch([statusFilter, kindFilter], () => {
  page.value = 1
  void load(1)
})
watch([admin, () => props.client], () => {
  desk.value = 'queue'; visited.value.clear()
  items.value = []; total.value = 0; page.value = 1
  selected.value = null; selectedId.value = ''
  denied.value = false; error.value = notice.value = reason.value = ''
  changesOnly.value = false; confirmation.value = ''; refreshRequired.value = false
  commandKey = commandSignature = ''
  void load(1)
}, { immediate: true })
</script>

<template>
  <section class="reviews">
    <div class="heading">
      <div><div class="eyebrow">Metadata governance</div><h1>去重与来源复核</h1></div>
      <button v-if="admin && client && !denied && desk === 'queue'" class="secondary-button" :disabled="loading || busy" @click="load()">刷新</button>
    </div>
    <div v-if="admin && !denied" :key="admin.account.id">
      <div class="review-tools" role="group" aria-label="复核工作区">
        <button v-for="(label, key) in desks" :key="key" :aria-pressed="desk === key"
          :disabled="busy || !!confirmation" @click="switchDesk(key)">{{ label }}</button>
      </div>
      <CatalogPanel v-if="visited.has('catalog')" v-show="desk === 'catalog'" />
      <PortalRequests v-if="visited.has('requests')" v-show="desk === 'requests'" />
    </div>
    <p v-if="!admin || denied" class="form-error" role="alert">仅管理员可以处理去重与来源复核，请检查登录状态和账号权限。</p>
    <p v-else-if="!client" class="empty">复核服务尚未接入。</p>
    <div v-else v-show="desk === 'queue'">
      <div class="filters">
        <label>复核状态
          <select v-model="statusFilter" :disabled="loading || busy">
            <option value="">全部状态</option>
            <option v-for="(label, value) in reviewStatusNames" :key="value" :value="value">{{ label }}</option>
          </select>
        </label>
        <label>复核类型
          <select v-model="kindFilter" :disabled="loading || busy">
            <option value="">全部类型</option>
            <option v-for="(label, value) in reviewKindNames" :key="value" :value="value">{{ label }}</option>
          </select>
        </label>
        <button v-if="kindFilter || statusFilter !== 'REVIEW_REQUIRED'" class="text-button" :disabled="busy || loading"
          @click="statusFilter='REVIEW_REQUIRED'; kindFilter=''">返回待复核</button>
        <span class="summary" aria-live="polite" aria-atomic="true">共 {{ total }} 项</span>
      </div>
      <p v-if="error && !confirmation" class="form-error" role="alert">{{ error }}</p>
      <p v-if="notice" class="form-success" role="status">{{ notice }}</p>
      <p v-if="refreshRequired && selected?.status === 'REVIEW_REQUIRED'" class="form-error" role="alert">
        复核状态或版本已经变化，但最新详情未能加载。请先点击“刷新”重新读取，再重新核对并确认操作。
      </p>
      <p v-if="loading && !items.length" class="loading" role="status">正在读取待复核记录…</p>
      <p v-else-if="!items.length && !error" class="empty">当前筛选下没有复核记录。</p>
      <div v-if="items.length" class="queue" :aria-busy="loading" :inert="loading">
        <article v-for="item in items" :key="item.id" :aria-label="'复核记录 ' + item.id">
          <div class="row">
            <div class="identity">
              <strong>#{{ item.id }} · {{ reviewKindNames[item.kind] }}</strong>
              <span>{{ item.source_name }} · {{ item.created_at.replace('T', ' ').slice(0, 19) }}</span>
            </div>
            <div class="comparison">
              <span><b>当前：</b>{{ item.current?.title ?? '无对应成果' }}</span>
              <span><b>提案：</b>{{ proposedText(item.proposed.title) }}</span>
            </div>
            <span class="badge" :class="item.status">{{ reviewStatusNames[item.status] }}</span>
            <button class="text-button" :aria-expanded="selectedId === item.id" :disabled="busy || loading"
              :aria-controls="selectedId === item.id ? 'review-detail' : undefined"
              @click="openDetail(item)">{{ selectedId === item.id ? '收起' : '查看详情' }}</button>
          </div>
          <div v-if="selectedId === item.id && selected" id="review-detail" class="detail">
            <a v-if="pending" class="jump" href="#review-reason" @click.prevent="reasonInput[0]?.focus()">跳至复核说明 ↓</a>
            <div class="cards">
              <section>
                <h2>当前规范成果</h2>
                <template v-if="selected.current">
                  <p>{{ selected.current.title }}</p>
                  <small>ID {{ selected.current.id }} · 版本 {{ selected.current.version }} · 年份 {{ selected.current.year ?? '未知' }}</small>
                </template>
                <p v-else>没有找到当前规范成果。</p>
              </section>
              <section>
                <h2>本次复核提案</h2>
                <p>{{ proposedText(selected.proposed.title) }}</p>
                <p v-if="typeof selected.proposed.score === 'number'">相似度 {{ (selected.proposed.score * 100).toFixed(2) }}%
                  <span v-if="Array.isArray(selected.proposed.conflicts)">{{ selected.proposed.conflicts.join('、') }}</span>
                </p>
                <small>年份 {{ proposedText(selected.proposed.year) }} · 修订 {{ selected.source_revision_id }}</small>
              </section>
            </div>
            <section class="field-diff" aria-label="字段差异">
              <div class="diff-toolbar">
                <div><h2>字段差异</h2><span>{{ changedCount }} 项发生变化</span></div>
                <label class="changes-only"><input v-model="changesOnly" type="checkbox" />仅看变化项</label>
              </div>
              <p v-if="selected.kind === 'CANDIDATE_DUPLICATE'" class="merge-note">
                这是来源合并：批准只追加来源映射，不覆盖当前规范成果的题名、年份等字段。
              </p>
              <div v-if="visibleDifferences.length" class="diff-table">
                <div class="diff-row diff-head" aria-hidden="true"><span>字段</span><span>当前值</span><span></span><span>提案值</span><span>判断</span></div>
                <div v-for="item in visibleDifferences" :key="item.field" class="diff-row"
                  :class="{ changed: item.changed, protected: item.protected, applies: item.will_apply }"
                  :aria-label="'字段差异 ' + item.label">
                  <strong>{{ item.label }}</strong>
                  <span class="field-value before">{{ proposedText(item.before) }}</span>
                  <span class="arrow" aria-hidden="true">{{ item.changed ? '→' : '＝' }}</span>
                  <span class="field-value after">{{ proposedText(item.after) }}</span>
                  <span class="field-state">{{ differenceState(item) }}</span>
                </div>
              </div>
              <p v-else class="diff-empty">{{ changesOnly ? '没有变化的字段。关闭“仅看变化项”可查看全部字段。' : '当前提案没有可比较的字段。' }}</p>
            </section>
            <div class="evidence">
              <span>来源：{{ selected.source_name }}</span>
              <span>来源标识：{{ selected.source_external_id }}</span>
              <a v-if="selected.source_url" :href="selected.source_url" target="_blank" rel="noreferrer">查看来源页</a>
              <span v-for="issue in selected.issues" :key="issue" class="issue">{{ reviewIssueNames[issue] ?? issue }}</span>
            </div>
            <div v-if="selected.blocking_reasons.length" class="blocking" role="note">
              <strong>当前操作限制</strong>
              <ul><li v-for="block in selected.blocking_reasons" :key="block">{{ blockingReasonNames[block] ?? block }}</li></ul>
            </div>
            <template v-if="selected.status === 'REVIEW_REQUIRED'">
              <label class="reason">复核说明
                <textarea ref="reasonInput" id="review-reason" v-model="reason" rows="3" maxlength="1000" placeholder="写明批准或驳回所依据的标识、版本与证据。"></textarea>
              </label>
              <div class="decision">
                <button class="primary" :disabled="!canApprove" @click="prepareDecision('approve')">{{ approveLabel }}</button>
                <button class="danger-button" :disabled="!canReject" @click="prepareDecision('reject')">驳回并保留原版</button>
              </div>
              <ActionDialog v-if="confirmation" class="confirmation" role="alertdialog" aria-modal="true" :busy="busy" @cancel="cancelDecision" :title="confirmationTitle">
                <template v-if="confirmation === 'approve' && selected.kind === 'CANDIDATE_DUPLICATE'">
                  <p>将把 {{ selected.source_name }} 的本次来源追加到成果 #{{ selected.current?.id }} 的来源列表，不修改当前规范字段。</p>
                </template>
                <template v-else-if="confirmation === 'approve'">
                  <template v-if="applicableChanges.length">
                    <p>批准后将应用以下字段变化：</p>
                    <ul class="confirm-list">
                      <li v-for="item in applicableChanges" :key="item.field"><strong>{{ item.label }}</strong>：{{ proposedText(item.before) }} → {{ proposedText(item.after) }}</li>
                    </ul>
                  </template>
                  <p v-else class="no-apply">没有会应用的字段变化；本次批准只确认来源修订，不修改当前规范字段。</p>
                  <div v-if="protectedChanges.length" class="protected-confirm">
                    <strong>受人工保护，批准后不会覆盖：</strong>
                    <ul><li v-for="item in protectedChanges" :key="item.field">{{ item.label }}：{{ proposedText(item.before) }} → {{ proposedText(item.after) }}</li></ul>
                  </div>
                </template>
                <template v-else>
                  <p>将只结束本次复核并记录理由，保留成果 #{{ selected.current?.id }} 的当前版本、字段和来源映射。</p>
                </template>
                <p class="confirm-meta">复核记录 #{{ selected.id }} · 预期版本 {{ selected.version }}</p>
                <p class="confirm-reason"><strong>复核说明：</strong>{{ reason.trim() }}</p>
                <p v-if="error" role="alert" class="form-error">{{ error }}</p>
                <div class="confirm-actions">
                  <button class="primary" :class="{ danger: confirmation === 'reject' }" :disabled="busy" @click="decide(confirmation)">{{ confirmationButton }}</button>
                  <button type="button" class="secondary-button" :disabled="busy" @click="cancelDecision">取消</button>
                </div>
              </ActionDialog>
            </template>
            <div v-else class="result">
              <strong>{{ reviewStatusNames[selected.status] }}</strong>
              <span>复核人：{{ selected.reviewed_by ?? '未知' }}</span>
              <span>复核时间：{{ selected.reviewed_at?.replace('T', ' ').slice(0, 19) ?? '未知' }}</span>
              <p>复核说明：{{ selected.review_reason }}</p>
            </div>
          </div>
        </article>
      </div>
      <div v-if="pages > 1" class="pager">
        <button class="secondary-button" :disabled="page <= 1 || loading || busy" @click="load(page - 1)">上一页</button>
        <span>第 {{ page }} / {{ pages }} 页</span>
        <button class="secondary-button" :disabled="page >= pages || loading || busy" @click="load(page + 1)">下一页</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.reviews { overflow-wrap: anywhere; }
.heading, .row, .decision, .pager { display: flex; align-items: center; flex-wrap: wrap; gap: 14px; }
.heading { justify-content: space-between; }
.heading h1 { margin-bottom: 0; }
.review-tools { display:flex; flex-wrap:wrap; gap:4px; border-bottom:1px solid var(--line); margin:18px 0; }
.review-tools button { min-height:44px; padding:8px 16px; background:transparent; color:inherit; border:0; border-bottom:3px solid transparent; }
.review-tools button[aria-pressed=true] { color:var(--accent); font-weight:700; border-color:currentColor; background:var(--surface); }
@media(max-width:600px) {
  .review-tools { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); }
  .review-tools button { padding:6px; font-size:14px; text-wrap:balance; }
}
.filters { display: flex; align-items: end; flex-wrap: wrap; gap: 16px; margin-bottom: 18px; }
.filters label { margin: 0; min-width: 180px; }
.filters select { display: block; width: 100%; margin-top: 5px; }
.summary { margin-left: auto; color: var(--muted); font-size: 13px; }
.queue { background: var(--surface); border: 1px solid var(--line); border-radius: 6px; overflow: hidden; font-size: 14px; }
article { border-top: 1px solid var(--line); }
article:has(.detail) { box-shadow:inset 3px 0 var(--accent); }
article:has(.detail) .row { background:var(--paper); }
.queue[aria-busy=true] { opacity:.65; }
.jump { display:inline-flex; min-height:44px; align-items:center; color:var(--accent); text-decoration:underline; }
.detail { overflow-wrap:anywhere; }
article:first-child { border-top: 0; }
.row { display: grid; grid-template-columns: 1fr 1.8fr auto auto; padding: 18px 24px; gap: 22px; }
.identity, .comparison { display: grid; gap: 5px; min-width: 0; }
.identity span, .comparison span, .evidence, small { color: var(--muted); }
.badge { font-size: 13px; background: #eef1f3; padding: 3px 10px; border-radius: 4px; }
.REVIEW_REQUIRED { background: #fff2d9; color: #85541c; }
.PASSED { background: #e4f3eb; color: #235f58; }
.REJECTED { background: #fff2ed; color: #963f36; }
.detail { padding: 4px 24px 24px; }
.cards { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.cards section, .result { background: #f4f7f5; border-radius: 5px; padding: 16px; }
.cards h2 { margin: 0 0 8px; font-size: 16px; }
.cards p { margin-bottom: 5px; }
.field-diff { margin-top: 16px; border: 1px solid var(--line); border-radius: 5px; background: var(--surface); }
.diff-toolbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; padding: 14px 16px; background: #f4f7f5; }
.diff-toolbar > div { display: flex; align-items: baseline; gap: 10px; }
.diff-toolbar h2 { margin: 0; font-size: 16px; }
.diff-toolbar span { color: var(--muted); font-size: 13px; }
.changes-only { display: inline-flex; align-items: center; gap: 7px; margin: 0; font-weight: 600; cursor: pointer; }
.changes-only input { width: 17px; height: 17px; margin: 0; accent-color: #24776b; }
.merge-note { margin: 0; padding: 11px 16px; background: #eef5fb; color: #365f80; border-bottom: 1px solid var(--line); }
.diff-table { padding: 0 16px 8px; }
.diff-row { display: grid; grid-template-columns: 80px minmax(0,1.4fr) 24px minmax(0,1.4fr) 130px; gap: 12px; align-items: center; padding: 13px 8px; border-bottom: 1px solid #e5ebe7; }
.diff-row:last-child { border-bottom: 0; }
.diff-head { color: var(--muted); font-size: 12px; padding-top: 10px; padding-bottom: 8px; }
.diff-row.changed { background: #fff8e8; }
.diff-row.protected { background: #fff1e8; }
.diff-row.applies { box-shadow: inset 3px 0 #24776b; }
.field-value { min-width: 0; white-space: pre-wrap; }
.arrow { text-align: center; color: #60756e; font-weight: 700; }
.field-state { justify-self: start; padding: 3px 8px; border-radius: 4px; background: #eef1f3; color: #51625d; font-size: 12px; font-weight: 600; }
.diff-row.changed .field-state { background: #ffe4ad; color: #795014; }
.diff-row.protected .field-state { background: #ffd8c5; color: #843c30; }
.diff-row.applies .field-state { background: #dcefe7; color: #175d52; }
.diff-empty { margin: 0; padding: 18px 16px; color: var(--muted); }
.evidence { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; padding: 16px 0 4px; font-size: 13px; }
.issue { background: #e9eef2; padding: 3px 8px; border-radius: 4px; }
.blocking { margin-top: 14px; padding: 12px 16px; background: #fff2ed; color: #7c352e; border-radius: 5px; }
.blocking ul { margin: 5px 0 0; padding-left: 20px; }
.reason { max-width: 760px; margin-top: 18px; }
.reason textarea { display: block; width: 100%; resize: vertical; }
.decision { margin-top: 12px; }
.confirmation { margin:auto; width:min(36rem,calc(100% - 28px)); max-height:85dvh; overflow:auto; overflow-wrap:anywhere; padding:18px; border:1px solid var(--line); color:inherit; border-radius:6px; background:var(--surface); }
.confirmation p { margin: 8px 0; }
.confirm-list, .protected-confirm ul { margin: 7px 0 0; padding-left: 22px; }
.no-apply { padding: 10px 12px; background: #eef1f3; border-radius: 4px; }
.protected-confirm { margin-top: 12px; padding: 11px 13px; background: #fff1e8; color: #74382e; border-radius: 4px; }
.confirm-meta { color: var(--muted); font-size: 13px; }
.confirm-reason { padding: 10px 12px; background: var(--surface); border: 1px solid var(--line); border-radius: 4px; }
.confirm-actions { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 14px; }
.confirmation .primary.danger { background: #963f36; border-color: #963f36; color: white; }
.result { margin-top: 16px; display: flex; flex-wrap: wrap; gap: 14px; }
.result p { width: 100%; margin: 0; }
.pager { justify-content: center; margin-top: 18px; }
@media (max-width: 760px) {
  .filters { gap:8px; }
  .filters label { min-width:0; flex:1 1 40%; }
  .summary { margin-left: 0; width: 100%; }
  .row { grid-template-columns: minmax(0, 1fr) auto; padding: 16px; gap: 12px; }
  .comparison { grid-column: 1 / -1; grid-row: 2; }
  .badge { justify-self: end; }
  .row > .text-button { grid-column: 1 / -1; justify-self: stretch; min-height: 44px; border-top:1px solid var(--line); }
  .detail { padding: 4px 16px 20px; }
  .cards { grid-template-columns: 1fr; }
  .diff-row { grid-template-columns: 60px minmax(0, 1fr); gap: 7px 10px; }
  .diff-head { display: none; }
  .diff-row .arrow { display: none; }
  .diff-row .before, .diff-row .after, .diff-row .field-state { grid-column: 2; }
  .diff-row .before::before { content: '当前：'; color: var(--muted); font-weight: 600; }
  .diff-row .after::before { content: '提案：'; color: var(--muted); font-weight: 600; }
  .decision button { width: 100%; }
  .confirmation { padding: 14px; }
  .confirm-actions button { width: 100%; }
}
</style>
