<script setup lang="ts">
import ObjectPicker from './ObjectPicker.vue'
import CatalogImport from './CatalogImport.vue'
import { computed, onMounted, ref } from 'vue'
import { get, write } from '../api'
import { auth } from '../auth'

interface Category { id: string; name: string; code: string; aliases: string[]; version: string; parent_id: string | null; taxonomy: string }
interface Work { title: string; version: string; primary: string; field_ids: string[]; latest_review_id?: string | null }
interface Change { before: Category | null; after: Category; time: string; actor: string }
const path = '/admin/catalog/'
const items = ref<Category[]>([]), history = ref<Change[]>([]), selected = ref<Category>()
const sources = ref<{ id: string; name: string; url: string; mapping?: Record<string,string> }[]>([])
interface Manual {
  id?: number; version?: string; name: string; url: string; license_note: string
  enabled: boolean; license_status: string; interval_minutes: number; rate_limit: number
  mapping: Record<string,string>
}
function blank(): Manual {
  return { name: '', url: '', license_note: '', enabled: false, license_status: 'PENDING',
    interval_minutes: 60, rate_limit: 1, mapping: {} }
}
const manual = ref<Manual[]>([]), draft = ref(blank()), mapping = ref('{}')
const metrics = ref<{ finished: number; failed: number; failure_rate: number | null; stale_tasks: number
  pending_claims: number; pending_reviews: number; oldest_dirty_work_seconds: number | null; dirty_records: number | null; server_errors: number }>()
function editSource(item: Manual) {
  draft.value = { ...item }
  mapping.value = JSON.stringify(item.mapping)
}
async function refreshAdmin() {
  manual.value = await get(path + 'manual-sources')
  metrics.value = await get(path + 'operations')
}
const mappingError = computed(() => {
  try {
    const data = JSON.parse(mapping.value)
    if (!data || typeof data !== 'object' || Array.isArray(data)) return '请使用 JSON 对象，留空映射请填写 {}。'
    const entries = Object.entries(data)
    if (entries.length > 12) return '最多可设置 12 项映射。'
    if (entries.some(([key,value]) => !key.trim() || key.length > 80 || typeof value !== 'string' || !value.trim())) return '请检查原字段名称和目标字段名。'
    if (new Set(Object.values(data)).size !== entries.length) return '目标字段不能重复。'
    return ''
  } catch { return 'JSON 格式错误，请核对双引号、逗号和花括号。' }
})
async function saveSource() {
  if (mappingError.value) return
  const saved = await post<{ id: string }>('manual-sources', { ...draft.value, mapping: JSON.parse(mapping.value) })
  editSource(blank())
  message.value = '来源已保存，编号 ' + saved.id
  sources.value = await get(path + 'sources')
  await refreshAdmin()
}
const q = ref(''), parent = ref(''), code = ref(''), name = ref(''), aliases = ref('')
const workId = ref(''), work = ref<Work>(), secondary = ref('')
const busy = ref(false), error = ref(''), message = ref('')
const trail = ref<Category[]>([])
async function run(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = message.value = ''
  try { await fn() }
  catch (e) { error.value = e instanceof Error ? e.message : '操作失败，请稍后重试' }
  finally { busy.value = false }
}
function post<T>(url: string, body: unknown) {
  return write<T>(path + url, body, auth.session?.csrf_token)
}
async function list() {
  const params = new URLSearchParams()
  if (q.value.trim()) params.set('q', q.value.trim())
  else if (trail.value.length) params.set('parent', trail.value.at(-1)!.id)
  items.value = await get(path + 'fields?' + params)
}
function edit(item?: Category) {
  selected.value = item
  code.value = item?.code ?? ''
  name.value = item?.name ?? ''
  aliases.value = item?.aliases.join('、') ?? ''
  parent.value = item ? item.parent_id ?? '' : trail.value.at(-1)?.id ?? ''
  history.value = []
}
function browse(item?: Category) {
  if (item) trail.value.push(item)
  else trail.value.pop()
  q.value = ''
  edit()
  void run(list)
}
function selectField(item: Category) {
  edit(item)
  void run(async () => { history.value = await get(path + 'fields/' + item.id + '/history') })
}
async function save() {
  const item = await post<Category>('fields', { id: selected.value?.id, version: selected.value?.version,
    name: name.value, code: code.value, aliases: aliases.value.split(/[、,，]/).map(s => s.trim()).filter(Boolean),
    parent_id: parent.value || null })
  edit(item)
  message.value = '已保存领域 #' + item.id
  await list()
  history.value = await get(path + 'fields/' + item.id + '/history')
}
const reviewId = ref(''), undoReason = ref(''), confirmed = ref(false)
const snapshots = ref<{ id: string; definition: string; taxonomy_versions: string[]
  result: { total: number; generated_at: string; by_field: { key: string; label: string; count: number }[] } }[]>()
