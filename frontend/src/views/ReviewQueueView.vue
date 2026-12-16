<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ApiError } from '../api'
import { auth, clearIdentity } from '../auth'
import {
  blockingReasonNames, reviewIssueNames, reviewKindNames, reviewStatusNames,
  type ReviewDetail, type ReviewKind, type ReviewStatus, type ReviewsApi,
} from '../reviews'

const props = defineProps<{ client?: ReviewsApi }>()
const admin = computed(() => auth.session?.account.active && auth.session.account.role === 'ADMIN' ? auth.session : null)
const denied = ref(false)
const items = ref<ReviewDetail[]>([])
const total = ref(0), page = ref(1)
const statusFilter = ref<ReviewStatus | ''>('REVIEW_REQUIRED')
const kindFilter = ref<ReviewKind | ''>('')
const loading = ref(false), busy = ref(false), error = ref(''), notice = ref('')
const selectedId = ref(''), selected = ref<ReviewDetail | null>(null)
const reason = ref('')
let commandKey = '', commandSignature = ''

const pages = computed(() => Math.max(1, Math.ceil(total.value / 20)))
const pending = computed(() => selected.value?.status === 'REVIEW_REQUIRED')
const canApprove = computed(() => pending.value && selected.value?.approvable
  && reason.value.trim().length >= 4 && !busy.value)
const canReject = computed(() => pending.value && reason.value.trim().length >= 4 && !busy.value)
const approveLabel = computed(() => selected.value?.kind === 'CANDIDATE_DUPLICATE' ? '批准并合并来源' : '批准并发布变更')

function proposedText(value: unknown) {
  return value === null || value === undefined || value === '' ? '未提供' : String(value)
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
    if (selectedId.value && !result.items.some(item => item.id === selectedId.value)) {
      selectedId.value = ''; selected.value = null
    }
  } catch (cause) {
    fail(cause)
  } finally {
    loading.value = false
  }
}

async function openDetail(item: ReviewDetail) {
  const client = props.client
  if (!client || busy.value) return
  if (selectedId.value === item.id) {
    selectedId.value = ''; selected.value = null; return
  }
  selectedId.value = item.id
  selected.value = item
  error.value = notice.value = ''
  reason.value = ''
  commandKey = commandSignature = ''
  try {
    const latest = await client.detail(item.id)
    if (selectedId.value === item.id) replaceDetail(latest)
  } catch (cause) {
    if (selectedId.value === item.id) fail(cause)
  }
}

function signature(decision: 'approve' | 'reject') {
  const item = selected.value
  return [item?.id, item?.version, decision, reason.value.trim()].join('|')
}

async function decide(decision: 'approve' | 'reject') {
  const client = props.client, session = admin.value, item = selected.value
  if (!client || !session || !item || !pending.value || busy.value) return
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
    const completed = { ...item, status: receipt.status, version: receipt.version }
    replaceDetail(completed)
    try {
      replaceDetail(await client.detail(receipt.id))
    } catch {
      // 写入已经成功，详情刷新失败不能让界面误以为需要再次提交。
      notice.value += ' 详情暂未刷新，请稍后点击“刷新”查看复核记录。'
    }
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 409) {
      try {
        const latest = await client.detail(item.id)
        replaceDetail(latest)
        notice.value = '记录已经变化，页面已刷新，请核对后重新操作。'
      } catch (retryError) { fail(retryError) }
    } else fail(cause)
  } finally {
    busy.value = false
  }
}

watch([statusFilter, kindFilter], () => {
  page.value = 1
  void load(1)
})
watch([admin, () => props.client], () => {
  items.value = []; total.value = 0; page.value = 1
  selected.value = null; selectedId.value = ''
  denied.value = false; error.value = notice.value = reason.value = ''
  commandKey = commandSignature = ''
  void load(1)
}, { immediate: true })
</script>

