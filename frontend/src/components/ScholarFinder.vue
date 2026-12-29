<script setup lang="ts">
import { follow, library, personal, myPortals } from '../library'
import { computed, ref, watch } from 'vue'
import { get } from '../api'
import { searchQuery } from '../research'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute(), router = useRouter()
const term = ref(''), submitted = ref(''), pending = ref(false), error = ref('')
const retry = ref(0)
const preview = !!document.querySelector('meta[name="scholar-preview"]')
type ScholarPage = {
  items: { id:string; name:string; count:number; institutions?:string[]; fields?:string[];
    work?:{ id:string; title:string; year:number | null; selected:boolean } }[]
  total:number; page:number
  institutions?:Record<string,number>; fields?:Record<string,number>
}
const facetKeys = ['scholar_org','scholar_field'] as const
const labels = { scholar_org:'署名机构', scholar_field:'研究领域' }
const filters = computed(() => ({
  scholar_org:String(route.query.scholar_org || ''),
  scholar_field:String(route.query.scholar_field || ''),
}))
const choices = ref<Record<string,Record<string,number>>>({})
function refine(key?:typeof facetKeys[number], value?:string) {
  const query = searchQuery(route.query)
  if (key && value) query[key] = value
  else if (key) delete query[key]
  else for (const k of facetKeys) delete query[k]
  delete query.scholar_page
  router.push({ name:'search', query })
}
const result = ref<ScholarPage>()
function find(page = 1, paging = false) {
  const query = { ...searchQuery(route.query), scholar_q: (paging ? submitted.value : term.value.trim()) || undefined,
    scholar_page: page > 1 ? String(page) : undefined }
  const target = { name:'search', query }
  if (router.resolve(target).fullPath === route.fullPath) retry.value++
  else router.push(target)
}
watch([() => route.fullPath, retry], async (_, __, cleanup) => {
  if (route.name !== 'search' || route.query.finder !== '1') return
  let current = true
  cleanup(() => { current = false })
  const name = route.query.scholar_q
  submitted.value = typeof name === 'string' ? name.trim().slice(0,100) : ''
  term.value = submitted.value || (!preview && typeof route.query.q === 'string' ? route.query.q.slice(0,100) : '')
  const n = Number(route.query.scholar_page)
  const page = Number.isInteger(n) && n >= 1 && n <= 10000 ? n : 1
  pending.value = preview || !!submitted.value
  error.value = ''
  result.value = undefined
  if (!pending.value) return
  try {
    const params = new URLSearchParams({q:submitted.value,page:String(page)})
    if (preview) {
      params.set('institution', filters.value.scholar_org)
      params.set('field', filters.value.scholar_field)
    }
    const rows = await get<ScholarPage>((preview ? '/scholar-directory?' : '/scholars?') + params)
    if (current) {
      result.value = rows
      choices.value = { scholar_org:rows.institutions || {}, scholar_field:rows.fields || {} }
    }
  } catch {
    if (current) error.value = '学者检索失败，请稍后重试。'
  } finally { if (current) pending.value = false }
}, { immediate:true })
</script>

<template>
  <form class="discovery-banner" @submit.prevent="find()">
    <h1>学者检索</h1>
    <div class="search-form">
      <input v-model="term" type="search" aria-label="学者姓名" placeholder="输入姓名或部分姓名" maxlength="100" :required="!preview">
      <button class="primary" :disabled="(!preview && !term.trim()) || pending">检索学者</button>
    </div>
  </form>
  <div :class="{directory:preview}">
    <aside v-if="preview" aria-label="学者筛选">
      <header><h2>筛选学者</h2><button class="text-button" :disabled="!filters.scholar_org && !filters.scholar_field" @click="refine()">清空筛选</button></header>
      <section v-for="key in facetKeys" :key="key">
        <h3>{{ labels[key] }}</h3>
        <select :aria-label="labels[key]" :value="filters[key]" @change="refine(key, ($event.target as HTMLSelectElement).value)">
          <option value="">全部</option>
          <option v-if="filters[key] && !choices[key]?.[filters[key]]" :value="filters[key]">{{ filters[key] }}</option>
          <option v-for="(count,name) in choices[key]" :key="name" :value="name">{{ name }}（{{ count }}）</option>
        </select>
        <button v-for="(count,name) in choices[key]" :key="name" class="choice" :aria-pressed="filters[key] === name"
          @click="refine(key,filters[key] === name ? '' : name)">{{ name }} <span>{{ count }}</span></button>
      </section>
    </aside>
  <section class="finder" aria-label="学者检索结果">
    <div v-if="preview && (filters.scholar_org || filters.scholar_field)" class="active">
      <template v-for="key in facetKeys" :key="key">
        <button v-if="filters[key]" @click="refine(key)">{{ filters[key] }} ×</button>
      </template>
    </div>
    <p v-if="error" role="alert">{{ error }} <button class="text-button" @click="retry++">重试</button></p>
    <p v-else-if="pending" role="status">正在查找学者…</p>
    <template v-else-if="result">
      <h2 v-if="result.total" role="status">{{ submitted ? '“' + submitted + '” · ' : '' }}{{ result.total.toLocaleString('zh-CN') }} 位学者<span v-if="preview">本地模拟数据</span></h2>
      <p v-if="!result.items.length" role="status">没有找到匹配的学者，请放宽筛选条件或更换姓名。</p>
      <div v-for="s in result.items" :key="s.id" class="scholar">
        <div v-if="preview" class="identity">
          <div class="headline">
            <RouterLink :to="{name:'scholar',params:{id:s.id},query:searchQuery(route.query)}">
              <strong>{{ s.name }}</strong><b>{{ s.institutions?.join('、') || '署名机构未公开' }}</b>
            </RouterLink>
            <span>{{ s.count }} 项公开成果</span>
          </div>
          <dl>
            <dt>研究领域</dt><dd>{{ s.fields?.join('、') || '暂无公开领域' }}</dd>
            <template v-if="s.work">
              <dt>{{ s.work.selected ? '代表作' : '近期成果' }}</dt>
              <dd><RouterLink :to="{name:'detail',params:{id:s.work.id},query:searchQuery(route.query)}">{{ s.work.title }}</RouterLink>
                <span v-if="s.work.year">（{{ s.work.year }}）</span></dd>
            </template>
          </dl>
        </div>
        <RouterLink v-else :to="{ name: 'scholar', params: { id: s.id }, query: searchQuery(route.query) }">
          <strong>{{ s.name }}</strong><span>{{ s.count }} 项公开成果　→</span>
        </RouterLink>
        <button v-if="personal && myPortals && !myPortals.some(p => p.scholar_id === s.id)" type="button" class="text-button" @click="follow(s.id,s.name)">
          {{ library.following.some(row => row.id === s.id) ? '取消关注' : '关注学者' }}
        </button>
      </div>
      <div v-if="result.total > 10 || result.page > 1" class="pagination">
        <button :disabled="result.page <= 1" @click="find(result.page - 1,true)">上一页</button>
        <span>第 {{ result.page }} 页</span>
        <button :disabled="result.page * 10 >= result.total || result.page >= 10000" @click="find(result.page + 1,true)">下一页</button>
      </div>
    </template>
    <p v-else>输入学者姓名，查看个人主页和公开成果。</p>
  </section>
  </div>