async function readSnapshots(before?: string) {
  snapshots.value = await get(path + 'statistics-history' + (before ? '?before=' + before : ''))
}
async function undoSource() {
  if (!work.value || !confirmed.value) return
  confirmed.value = false
  await post('works/' + workId.value + '/undo-source', {
    review_id: reviewId.value, version: work.value.version, reason: undoReason.value,
  })
  work.value = undefined
  message.value = '来源已退回复核，请刷新队列'
}
async function readWork() {
  if (!/^[1-9][0-9]{0,19}$/.test(workId.value)) throw new Error('请先选择公开成果')
  reviewId.value = undoReason.value = ''
  confirmed.value = false
  work.value = undefined
  work.value = await get<Work>(path + 'works/' + workId.value)
  secondary.value = work.value.field_ids.join('、')
}
async function saveLinks() {
  if (!work.value) return
  work.value = await post<Work>('works/' + workId.value, { version: work.value.version,
    field_ids: secondary.value.split(/[、,， ]+/).filter(Boolean) })
  secondary.value = work.value.field_ids.join('、')
  confirmed.value = false
  reviewId.value = ''
  message.value = '已保存辅助领域'
}
const featureLabels = { orcid: 'ORCID', institution: '机构', name: '姓名', domain: '公开域名', coauthors: '合作者', fields: '研究领域' }
interface Identity {
  id:string; title:string; original:string; candidate:string; source:string; score:number; reason?:string
  evidence:{ name:string; features: Record<keyof typeof featureLabels,number> }
}
const state = ref('PENDING'), page = ref(1), identities = ref<Identity[]>([])
const reasons = ref<Record<string,string>>({})
async function loadQueue(next = 1) {
  identities.value = []
  page.value = next
  identities.value = await get(path + 'identities?state=' + state.value + '&page=' + next)
}
async function decide(id: string, action: 'CONFIRMED' | 'SEPARATE') {
  await post('identities/' + id, { action, reason: reasons.value[id] })
  delete reasons.value[id]
  message.value = '已记录署名决定'
  await loadQueue(identities.value.length === 1 && page.value > 1 ? page.value - 1 : page.value)
}
const initialized = ref(false)
onMounted(() => {
  void run(async () => {
    initialized.value = false
    await list()
    sources.value = await get(path + 'sources')
    initialized.value = true
  })
})
</script>

