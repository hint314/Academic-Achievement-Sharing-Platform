<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { auth, assistantKey, clearIdentity } from '../auth'
import { ApiError, write } from '../api'

interface Source {
  passages?:{location:string; excerpt:string; note:string}[]
  paper?:boolean; location?:string; pmcid?:string
  id:string; title:string; year:number|null; synthetic:boolean; authors:string[]; excerpt:string; note:string
}
interface Turn {
  question:string; tool:'find'|'read'|'overview'|'compare'|'fulltext'; message:string; limited:boolean; sources:Source[]
}
const router = useRouter()
const labels = {find:'成果检索', read:'论文精读', overview:'全站统计', compare:'论文对比', fulltext:'全文问答'}
const examples = ['查找题名含 Transformer 的论文', '找 2025 年清华大学的开放获取论文', '全站各类成果有多少？']
const draft = ref(''), error = ref(''), busy = ref(false), storageIssue = ref(false)
const selection = ref<Source[]>([])
const reading = ref(false)
const pdf = ref(false)
function resetMode() {
  pdf.value = false
  selection.value = []
  reading.value = false
}
function toggle(source:Source) {
  if (reading.value) resetMode()
  const index = selection.value.findIndex(s=>s.id===source.id)
  if (index >= 0) selection.value.splice(index,1)
  else if (selection.value.length < 3) selection.value.push(source)
}
function full(source:Source) {
  selection.value = [source]
  reading.value = true
  field.value?.focus()
}
const turns = ref<Turn[]>([])
const field = ref<HTMLTextAreaElement>()
const latest = ref<HTMLElement>()
let generation = 0
onBeforeUnmount(() => { generation++ })
watch(() => auth.session?.account.id, owner => {
  generation++
  resetMode()
  turns.value = []
  busy.value = false
  draft.value = error.value = ''
  if (!owner) return
  try {
    const saved = JSON.parse(sessionStorage.getItem(assistantKey) || 'null')
    if (saved?.owner === owner && Array.isArray(saved.turns)) {
      turns.value = saved.turns.slice(-4).filter((t:Turn) => t && typeof t.question === 'string' &&
        Array.isArray(t.sources) && t.sources.every(s => s && /^[1-9][0-9]{0,19}$/.test(s.id) && Array.isArray(s.authors)))
    } else sessionStorage.removeItem(assistantKey)
  } catch { storageIssue.value = true }
}, {immediate:true})

function fill(value:string) {
  draft.value = value
  field.value?.focus()
}
function clear() {
  resetMode()
  turns.value = []
  error.value = ''
  fill('')
  try { sessionStorage.removeItem(assistantKey) } catch { storageIssue.value = true }
}
async function send() {
  const session = auth.session, question = draft.value.trim()
  if (!session || busy.value || question.length < 2 || question.length > 500) return
  const run = ++generation
  busy.value = true
  error.value = ''
  const history = turns.value.map(t => ({ question:t.question, tool:t.tool, ids:t.sources.map(s => s.id) }))
  try {
    const mode = reading.value ? 'fulltext' : selection.value.length >= 2 ? 'compare' : 'auto'
    const options = mode === 'auto' ? {} : {mode,ids:selection.value.map(s=>s.id),pdf:reading.value && pdf.value}
    const response = await write<Omit<Turn,'question'>>('/me/ai/assistant',{question,history,...options},session.csrf_token)
    if (run !== generation) return
    turns.value = [...turns.value,{...response,question}].slice(-4)
    if (mode !== 'auto' || selection.value.some(s=>!turns.value.some(t=>t.sources.some(v=>v.id===s.id)))) resetMode()
    draft.value = ''
    try {
      sessionStorage.setItem(assistantKey, JSON.stringify({owner:session.account.id, turns:turns.value}))
    } catch { storageIssue.value = true }
    await nextTick()
    latest.value?.focus()
  } catch (e) {
    if (run !== generation) return
    if (e instanceof ApiError && e.status === 401) {
      clearIdentity()
      await router.replace({name:'login',query:{next:'/assistant'}})
    } else error.value = e instanceof ApiError ? e.message : '连接中断，请重试或使用普通检索。'
  } finally {
    if (run === generation) busy.value = false
  }
}
</script>