</template>
<style scoped>
.finder { margin:24px 0; overflow-wrap:anywhere; }
@media(min-width:901px) {
  .discovery-banner { display:grid; grid-template-columns:minmax(264px,25%) 1fr; gap:5vw; }
  .discovery-banner .search-form { max-width:none; }
  .finder { margin-left:calc(max(264px,25%) + 5vw); }
}
h2 { font:600 20px 'Songti SC',serif; border-bottom:1px solid var(--accent); padding:14px 0; margin:0; }
.scholar,.scholar a { display:flex; align-items:center; flex-wrap:wrap; gap:10px 24px; justify-content:space-between; }
.scholar { border-bottom:1px solid var(--line); }
.scholar a { flex:1; min-width:0; padding:20px 0; }
.scholar strong { font:500 21px Georgia,'Songti SC',serif; }
.scholar span,p { color:var(--muted); }
.scholar a:hover { color:var(--accent); text-decoration:underline; }
@media(max-width:760px) { h1 { display:none; } }
.directory { display:grid; grid-template-columns:minmax(264px,25%) minmax(0,1fr); gap:5vw; margin-top:18px; }
.directory .finder { margin:0; color:var(--ink); }
.directory h2 { color:var(--ink); line-height:28px; }
.directory h2 span { float:right; font:14px/28px sans-serif; color:var(--muted); }
aside header,.headline,.choice { display:flex; justify-content:space-between; align-items:center; }
aside header { border-bottom:1px solid var(--accent); }
aside header h2 { border:0; }
aside header button { color:var(--accent); }
aside section { border-bottom:1px solid var(--line); padding:18px 0; }
aside h3 { font:600 17px 'Songti SC',serif; margin:0 0 10px; }
aside select { display:none; }
.choice,.active button { color:var(--ink); background:none; border:none; }
.choice { width:100%; padding:7px 10px; font-size:15px; }
.choice:hover,.active button:hover { background:var(--line); }
.choice[aria-pressed=true] { background:var(--ink); color:var(--paper); }
.active { display:flex; flex-wrap:wrap; gap:8px; margin:10px 0; }
.active button { border:1px solid var(--line); padding:6px 10px; }
.identity { width:100%; padding:22px 0; }
.identity a { display:inline; padding:0; color:var(--ink); }
.headline { gap:10px; }
.headline a { display:flex; justify-content:flex-start; align-items:baseline; gap:6px 16px; }
.headline strong { font:600 24px 'Songti SC',serif; }
.headline b { font-weight:500; color:var(--accent); }
.headline span { white-space:nowrap; font-size:14px; }
dl { display:grid; grid-template-columns:5em 1fr; margin:12px 0 0; gap:6px; font-size:15px; }
dt { color:var(--muted); }
dd { margin:0; }
dd a { text-decoration:underline; text-underline-offset:4px; text-decoration-color:var(--line); }
@media(max-width:900px) {
  .directory { display:block; }
  aside { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }
  aside header { grid-column:1/-1; }
  aside section { padding:0 0 12px; }
  .choice { display:none; }
  aside select { width:100%; display:block; background:var(--paper); border:1px solid var(--line); padding:9px 5px; color:var(--ink); }
  .headline { align-items:baseline; }
  .headline a { display:grid; }
  .identity { padding:16px 0; }
  dl { grid-template-columns:4.4em 1fr; }
}
</style>
