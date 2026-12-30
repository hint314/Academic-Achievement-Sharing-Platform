<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import RelationCanvas from '../components/RelationCanvas.vue'
import { collaboration, related, scholars, papers, type Mode, type Graph, type Choice, type Group } from '../relations'
import { get, ApiError } from '../api'

const router=useRouter(),route=useRoute()
const modes:Record<Mode,string>={paper:'论文关联',scholar:'学者合作',institution:'机构合作'}
const prompts={paper:'输入论文题名或关键词',scholar:'输入学者姓名',institution:'输入排名前 20 的机构名称'}
const mode=computed<Mode>(()=>route.query.mode==='institution'?'institution':route.query.mode==='scholar'?'scholar':'paper')
const entry = ref<HTMLInputElement>()
const term=ref(''),choices=ref<Choice[]>([]),selected=ref(''),error=ref(''),loading=ref(false),retry=ref(0)
const graph=shallowRef<Graph>()
const listOnly = ref(false)
const detailTitle = ref<HTMLElement>()
const root=computed(()=>graph.value?.nodes[0])
const year=ref(''),filter=ref('')
const years=computed(()=>[...new Set(graph.value?.nodes.flatMap(n=>n.works.map(w=>w.year).filter(Boolean)) || [])].sort().reverse())
const shown=computed(()=>{
  if(!graph.value || (!year.value&&!filter.value))return graph.value
  return collaboration(graph.value.nodes.map(n=>({...n,works:n.works.filter(w=>
    (!year.value || String(w.year)===year.value) && w.title.toLowerCase().includes(filter.value.trim().toLowerCase()))})),graph.value.scope)
})
watch([filter,year],()=>{selected.value=root.value?.id || ''})
const active=computed(()=>shown.value?.nodes.find(n=>n.id===selected.value) || shown.value?.nodes[0])
const isRoot=computed(()=>active.value?.id===root.value?.id)
function go(query:Record<string,string>){
  const target={name:'graph',query:{mode:mode.value,...query}}
  if(router.resolve(target).fullPath===route.fullPath)retry.value++
  else router.push(target)
}
function previous(){
  if(window.history.state?.back) router.back()
  else go({})
}
function submit(){
  if(term.value.trim())go({q:term.value.trim()})
}
const open=(id:string)=>go({id})
const details=computed(()=>active.value && mode.value!=='institution' ? {
  name:mode.value==='paper'?'detail':'scholar',params:{id:active.value.id}
}:null)
async function institutionGraph(id:string) {
  const data=await get<{groups:Group[];scope:string}>('/relations/institutions/'+id)
  if(!data.groups.length) throw Error()
  return collaboration(data.groups,data.scope)
}
async function lookup(type:Mode,q:string):Promise<Choice[]>{
  if(type==='paper')return (await papers(q)).map(w=>({id:w.id,name:w.title,hint:String(w.year || '')}))
  if(type==='scholar'){
    const result=await get<{items:{id:string;name:string;count:number;institutions?:string[];fields?:string[]}[]}>('/scholars?q='+encodeURIComponent(q))
    return result.items.map(s=>({id:s.id,name:s.name,hint:[s.institutions?.[0],s.fields?.[0],s.count+' 项成果'].filter(Boolean).join(' · ')}))
  }
  const data=await get<{items:{id:string;name:string;count:number}[]}>('/statistics/institutions')
  return data.items.filter(o=>o.name.toLowerCase().includes(q.toLowerCase())).map(o=>({id:o.id,name:o.name,hint:o.count.toLocaleString()+' 项公开成果'}))
}
const searching=computed(()=>!!route.query.q)
watch([()=>route.fullPath,retry],async(_,__,cleanup)=>{
  if(route.name!=='graph')return
  let valid=true
  cleanup(()=>{valid=false})
  const type=mode.value
  listOnly.value=false
  term.value=typeof route.query.q==='string'?route.query.q:''
  choices.value=[];graph.value=undefined;error.value='';filter.value='';year.value='';loading.value=true
  try{
    if(term.value){
      const list=await lookup(type,term.value)
      if(valid)choices.value=list
    }else{
      const id=String(route.query.id || ({paper:'426977',scholar:'509548',institution:'64'})[type])
      if(!/^\d+$/.test(id)) throw Error()
      const data=type==='paper'?await related(id):type==='scholar'?await scholars(id,()=>valid):await institutionGraph(id)
      if(valid){graph.value=data;selected.value=id}
    }
  }catch(reason){
    if(valid)error.value=reason instanceof ApiError && reason.status===404
      ? '未找到可公开查看的起点，请在上方重新搜索。'
      : '暂时无法加载，请重试或换一个检索词。'
  }finally{if(valid)loading.value=false}
},{immediate:true})
</script>