<template>
  <section class="assistant">
    <header>
      <div><span class="folio">知源　/　研究工具</span><h1>AI 学术助手</h1></div>
      <button v-if="turns.length" class="text-button" :disabled="busy" @click="clear">清空对话</button>
    </header>
    <div class="workspace">
      <aside>
        <h2>从一个问题开始</h2>
        <button v-for="q in examples" :key="q" :disabled="busy" @click="fill(q)">{{ q }} <span aria-hidden="true">↗</span></button>
        <p>可按题名、作者、机构或单年查找。每次最多列出 5 项，可追问“第二篇用了什么方法？”</p>
        <RouterLink to="/">返回普通检索 →</RouterLink>
      </aside>
      <div class="dialogue">
        <form @submit.prevent="send">
          <label for="question">{{ turns.length ? '继续追问或换一个主题' : '你想研究什么？' }}</label>
          <div v-if="selection.length" class="hint">
            <strong>{{ reading ? '全文问答 · 开放许可论文' : '论文对比 · 已选 ' + selection.length + ' / 3' }}</strong>
            <label v-if="reading" class="pdf-choice">
              <input type="checkbox" v-model="pdf" :disabled="busy"> 按 PDF 页码查证
            </label>
            <small v-if="reading">{{ pdf ? '读取 PMC 开放 PDF 文字层，最多 80 页、16 MiB，不含扫描识别。' : '按正文段落检索。' }}可同时询问两处事实，逐条核对依据。</small>
            <ol><li v-for="s in selection" :key="s.id">{{ s.title }}
              <button class="text-button" type="button" :disabled="busy" @click="reading ? resetMode() : toggle(s)">移除</button></li></ol>
            <small v-if="!reading && selection.length===1">再选一篇即可对比。也可以继续检索其他论文。</small>
            <button v-else-if="!reading" type="button" class="text-button" :disabled="busy" @click="fill('对比各篇的研究方法、主要结果和适用范围')">填入对比问题</button>
          </div>
          <div class="editor">
            <textarea id="question" ref="field" v-model="draft" rows="3" maxlength="500" required
              :disabled="busy" aria-describedby="privacy" placeholder="例如，找有关图神经网络的论文"
              @keydown.ctrl.enter.prevent="send" @keydown.meta.enter.prevent="send"></textarea>
            <div><small>{{ draft.length }} / 500</small>
              <button class="primary" :disabled="busy || draft.trim().length < 2">{{ busy ? '查询中…' : reading ? '询问全文' : selection.length >= 2 ? '对比论文' : '发送问题' }}</button>
            </div>
          </div>
          <p id="privacy">千问将处理问题、最近四轮提问和公开材料，每轮最多消耗 2 次额度。请勿提交隐私信息。仅在此标签页保留最近四轮，退出登录清除。</p>
          <p v-if="storageIssue" role="alert">会话存储不可用，请勿依赖刷新恢复。</p>
          <p v-if="error" role="alert" class="form-error">{{ error }}</p>
          <p role="status">{{ busy ? '正在选择站内工具并核对公开资料…' : '' }}</p>
        </form>
        <div v-if="turns.length" ref="latest" tabindex="-1" aria-label="最近回答" role="region">
          <article v-for="(turn,i) in [...turns].reverse()" :key="i">
            <small>{{ i ? '此前提问' : '最新回答' }}　·　{{ labels[turn.tool] }}</small>
            <h2>{{ turn.question }}</h2>
            <p>{{ turn.message }}</p>
            <RouterLink v-if="turn.tool==='overview'" to="/overview">查看统计口径与分布 →</RouterLink>
            <p v-if="turn.limited" class="hint">部分解读未完成或引文无法核实，请查看来源。</p>
            <section v-for="(source,j) in turn.sources" :key="source.id" class="source">
              <h3><RouterLink :to="{name:'detail',params:{id:source.id}}">[{{ j+1 }}] {{ source.title }}</RouterLink></h3>
              <small>{{ source.synthetic ? '模拟数据 · ' : '' }}{{ source.year || '年份不详' }} · {{ source.authors.join('、') || '作者未列出' }}</small>
              <p v-if="source.note"><strong>AI 解读 · 请核对原文</strong>　{{ source.note }}</p>
              <blockquote v-if="source.excerpt"><small>{{ source.location || '摘要原文节选' }}</small>{{ source.excerpt }}</blockquote>
              <p v-else-if="turn.tool!=='fulltext' && !source.note">{{ source.pmcid ? '未找到可核实的引文。' : '暂无摘要引文，仅列出题录。' }}</p>
              <template v-for="(part,k) in source.passages" :key="k">
                <p><strong>AI 解读 · 请核对原文</strong>　{{ part.note }}</p>
                <blockquote><small>{{ part.location }}</small>{{ part.excerpt }}</blockquote>
              </template>
              <p v-if="source.pmcid && /^PMC[0-9]+$/.test(source.pmcid)">
                <a :href="'https://pmc.ncbi.nlm.nih.gov/articles/'+source.pmcid+'/'" target="_blank" rel="noopener noreferrer">核对开放正文 · {{ source.pmcid }} ↗</a>
              </p>
              <RouterLink :to="{name:'detail',params:{id:source.id}}">核对站内来源 #{{ source.id }} →</RouterLink>
              <button v-if="!i && source.excerpt && !selection.length && turn.tool!=='fulltext'" class="text-button" :disabled="busy" @click="fill('请解读上一轮第' + (j+1) + '篇的研究方法与局限')">追问这篇</button>
              <div v-if="source.paper" class="actions">
                <button class="text-button" :aria-pressed="!reading && selection.some(s=>s.id===source.id)"
                  :disabled="busy || (selection.length===3 && !selection.some(s=>s.id===source.id))"
                  @click="toggle(source)">{{ !reading && selection.some(s=>s.id===source.id) ? '移出对比' : '加入对比' }}</button>
                <button v-if="!source.synthetic" class="text-button" :disabled="busy || (!reading && selection.length>0)" @click="full(source)">全文问答</button>
              </div>
            </section>
          </article>
        </div>
        <p v-else class="hint">查到成果后可点击题名查看来源。选择 2 至 3 篇对比，或选择一篇询问开放正文。缺少摘要时会尝试查找开放正文。</p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.assistant { max-width:1080px; margin:0 auto; overflow-wrap:anywhere; }
