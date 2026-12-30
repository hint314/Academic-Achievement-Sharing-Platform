<script setup lang="ts">
import ObjectPicker from './ObjectPicker.vue'
import { onMounted, ref } from 'vue'
import { ApiError, get, write, type Detail } from '../api'
import { auth } from '../auth'

const props = defineProps<{ portal?: string }>()
onMounted(() => { if (!props.portal) void refresh() })
const kinds = { ADD: '添加展示', REMOVE: '移除展示', NEW: '补录成果', CORRECT: '纠正归属' }
const states = { PENDING: '待审核', APPROVED: '已生效', REJECTED: '已驳回', ACCEPTED: '线索已受理', RESOLVED: '已核实办结', CLOSED: '未采纳' }
type Ticket = {
  resolution?: string; resolved_achievement_id?: string
  id: string; portal_id: string; scholar: string; achievement_id: string | null; kind: keyof typeof kinds
  evidence: string; reason: string | null; status: keyof typeof states
}
const stage = ref('PENDING')
const lookup = ref<Record<string,string>>({}), previous = ref<Record<string,string>>({})
const preview = ref<Record<string,Detail>>({})
const rows = ref<Ticket[]>([]), page = ref(1), total = ref(0)
const kind = ref<keyof typeof kinds>('ADD'), target = ref(''), evidence = ref('')
const reasons = ref<Record<string,string>>({})
const busy = ref(false), error = ref(''), notice = ref('')
let last = '', key = ''
async function refresh(next = 1, action?: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = ''
  let saved = false
  try {
    if (action) {
      await action()
      saved = true
    }
    const query = new URLSearchParams({ page: String(next) })
    if (props.portal) query.set('portal_id', props.portal)
    else query.set('stage', stage.value)
    const result = await get<{items: Ticket[]; total: number}>('/me/portal-requests?' + query)
    preview.value = {}
    previous.value = {}
    rows.value = result.items
    total.value = result.total
    page.value = next
  } catch (e) {
    if (saved || (e instanceof ApiError && [401, 403].includes(e.status))) {
      // 写入已成功或权限变化时，不再允许操作旧列表。
      rows.value = []
      total.value = 0
      page.value = next
    }
    if (e instanceof ApiError && [404, 409].includes(e.status)) {
      preview.value = {}
      previous.value = {}
    }
    error.value = saved ? '列表更新失败，请点击“刷新申请”查看最新结果，无需重复提交。'
      : e instanceof Error ? e.message : '请求失败，请刷新重试'
  } finally { busy.value = false }
}
function switchStage() {
  rows.value = []
  total.value = 0
  page.value = 1
  reasons.value = {}
  void refresh()
}
async function inspect(row: Ticket) {
  const id = row.achievement_id || lookup.value[row.id]
  if (!id || !/^[1-9][0-9]{0,19}$/.test(id)) {
    error.value = '请填写有效的成果编号'
    return
  }
  error.value = notice.value = ''
  busy.value = true
  delete preview.value[row.id]
  delete previous.value[row.id]
  try {
    preview.value[row.id] = await get<Detail>('/achievements/' + id)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '无法读取成果'
  } finally { busy.value = false }
}
function finish(row: Ticket, confirm: boolean) {
  const detail = preview.value[row.id]
  if (confirm && (!detail || (row.kind === 'CORRECT' && !previous.value[row.id]))) return
  return refresh(rows.value.length === 1 && page.value > 1 ? page.value - 1 : page.value, async () => {
    await write('/admin/portal-requests/' + row.id + '/resolve', {
      confirm, reason: reasons.value[row.id],
      ...(confirm && detail ? { achievement_id: detail.id, expected_version: detail.version,
        previous_scholar_id: previous.value[row.id] } : {}),
    }, auth.session?.csrf_token)
    delete reasons.value[row.id]
    notice.value = confirm ? '已核实办结，申请人可查看结果。' : '线索已关闭，未修改成果。'
  })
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
  <component :is="portal ? 'details' : 'section'" class="requests" @toggle="portal && ($event.target as HTMLDetailsElement).open && refresh()">
    <h2 v-if="!portal" class="sr-only">学者申请处理</h2>
    <summary v-if="portal">管理成果与查看申请</summary>
    <p>添加和移除只改变门户展示。补录与归属纠错需另行核实，受理后不会自动发布或改写署名。</p>
    <label v-if="!portal">办理阶段
      <select v-model="stage" :disabled="busy" @change="switchStage">
        <option value="PENDING">待审核</option>
        <option value="ACCEPTED">已受理待核实</option>
        <option value="FINISHED">线索办理记录</option>
      </select>
    </label>
    <form v-if="portal" @submit.prevent="submit">
      <label>申请类型<select v-model="kind" :disabled="busy">
        <option v-for="(title, code) in kinds" :key="code" :value="code">{{ title }}</option>
      </select></label>
      <ObjectPicker v-if="kind !== 'NEW'" label="检索申请成果" v-model="target" :disabled="busy" />
      <details v-if="kind !== 'NEW'"><summary>手动填写成果编号</summary>
        <label>成果编号（见成果详情）
        <input v-model.trim="target" inputmode="numeric" pattern="[1-9][0-9]{0,19}" required :disabled="busy">
        </label>
      </details>
      <label>说明与依据<textarea v-model.trim="evidence" placeholder="请提供题名、来源链接或 DOI，避免填写个人隐私信息"
        required minlength="4" maxlength="1000" :disabled="busy" /></label>
      <button class="primary" :disabled="busy || evidence.length < 4 || (kind !== 'NEW' && !target)">提交成果申请</button>
    </form>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <button :disabled="busy" @click="refresh(page)">{{ busy ? '处理中…' : '刷新申请' }}</button>
    <p v-if="!busy && !error && !total">{{ portal ? '暂无申请记录' : stage === 'PENDING' ? '暂无待审申请' : '此阶段暂无记录' }}</p>
    <article v-for="r in rows" :key="r.id">
      <strong>{{ r.scholar }} · {{ kinds[r.kind] }} · {{ states[r.status] }}</strong>
      <span v-if="r.achievement_id"> · 成果编号 {{ r.achievement_id }}</span>
      <p>{{ r.evidence }}</p>
      <p v-if="r.reason">审核意见：{{ r.reason }}</p>
      <p v-if="r.resolution">办理结果：{{ r.resolution }}
        <RouterLink v-if="r.resolved_achievement_id" :to="'/achievements/' + r.resolved_achievement_id">查看成果 {{ r.resolved_achievement_id }}</RouterLink>
      </p>
      <template v-if="!portal && r.status === 'ACCEPTED'">
        <ObjectPicker v-if="r.kind === 'NEW'" label="查找已入库成果" v-model="lookup[r.id]" :disabled="busy" @update:model-value="delete preview[r.id]" />
        <details v-if="r.kind === 'NEW'"><summary>手动填写已入库编号</summary>
          <label>已入库的公开成果编号
          <input v-model.trim="lookup[r.id]" inputmode="numeric" maxlength="20" :disabled="busy" @input="delete preview[r.id]">
          </label>
        </details>
        <button :disabled="busy" @click="inspect(r)">预览并核对成果</button>
        <section v-if="preview[r.id]">
          <h3>{{ preview[r.id]!.title }} · v{{ preview[r.id]!.version }}</h3>
          <p>当前署名：{{ preview[r.id]!.authors.map(a => a.name + ' #' + a.id).join('、') }}</p>
          <p>来源：{{ preview[r.id]!.sources.map(s => s.name).join('、') }}</p>
          <label v-if="r.kind === 'CORRECT'">将以下署名归属转给 {{ r.scholar }}（门户 {{ r.portal_id }}）
            <select v-model="previous[r.id]" :disabled="busy">
              <option disabled value="">选择原学者</option>
              <option v-for="a in preview[r.id]!.authors" :key="a.id" :value="a.id">{{ a.name }} #{{ a.id }}</option>
            </select>
          </label>
        </section>
        <label>办理依据（申请人可见）<textarea v-model.trim="reasons[r.id]" maxlength="500" :disabled="busy" /></label>
        <button :disabled="busy || !preview[r.id] || (r.kind === 'CORRECT' && !previous[r.id]) || (reasons[r.id]?.length ?? 0) < 2" @click="finish(r, true)">
          {{ r.kind === 'NEW' ? '确认入库并办结' : '确认修改公开归属' }}
        </button>
        <button :disabled="busy || (reasons[r.id]?.length ?? 0) < 2" @click="finish(r, false)">不采纳并关闭</button>
      </template>
      <template v-if="!portal && r.status === 'PENDING'">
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
  </component>
</template>
<style scoped>
.requests { margin: 20px 0; overflow-wrap: anywhere; min-width: 0; }
summary { cursor: pointer; font-weight: 600; }
label { display: grid; gap: 6px; max-width: 42rem; margin-bottom: 12px; }
input,textarea,select { min-width: 0; padding: 10px; font: inherit; }
article { border-top: 1px solid #d9d4cb; padding: 16px 0; }
button { margin: 4px 8px 12px 0; }
</style>