<template>
  <article class="atlas">
    <header>
      <h1>学术关系图谱</h1>
      <form role="search" @submit.prevent="submit">
        <svg viewBox="0 0 24 24" width="21" stroke="currentColor" stroke-width="1.6" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>
        <input ref="entry" v-model="term" type="search" :maxlength="mode==='scholar'?100:200" :aria-label="prompts[mode]" :placeholder="prompts[mode]" required>
        <button>查找</button>
      </form>
    </header>
    <nav aria-label="图谱类型">
      <RouterLink v-for="(name,key) in modes" :key="key" :to="{name:'graph',query:{mode:key}}" :aria-current="mode===key?'page':undefined">{{ name }}</RouterLink>
      <details class="help">
        <summary>如何读图</summary>
        <div>
          <p v-if="mode==='paper'">星标是起点论文。优先从同一研究主题的最近 100 篇论文中，按题名共同用词选出最多 18 篇。连线表示主题或题名相关，不代表引用。</p>
          <p v-else-if="mode==='scholar'">从学者最近 8 篇公开非模拟论文中核对作者编号，显示最多 18 位合作者。点击姓名查看共同署名的论文。</p>
          <p v-else>从公开排名前 20 的机构中选择起点。连线表示两家机构关联到同一篇论文，线越粗，重合论文越多。</p>
          <p>圆点大小对应图中连接数。放大后可拖动画布。</p>
        </div>
      </details>
    </nav>
    <p v-if="loading" role="status" class="notice">正在查找{{ modes[mode] }}…</p>
    <p v-else-if="error" class="notice" role="alert">{{ error }} <button @click="retry++">重试</button> <button @click="entry?.select()">重新搜索</button></p>
    <section v-else-if="searching" class="matches">
      <h2>选择图谱起点</h2>
      <p role="status" v-if="choices.length">找到 {{ choices.length }} 个候选，请选择一项查看关联。</p>
      <p v-if="!choices.length" role="status">{{ mode==='institution'?'未匹配到排名前 20 的机构，请尝试英文名称。':'没有匹配项，请换一个关键词。' }}</p>
      <button v-for="c in choices" :key="c.id" @click="open(c.id)"><strong>{{ c.name }}</strong><span>{{ c.hint }}</span> ↗</button>
    </section>
    <template v-else-if="shown && active && root">
      <section class="caption">
        <h2>{{ root.name }}</h2>
        <button v-if="route.query.id" @click="previous">‹ 返回上一步</button>
      </section>
      <div v-if="mode!=='paper'" class="filters">
        <select v-model="year" aria-label="合作年份"><option value="">全部年份</option><option v-for="v in years" :key="String(v)" :value="String(v)">{{ v }}</option></select>
        <input type="search" aria-label="筛选共同论文" placeholder="筛选共同论文题名" v-model="filter">
      </div>
      <div v-if="shown.nodes.length > 1" class="graph-summary">
        <span aria-live="polite">{{ shown.nodes.length }} 个节点 · {{ shown.edges.length }} 条关联</span>
        <button :aria-expanded="!listOnly" aria-controls="network" @click="listOnly=!listOnly">{{ listOnly ? '显示图谱' : '仅看列表' }}</button>
      </div>
      <div class="workspace" :class="{ 'list-only': listOnly && shown.nodes.length > 1 }">
        <div id="network" v-show="!listOnly || shown.nodes.length <= 1" class="drawing">
          <RelationCanvas v-if="shown.nodes.length>1" :graph="shown" :mode="mode" :selected="active.id" @select="selected=$event"/>
          <p v-else class="notice">当前范围内没有找到关联记录。<button v-if="year || filter" @click="year='';filter=''">清空条件</button></p>
        </div>
        <aside>
          <div class="selection-title">{{ isRoot?'图谱起点':mode==='paper'?'关联论文':mode==='scholar'?'合作学者':'合作机构' }}
            <button v-if="!isRoot" @click="selected=root.id">返回起点</button>
          </div>
          <h3 ref="detailTitle" tabindex="-1" aria-live="polite" aria-atomic="true">{{ active.name }}</h3>
          <p v-if="mode==='paper'">{{ [active.year,active.evidence].filter(Boolean).join('　·　') }}</p>
          <p v-else>{{ mode==='institution' && !isRoot ? '与起点重合的论文' : active.evidence }}　{{ active.works.length }} 篇</p>
          <div class="actions">
            <RouterLink v-if="details" :to="details">{{ mode==='paper'?'查看论文':'学者主页' }} ↗</RouterLink>
            <button v-if="!isRoot" @click="open(active.id)">以此为起点</button>
          </div>
          <div class="indexes" v-if="mode==='paper'">
            <h4>关联论文　{{ shown.nodes.length-1 }}</h4>
            <button v-for="n in shown.nodes.slice(1)" :key="n.id" :aria-pressed="selected===n.id" @click="selected=n.id">
              <span>{{ n.year || '—' }}</span>{{ n.name }}
            </button>
          </div>
          <div v-else class="indexes">
            <template v-if="shown.nodes.length > 1">
              <h4>{{ mode === 'scholar' ? '合作学者' : '合作机构' }}　{{ shown.nodes.length - 1 }}</h4>
              <button v-for="node in shown.nodes.slice(1)" :key="node.id"
                :aria-pressed="selected === node.id" @click="selected = node.id">
                {{ node.name }} · {{ node.works.length }} 篇
              </button>
            </template>
            <h4>{{ isRoot?'起点论文':'共同论文' }}</h4>
            <RouterLink v-for="w in active.works" :key="w.id" :to="'/achievements/'+w.id"><span>{{ w.year }}</span>{{ w.title }}</RouterLink>
          </div>
          <button v-if="!isRoot" class="to-selection" @click="detailTitle?.focus()">定位选中项 ↑</button>
        </aside>
      </div>
      <p class="scope">{{ shown.scope }}</p>
    </template>
  </article>
