<script setup lang="ts">
import { ref } from 'vue'
import { get, write } from '../api'
import { auth } from '../auth'

const props = defineProps<{ portal?: string }>()
const kinds = { ADD: '添加展示', REMOVE: '移除展示', NEW: '补录成果', CORRECT: '纠正归属' }
const states = { PENDING: '待审核', APPROVED: '已生效', REJECTED: '已驳回', ACCEPTED: '线索已受理' }
type Ticket = {
  id: string; scholar: string; achievement_id: string | null; kind: keyof typeof kinds
  evidence: string; reason: string | null; status: keyof typeof states
}
const rows = ref<Ticket[]>([]), page = ref(1), total = ref(0)
const kind = ref<keyof typeof kinds>('ADD'), target = ref(''), evidence = ref('')
const reasons = ref<Record<string,string>>({})
const busy = ref(false), error = ref(''), notice = ref('')
let last = '', key = ''
async function refresh(next = 1, action?: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = ''
  try {
    if (action) await action()
    const query = new URLSearchParams({ page: String(next) })
    if (props.portal) query.set('portal_id', props.portal)
    const result = await get<{items: Ticket[]; total: number}>('/me/portal-requests?' + query)
    rows.value = result.items
    total.value = result.total
    page.value = next
  } catch (e) {
    error.value = e instanceof Error ? e.message : '请求失败，请刷新重试'
  } finally { busy.value = false }
}
function submit() {
  return refresh(1, async () => {
    const body = { kind: kind.value, achievement_id: kind.value === 'NEW' ? null : target.value, evidence: evidence.value }
    const signature = JSON.stringify(body)
    if (last !== signature) { key = crypto.randomUUID(); last = signature }
    await write('/me/portals/' + props.portal + '/requests', { ...body, request_key: key }, auth.session?.csrf_token)
    last = target.value = evidence.value = ''
    notice.value = '申请已提交，可在下方查看进度。'
  })
}
function decide(row: Ticket, approve: boolean) {
  return refresh(rows.value.length === 1 && page.value > 1 ? page.value - 1 : page.value, async () => {
    await write('/admin/portal-requests/' + row.id, { approve, reason: reasons.value[row.id] }, auth.session?.csrf_token)
    delete reasons.value[row.id]
    notice.value = '申请已处理。'
  })
}
</script>
<template>
  <details class="requests" @toggle="($event.target as HTMLDetailsElement).open && refresh()">
    <summary>{{ portal ? '管理成果与查看申请' : '审核学者成果申请' }}</summary>
    <p>添加和移除只改变门户展示。补录与归属纠错需另行核实，受理后不会自动发布或改写署名。</p>
    <form v-if="portal" @submit.prevent="submit">
      <label>申请类型<select v-model="kind" :disabled="busy">
        <option v-for="(title, code) in kinds" :key="code" :value="code">{{ title }}</option>
      </select></label>
      <label v-if="kind !== 'NEW'">成果编号（见成果详情）
        <input v-model.trim="target" inputmode="numeric" pattern="[1-9][0-9]{0,19}" required :disabled="busy">
      </label>
      <label>说明与依据<textarea v-model.trim="evidence" placeholder="请提供题名、来源链接或 DOI，避免填写个人隐私信息"
        required minlength="4" maxlength="1000" :disabled="busy" /></label>
      <button class="primary" :disabled="busy || evidence.length < 4">提交成果申请</button>
    </form>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <button :disabled="busy" @click="refresh(page)">{{ busy ? '处理中…' : '刷新申请' }}</button>
    <p v-if="!busy && !error && !total">{{ portal ? '暂无申请记录' : '暂无待审申请' }}</p>
    <article v-for="r in rows" :key="r.id">
      <strong>{{ r.scholar }} · {{ kinds[r.kind] }} · {{ states[r.status] }}</strong>
      <span v-if="r.achievement_id"> · 成果编号 {{ r.achievement_id }}</span>
      <p>{{ r.evidence }}</p>
      <p v-if="r.reason">审核意见：{{ r.reason }}</p>
      <template v-if="!portal">
        <label>审核意见（申请人可见）<textarea v-model.trim="reasons[r.id]" maxlength="500" :disabled="busy" /></label>
        <button :disabled="busy || (reasons[r.id]?.length ?? 0) < 2" @click="decide(r, true)">
          {{ ['NEW','CORRECT'].includes(r.kind) ? '受理线索' : '批准展示变更' }}
        </button>
        <button :disabled="busy || (reasons[r.id]?.length ?? 0) < 2" @click="decide(r, false)">驳回申请</button>
      </template>
    </article>
    <div v-if="page > 1 || total > 20">
      <button :disabled="busy || page === 1" @click="refresh(page - 1)">上一页</button>
      第 {{ page }} 页，共 {{ total }} 条
      <button :disabled="busy || page * 20 >= total" @click="refresh(page + 1)">下一页</button>
    </div>
  </details>
</template>
<style scoped>
.requests { margin: 20px 0; overflow-wrap: anywhere; min-width: 0; }
summary { cursor: pointer; font-weight: 600; }
label { display: grid; gap: 6px; max-width: 42rem; margin-bottom: 12px; }
input,textarea,select { min-width: 0; padding: 10px; font: inherit; }
article { border-top: 1px solid #d9d4cb; padding: 16px 0; }
button { margin: 4px 8px 12px 0; }
</style>