<template>
  <section class="reviews">
    <div class="heading">
      <div><div class="eyebrow">Metadata governance</div><h1>去重与来源复核</h1></div>
      <button v-if="admin && client && !denied" class="secondary-button" :disabled="loading || busy" @click="load()">刷新</button>
    </div>
    <p v-if="!admin || denied" class="form-error" role="alert">仅管理员可以处理去重与来源复核，请检查登录状态和账号权限。</p>
    <p v-else-if="!client" class="empty">复核服务尚未接入。</p>
    <template v-else>
      <div class="filters">
        <label>复核状态
          <select v-model="statusFilter">
            <option value="">全部状态</option>
            <option v-for="(label, value) in reviewStatusNames" :key="value" :value="value">{{ label }}</option>
          </select>
        </label>
        <label>复核类型
          <select v-model="kindFilter">
            <option value="">全部类型</option>
            <option v-for="(label, value) in reviewKindNames" :key="value" :value="value">{{ label }}</option>
          </select>
        </label>
        <span class="summary">共 {{ total }} 项</span>
      </div>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      <p v-if="notice" class="form-success" role="status">{{ notice }}</p>
      <p v-if="loading && !items.length" class="loading" role="status">正在读取待复核记录…</p>
      <p v-else-if="!items.length && !error" class="empty">当前筛选下没有复核记录。</p>
      <div v-if="items.length" class="queue">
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
            <button class="text-button" :aria-expanded="selectedId === item.id" :disabled="busy"
              @click="openDetail(item)">{{ selectedId === item.id ? '收起' : '查看详情' }}</button>
          </div>
          <div v-if="selectedId === item.id && selected" class="detail">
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
                <small>年份 {{ proposedText(selected.proposed.year) }} · 修订 {{ selected.source_revision_id }}</small>
              </section>
            </div>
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
                <textarea v-model="reason" rows="3" maxlength="1000" placeholder="写明批准或驳回所依据的标识、版本与证据。"></textarea>
              </label>
              <div class="decision">
                <button class="primary" :disabled="!canApprove" @click="decide('approve')">{{ approveLabel }}</button>
                <button class="danger-button" :disabled="!canReject" @click="decide('reject')">驳回并保留原版</button>
              </div>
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
    </template>
  </section>
</template>

<style scoped>
.reviews { overflow-wrap: anywhere; }
.heading, .row, .decision, .pager { display: flex; align-items: center; flex-wrap: wrap; gap: 14px; }
.heading { justify-content: space-between; }
.heading h1 { margin-bottom: 0; }
.filters { display: flex; align-items: end; flex-wrap: wrap; gap: 16px; margin-bottom: 18px; }
.filters label { margin: 0; min-width: 180px; }
.filters select { display: block; width: 100%; margin-top: 5px; }
.summary { margin-left: auto; color: #526b64; font-size: 13px; }
.queue { background: white; border: 1px solid #dce4de; border-radius: 6px; overflow: hidden; font-size: 14px; }
article { border-top: 1px solid #dfe7e2; }
article:first-child { border-top: 0; }
.row { display: grid; grid-template-columns: 1fr 1.8fr auto auto; padding: 18px 24px; gap: 22px; }
.identity, .comparison { display: grid; gap: 5px; min-width: 0; }
.identity span, .comparison span, .evidence, small { color: #526b64; }
.badge { font-size: 13px; background: #eef1f3; padding: 3px 10px; border-radius: 4px; }
.REVIEW_REQUIRED { background: #fff2d9; color: #85541c; }
.PASSED { background: #e4f3eb; color: #235f58; }
.REJECTED { background: #fff2ed; color: #963f36; }
.detail { padding: 4px 24px 24px; }
.cards { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.cards section, .result { background: #f4f7f5; border-radius: 5px; padding: 16px; }
.cards h2 { margin: 0 0 8px; font-size: 16px; }
.cards p { margin-bottom: 5px; }
.evidence { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; padding: 16px 0 4px; font-size: 13px; }
.issue { background: #e9eef2; padding: 3px 8px; border-radius: 4px; }
.blocking { margin-top: 14px; padding: 12px 16px; background: #fff2ed; color: #7c352e; border-radius: 5px; }
.blocking ul { margin: 5px 0 0; padding-left: 20px; }
.reason { max-width: 760px; margin-top: 18px; }
.reason textarea { display: block; width: 100%; resize: vertical; }
.decision { margin-top: 12px; }
.result { margin-top: 16px; display: flex; flex-wrap: wrap; gap: 14px; }
.result p { width: 100%; margin: 0; }
.pager { justify-content: center; margin-top: 18px; }
@media (max-width: 760px) {
  .summary { margin-left: 0; width: 100%; }
  .row { grid-template-columns: minmax(0, 1fr) auto; padding: 16px; gap: 12px; }
  .comparison { grid-column: 1 / -1; grid-row: 2; }
  .badge { justify-self: end; }
  .row > .text-button { grid-column: 1 / -1; justify-self: start; min-height: 36px; }
  .detail { padding: 4px 16px 20px; }
  .cards { grid-template-columns: 1fr; }
  .decision button { width: 100%; }
}
</style>