<template>
  <section class="catalog" aria-label="目录工具">
    <h2 class="sr-only">领域与来源工具</h2>
    <p v-if="error" role="alert">{{ error }}</p>
    <p role="status">{{ busy ? '正在处理…' : message }}</p>
    <fieldset :disabled="busy">
      <details name="catalog-task" open>
        <summary>领域分类与别名</summary>
        <form @submit.prevent="run(list)">
          <input v-model="q" aria-label="查找领域" placeholder="名称、编码或别名" maxlength="100">
          <button>查找领域</button>
          <button type="button" @click="edit()">新建领域</button>
        </form>
        <p>{{ q ? '搜索结果' : ['全部领域', ...trail.map(t => t.name)].join(' / ') }}
          <button v-if="trail.length" @click="browse()">上一级</button>
        </p>
        <ul>
          <li v-for="item in items" :key="item.id">
            <button :aria-pressed="selected?.id === item.id" @click="selectField(item)">#{{ item.id }} {{ item.name }} · {{ item.code }}</button>
            <button @click="browse(item)">子领域</button>
          </li>
        </ul>
        <p v-if="items.length === 100">仅列前 100 项，请输入关键词缩小范围。</p>
        <p v-else-if="!items.length">暂无匹配领域</p>
        <h3>{{ selected ? '编辑领域 #' + selected.id : '新建领域' }}</h3>
        <form @submit.prevent="run(save)">
          <label>领域名称<input v-model.trim="name" required maxlength="100"></label>
          <label>领域编码<input v-model.trim="code" required maxlength="40" :readonly="!!selected && selected.taxonomy !== 'manual-v1'"></label>
          <ObjectPicker field label="查找上级领域" v-model="parent" :exclude="selected?.id" />
          <details class="manual"><summary>按编号指定上级</summary>
            <label>上级编号<input v-model.trim="parent" pattern="[1-9][0-9]*" placeholder="留空为根领域"></label>
          </details>
          <label>别名<input v-model.trim="aliases" placeholder="用顿号分隔"></label>
          <button class="primary">保存领域</button>
        </form>
        <details v-if="history.length">
          <summary>查看变更记录</summary>
          <p v-for="h in history" :key="h.after.version">
            {{ new Date(h.time).toLocaleString() }} · 操作人 #{{ h.actor }} · 版本 {{ h.after.version }}
            {{ h.after.name }}（{{ h.after.code }}）· 上级 {{ h.after.parent_id || '无' }} · 别名 {{ h.after.aliases.join('、') || '无' }}
          </p>
        </details>
      </details>
      <details name="catalog-task">
        <summary>成果辅助领域与来源撤销</summary>
        <form @submit.prevent="run(readWork)">
          <ObjectPicker label="查找公开成果" v-model="workId" @update:model-value="work = undefined" />
          <details class="manual"><summary>按编号读取</summary>
            <label>成果编号<input v-model.trim="workId" pattern="[1-9][0-9]*" @input="work = undefined"></label>
          </details>
          <button class="secondary-button" :disabled="!/^[1-9][0-9]{0,19}$/.test(workId)">读取成果</button>
        </form>
        <form v-if="work" @submit.prevent="run(saveLinks)">
          <p>{{ work.title }} · 主领域 #{{ work.primary }}</p>
          <ObjectPicker :key="workId" field multiple label="添加辅助领域" v-model="secondary" :exclude="work.primary" />
          <details class="manual"><summary>按编号批量添加</summary>
            <label>辅助领域编号<input v-model.trim="secondary" placeholder="用顿号分隔，留空清除"></label>
          </details>
          <button class="primary">保存辅助领域</button>
        </form>
        <details v-if="work" class="undo">
          <summary>撤销最近一次来源关联</summary>
          <form @submit.prevent="run(undoSource)">
          <p class="wide">仅可撤销《{{ work.title }}》最近一次重复来源关联，保留原始记录并退回复核。</p>
          <button class="secondary-button" type="button" v-if="work.latest_review_id" @click="reviewId = work.latest_review_id; confirmed = false">选用最近关联 #{{ work.latest_review_id }}</button>
          <label>关联复核编号<input v-model.trim="reviewId" required pattern="[1-9][0-9]*" @input="confirmed = false"></label>
          <label>撤销关联依据<input v-model.trim="undoReason" minlength="4" maxlength="500" required @input="confirmed = false"></label>
          <label>已核对来源及版本 {{ work.version }}<input type="checkbox" v-model="confirmed" required></label>
          <button class="danger-button" :disabled="!confirmed">撤销最近关联</button>
          </form>
        </details>
      </details>
      <details name="catalog-task" @toggle="($event.target as HTMLDetailsElement).open && run(() => loadQueue())">
        <summary>学者消歧与历史决定</summary>
        <label>署名状态<select v-model="state" @change="run(() => loadQueue())">
          <option value="PENDING">待核实</option>
          <option value="CONFIRMED">已确认同一人</option>
          <option value="SEPARATE">分别保留</option>
          <option value="AUTO">自动关联</option>
        </select></label>
        <p v-if="!busy && !identities.length">当前页暂无署名记录</p>
        <article v-for="item in identities" :key="item.id">
          <h3>{{ item.title }}</h3>
          <p>原署名 {{ item.original }} · 候选人 {{ item.evidence.name }} #{{ item.candidate }} · 得分 {{ item.score }}</p>
          <p><a :href="item.source" target="_blank" rel="noopener noreferrer">核对原始来源</a></p>
          <ul>
            <li v-for="(title, key) in featureLabels" :key="key">{{ title }} · {{ item.evidence.features[key] ? (item.evidence.features[key] * 100).toFixed(0) + '%' : '不匹配或缺少证据' }}</li>
          </ul>
          <p v-if="item.reason">历史决定依据：{{ item.reason }}</p>
          <template v-if="state === 'PENDING'">
            <label>判断依据<textarea v-model.trim="reasons[item.id]" maxlength="500" /></label>
            <button :disabled="(reasons[item.id]?.length ?? 0) < 4" @click="run(() => decide(item.id,'CONFIRMED'))">确认同一人</button>
            <button :disabled="(reasons[item.id]?.length ?? 0) < 4" @click="run(() => decide(item.id,'SEPARATE'))">分别保留</button>
            <button @click="delete reasons[item.id]">暂不决定</button>
          </template>
        </article>
        <button :disabled="page === 1" @click="run(() => loadQueue(page - 1))">上一页</button>
        <button @click="run(() => loadQueue(page))">刷新署名记录</button>
        <button :disabled="identities.length < 20" @click="run(() => loadQueue(page + 1))">下一页</button>
      </details>
      <details name="catalog-task" v-if="initialized" @toggle="($event.target as HTMLDetailsElement).open && run(refreshAdmin)">
        <summary>手工来源与运行监控</summary>
        <button type="button" @click="run(refreshAdmin)">刷新运行指标</button>
        <p v-if="metrics">
          累计终态任务 {{ metrics.finished }}，失败 {{ metrics.failed }}，失败率
          {{ metrics.failure_rate === null ? '暂无数据' : (100 * metrics.failure_rate).toFixed(1) + '%' }}。
          超过五分钟无心跳 {{ metrics.stale_tasks }}，待认领审核 {{ metrics.pending_claims }}，
          待复核 {{ metrics.pending_reviews }}，待更新索引 {{ metrics.dirty_records ?? '未启用' }}，
          当前进程服务端错误 {{ metrics.server_errors }} 次。
          <span v-if="metrics.oldest_dirty_work_seconds != null">待更新成果距最早修改已有 {{ metrics.oldest_dirty_work_seconds }} 秒（非实际排队时长）。</span>
        </p>
        <p>仅登记公开元数据。频率与限速用于记录来源要求，保存不会启动采集。停用阻止新导入，撤销许可会影响已有成果的公开范围。</p>
        <button type="button" @click="editSource(blank())">新增手工来源</button>
        <ul><li v-for="item in manual" :key="item.id">
          <button type="button" @click="editSource(item)">编辑 {{ item.name }}</button>
          {{ item.enabled ? '启用' : '停用' }} · {{ item.license_status }}
        </li></ul>
        <form @submit.prevent="run(saveSource)">
          <label>来源名称<input v-model.trim="draft.name" required maxlength="100"></label>
          <label>HTTPS 入口<input v-model.trim="draft.url" type="url" :readonly="!!draft.id" required></label>
          <label>许可依据<input v-model.trim="draft.license_note" required minlength="5" maxlength="500"></label>
          <label>许可状态<select v-model="draft.license_status">
            <option value="PENDING">待核准</option><option value="APPROVED">已核准</option><option value="DENIED">已撤销</option>
          </select></label>
          <label>间隔（分钟）<input v-model.number="draft.interval_minutes" type="number" min="1" max="525600" required></label>
          <label>每分钟上限<input v-model.number="draft.rate_limit" type="number" min="1" max="1000" required></label>
          <label>启用登记<input type="checkbox" v-model="draft.enabled"></label>
          <label class="wide">字段映射 JSON（例如 {"标题":"title"}）<textarea v-model="mapping" required :aria-invalid="!!mappingError" :aria-describedby="mappingError ? 'mapping-error' : undefined" /></label>
          <p id="mapping-error" v-if="mappingError" role="alert" class="form-error">{{ mappingError }}</p>
          <button class="primary" :disabled="!!mappingError">保存手工来源</button>
        </form>
      </details>
      <details name="catalog-task">
        <summary>历史统计与分类版本</summary>
        <button @click="run(() => readSnapshots())">读取历史统计</button>
        <p v-if="snapshots && !snapshots.length">暂无有效历史快照</p>
        <details v-for="record in snapshots" :key="record.id">
          <summary>#{{ record.id }} · {{ record.result.generated_at }} · {{ record.result.total }} 项</summary>
          <p>存档时的统计口径 {{ record.definition }} · 分类版本 {{ record.taxonomy_versions.join('、') }}</p>
          <ul><li v-for="f in record.result.by_field" :key="f.key">{{ f.label }} · {{ f.count }} 项</li></ul>
        </details>
        <button v-if="snapshots?.length === 10" @click="run(() => readSnapshots(snapshots?.[9]?.id))">读取更早记录</button>
      </details>
      <details name="catalog-task">
        <summary>按来源导入</summary>
        <CatalogImport :sources="sources" :selected="selected" :submit="body => post('import', body)" />
      </details>
    </fieldset>
  </section>