header,.editor div { display:flex; align-items:center; justify-content:space-between; gap:10px; }
header { border-bottom:1px solid var(--ink); padding:12px 0 18px; margin-bottom:28px; }
h1,h2,h3,label { margin:0; font-family:var(--heading); line-height:1.45; }
h1 { font-size:clamp(26px,4vw,40px); }
h2,label { font-size:21px; font-weight:bold; }
h3 { font-size:18px; }
.folio,small,#privacy,aside p { color:var(--muted); font-size:14px; }
.workspace { display:grid; grid-template-columns:minmax(210px,26%) minmax(0,1fr); gap:6%; }
aside button { display:flex; justify-content:space-between; gap:8px; text-align:left; width:100%; padding:13px 0; border:0; border-bottom:1px solid var(--line); background:none; color:var(--ink); }
aside h2 { margin-bottom:10px; }
button { min-height:44px; }
a,.text-button,aside span { color:var(--accent); }
a { text-decoration:underline; text-underline-offset:4px; }
.editor { margin-top:12px; padding:14px; border:1px solid var(--control-edge); background:var(--surface); }
.editor:focus-within { outline:2px solid var(--accent); }
textarea { display:block; width:100%; resize:vertical; background:none; color:inherit; border:0; font:inherit; font-size:17px; outline:none; }
.editor div { margin-top:10px; }
article { padding:22px 0; border-top:1px solid var(--line); }
article h2 { margin-top:6px; }
.actions { display:flex; gap:16px; flex-wrap:wrap; }
.pdf-choice { display:flex; align-items:center; gap:8px; font:inherit; min-height:44px; }
.pdf-choice input { width:18px; height:18px; accent-color:var(--accent); }
.source .actions button { margin:0; }
.actions [aria-pressed=true] { font-weight:bold; text-decoration:underline; }
.source { margin:18px 0; border-top:1px solid var(--line); padding:16px 0 0; }
.source .text-button { margin-left:12px; }
blockquote,.hint { background:var(--surface); margin:14px 0; padding:12px 16px; border-left:3px solid var(--accent); }
blockquote small { display:block; margin-bottom:4px; color:var(--accent); }
@media(max-width:760px){
  .workspace { display:flex; flex-direction:column-reverse; gap:20px; }
  header { margin-bottom:18px; }
  .source .text-button { margin:6px 0; display:block; }
  .editor { padding:10px; }
}
</style>