</template>

<style scoped>
.atlas { --rule:1px solid var(--line); overflow-wrap:anywhere; }
h1,h2,h3,h4 { font-family:Georgia,'Songti SC',serif; margin:0; }
h1 { font-size:clamp(26px,3vw,36px); letter-spacing:.06em; }
header,form,nav,.selection-title,.caption,.actions,.matches button { display:flex; align-items:center; justify-content:space-between; gap:14px; }
form input { min-height:40px; }
form { flex:0 1 54%; border:1px solid var(--accent); padding:5px 5px 5px 16px; }
button,input { padding:0; background:none; color:inherit; border:none; }
form input { flex:1; min-width:0; }
form button,.actions button { background:var(--ink); color:var(--paper); padding:9px 24px; }
form button:hover,.actions button:hover { background:var(--accent); }
nav { justify-content:flex-start; gap:36px; border-bottom:var(--rule); margin-top:18px; }
nav a { padding:10px 0; border-bottom:3px solid transparent; }
nav a[aria-current] { font-weight:600; border-color:var(--accent); }
.help { margin-left:auto; position:relative; color:var(--accent); font-size:14px; }
summary { cursor:pointer; }
.help div { position:absolute; z-index:5; right:0; top:32px; width:min(320px,83vw); border:var(--rule); padding:0 18px; background:var(--paper); color:var(--ink); }
.caption { margin:22px 0 16px; }
.caption button,.selection-title button { color:var(--accent); flex:none; font-size:14px; }
h2 { font-weight:500; font-size:clamp(19px,2vw,26px); line-height:1.35; }
.graph-summary { display:flex; align-items:center; justify-content:space-between; gap:8px; color:var(--muted); font-size:14px; }
.graph-summary button,.to-selection { color:var(--accent); min-height:44px; text-decoration:underline; text-underline-offset:4px; }
.workspace.list-only { grid-template-columns:100%; }
.list-only aside { height:auto; border:0; }
.list-only .indexes { max-height:none; }
aside h3 { scroll-margin-top:16px; }
.workspace { display:grid; grid-template-columns:minmax(0,1fr) minmax(310px,30%); border:var(--rule); }
.filters { display:flex; gap:10px; margin:0 0 14px; }
.filters input,.filters select { border:var(--rule); width:auto; min-width:0; font-size:14px; padding:7px 10px; background:transparent; }
aside { display:flex; flex-direction:column; gap:12px; border-left:var(--rule); padding:22px; height:calc(clamp(450px,58vh,680px) + 56px); overflow:auto; }
.selection-title,.scope,.indexes span,aside p { color:var(--muted); font-size:14px; }
aside p { margin:0; }
h3 { font-size:21px; line-height:1.4; font-weight:500; }
h4 { font-size:17px; padding:12px 0; border-bottom:1px solid var(--accent); }
.actions { justify-content:flex-start; color:var(--accent); font-size:15px; }
.actions button { padding:7px 12px; }
.indexes { overflow:auto; min-height:150px; margin-top:4px; }
.indexes span { flex:0 0 36px; white-space:nowrap; }
.indexes button,.indexes a { display:flex; text-align:left; gap:12px; font:16px/1.45 Georgia,'Songti SC',serif; width:100%; padding:13px 0; border-bottom:var(--rule); }
.indexes button:hover,.indexes [aria-pressed=true],.indexes a:hover,.matches button:hover { color:var(--accent); text-decoration:underline; }
.matches { margin-top:28px; }
.matches button { width:100%; padding:16px 0; text-align:left; border-bottom:var(--rule); }
.matches strong { font:500 19px/1.45 Georgia,'Songti SC',serif; }
.matches span { color:var(--muted); font-size:14px; margin-left:auto; }
.notice { margin:70px auto; text-align:center; }
.notice button { color:var(--accent); text-decoration:underline; }
@media(max-width:900px){
  .workspace {grid-template-columns:100%}
  aside { height:auto; max-height:none; border-left:none; border-top:var(--rule); padding:16px; }
  .indexes { max-height:340px; }
  .actions,.filters { flex-wrap:wrap; }
}
@media(max-width:700px){
  header { display:block; }
  form { margin-top:12px; gap:8px; padding-left:9px; }
  form button { padding:8px 14px; }
  nav { gap:14px; font-size:14px; }
  .help { font-size:13px; }
  .filters input { flex:1; width:100px; }
  .matches button,.caption { flex-wrap:wrap; }
  .matches span { margin:0; }
}
.indexes button { min-height:44px; overflow-wrap:anywhere; }
.indexes button[aria-pressed=true] { background:var(--surface); border-inline-start:3px solid var(--accent); padding-left:10px; }
.notice button { margin-inline:4px; }
</style>