</template>

<style scoped>
.catalog { margin: 1rem 0; overflow-wrap: anywhere; }
.manual { margin-right:auto; max-width:100%; }
.manual summary { font-size:14px; color:var(--muted); font-weight:400; }
.undo { border-top:1px dashed var(--line); padding:6px 0; }
fieldset > details { border-top:1px solid var(--line); padding:4px 0; }
fieldset > details[open] > summary { color:var(--accent); }
summary { cursor:pointer; font-weight:600; }
fieldset { min-width:0; border:0; padding:0; }
form,li { display:flex; flex-wrap:wrap; align-items:end; gap:10px; margin:10px 0; }
label { display:grid; gap:5px; max-width:100%; min-width:0; }
input,select,textarea { font:inherit; min-width:0; padding:8px; max-width:100%; }
ul { padding:0; max-height:18rem; overflow:auto; }
button { min-height:44px; overflow-wrap:anywhere; }
button[aria-pressed=true] { text-decoration:underline; font-weight:700; }
.wide { width:100%; }
@media(max-width:650px) {
  form > label, form > input, form > button { width:100%; }
  form :is(input,select,textarea) { width:100%; min-width:0; }
  form input[type=checkbox] { width:20px; }
  li > * { max-width:100%; min-width:0; }
}
</style>
