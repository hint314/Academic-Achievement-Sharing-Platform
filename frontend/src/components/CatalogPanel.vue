<script setup lang="ts">
import { ref } from 'vue'
import { get, write } from '../api'
import { auth } from '../auth'

interface Category { id: string; name: string; code: string; aliases: string[]; version: string; parent_id: string | null; taxonomy: string }
interface Work { title: string; version: string; primary: string; field_ids: string[] }
interface Change { before: Category | null; after: Category; time: string; actor: string }
interface Result { external_id: string; status: keyof typeof labels; achievement_id?: string; review_id?: string }
const labels = { published: '已发布', review_required: '待复核', linked: '已关联来源', unchanged: '无变化' }
const path = '/admin/catalog/'
const items = ref<Category[]>([]), history = ref<Change[]>([]), selected = ref<Category>()
const sources = ref<{ id: string; name: string; url: string }[]>([])
const q = ref(''), parent = ref(''), code = ref(''), name = ref(''), aliases = ref('')
const workId = ref(''), work = ref<Work>(), secondary = ref('')
const source = ref(''), payload = ref(''), results = ref<Result[]>([])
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
async function readWork() {
  work.value = await get<Work>(path + 'works/' + workId.value)
  secondary.value = work.value.field_ids.join('、')
}
async function saveLinks() {
  if (!work.value) return
  work.value = await post<Work>('works/' + workId.value, { version: work.value.version,
    field_ids: secondary.value.split(/[、,， ]+/).filter(Boolean) })
  secondary.value = work.value.field_ids.join('、')
  message.value = '已保存辅助领域'
}
async function importRecords() {
  results.value = []
  const records = JSON.parse(payload.value)
  if (!Array.isArray(records)) throw new Error('请粘贴 JSON 数组')
  results.value = await post<Result[]>('import', { source_id: source.value, field_id: selected.value?.id, records })
  message.value = '已处理 ' + results.value.length + ' 条记录'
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
function openCatalog(event: Event) {
  if ((event.target as HTMLDetailsElement).open) void run(async () => {
    await list()
    sources.value = await get(path + 'sources')
  })
}
</script>

<template>
  <details class="catalog" @toggle="openCatalog">
    <summary>领域管理与成果导入</summary>
    <p v-if="error" role="alert">{{ error }}</p>
    <p role="status">{{ busy ? '正在处理…' : message }}</p>
    <fieldset :disabled="busy">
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
        <label>上级编号<input v-model.trim="parent" pattern="[1-9][0-9]*" placeholder="留空为根领域"></label>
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
      <h3>成果辅助领域</h3>
      <form @submit.prevent="run(readWork)">
        <label>成果编号<input v-model.trim="workId" required pattern="[1-9][0-9]*" @input="work = undefined"></label>
        <button>读取成果</button>
      </form>
      <form v-if="work" @submit.prevent="run(saveLinks)">
        <p>{{ work.title }} · 主领域 #{{ work.primary }}</p>
        <label>辅助领域编号<input v-model.trim="secondary" placeholder="用顿号分隔，留空清除"></label>
        <button>保存辅助领域</button>
      </form>
      <details @toggle="($event.target as HTMLDetailsElement).open && run(() => loadQueue())">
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
      <h3>按来源导入</h3>
      <p>{{ selected ? '主领域为 ' + selected.name : '请先从上方选择主领域' }}。每批限同一已核准站点的 1～100 条记录。</p>
      <form @submit.prevent="run(importRecords)">
        <label>登记来源<select v-model="source" required>
          <option disabled value="">选择来源</option>
          <option v-for="s in sources" :key="s.id" :value="s.id">{{ s.name }} · {{ s.url }}</option>
        </select></label>
        <label class="wide">公开元数据 JSON<textarea v-model="payload" required rows="5" placeholder="格式见 docs/examples/catalog.json，按来源分批粘贴"></textarea></label>
        <button class="primary" :disabled="!selected">导入并检查重复</button>
      </form>
      <p v-for="r in results" :key="r.external_id">{{ r.external_id }} · {{ labels[r.status] }}
        <span v-if="r.review_id">复核编号 #{{ r.review_id }}，请刷新下方复核队列</span>
        <RouterLink v-else-if="r.achievement_id" :to="'/achievements/' + r.achievement_id">查看成果</RouterLink>
      </p>
    </fieldset>
  </details>
</template>

<style scoped>
.catalog { margin: 1rem 0; overflow-wrap: anywhere; }
summary { cursor:pointer; font-weight:600; }
fieldset { min-width:0; border:0; padding:0; }
form,li { display:flex; flex-wrap:wrap; align-items:end; gap:10px; margin:10px 0; }
label { display:grid; gap:5px; max-width:100%; min-width:0; }
input,select,textarea { font:inherit; min-width:0; padding:8px; max-width:100%; }
ul { padding:0; max-height:18rem; overflow:auto; }
button { min-height:36px; overflow-wrap:anywhere; }
button[aria-pressed=true] { text-decoration:underline; font-weight:700; }
.wide { width:100%; }
</style>
