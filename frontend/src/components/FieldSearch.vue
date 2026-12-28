<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { get, typeNames, type Achievement } from '../api'
import { detailLink, fragments, searchQuery } from '../research'

const route = useRoute(), router = useRouter()
const term = ref(''), selected = ref<string[]>([])
const options = ref<{key:string;label:string;code:string}[]>([])
const page = ref(1), result = ref<{items:Achievement[];total:number}>()
const error = ref(''), fieldError = ref(''), busy = ref(false)
let request = 0
async function find() {
  const id = ++request
  fieldError.value = ''
  try {
    const rows = await get<typeof options.value>('/fields?q=' + encodeURIComponent(term.value.trim()))
    if (id === request) options.value = rows
  } catch {
    if (id === request) fieldError.value = '领域加载失败，请重试'
  }
}
function apply() {
  router.push({ name: 'search', query: { ...searchQuery(route.query), field_id: selected.value, page: undefined } })
}
function turn(n: number) {
  router.push({ name: 'search', query: { ...searchQuery(route.query), page: String(n) } })
}
watch(() => route.fullPath, async (_, __, cleanup) => {
  const filters = searchQuery(route.query)
  const ids = filters.field_id
  selected.value = (Array.isArray(ids) ? ids : [ids]).filter((id): id is string => !!id)
  page.value = Number(filters.page || 1)
  result.value = undefined
  error.value = ''
  if (!selected.value.length) { busy.value = false; return }
  const params = new URLSearchParams({page_size:'10'})
  for (const [key, values] of Object.entries(filters)) {
    for (const value of Array.isArray(values) ? values : [values]) if (value) params.append(key, value)
  }
  let current = true
  cleanup(() => { current = false })
  busy.value = true
  try {
    const rows = await get<{items:Achievement[];total:number}>('/achievements?' + params)
    if (current) result.value = rows
  } catch {
    if (current) error.value = '查询失败，请检查条件后重试'
  } finally { if (current) busy.value = false }
}, { immediate:true })
void find()
</script>

<template>
  <section class="research field-search">
    <RouterLink class="source-link" :to="{name:'search',query:{...searchQuery(route.query),include_secondary:undefined,page:undefined}}">
      返回主领域检索
    </RouterLink>
    <h1>跨领域检索</h1>
    <p>沿用成果发现页的筛选条件，匹配任一选中领域的主领域或辅助领域。</p>
    <form @submit.prevent="find">
      <input v-model="term" maxlength="100" aria-label="查询辅助领域" placeholder="名称、别名或编码">
      <button>查找分类</button>
    </form>
    <p v-if="fieldError" role="alert">{{ fieldError }}</p>
    <form @submit.prevent="apply">
      <select v-model="selected" multiple size="6" aria-label="主辅领域选项">
        <option v-for="id in selected.filter(id => !options.some(o => o.key === id))" :key="id" :value="id">已选领域 #{{ id }}</option>
        <option v-for="opt in options" :key="opt.key" :value="opt.key">{{ opt.label }} · {{ opt.code }} #{{ opt.key }}</option>
      </select>
      <button class="primary" :disabled="!selected.length || busy">应用条件</button>
    </form>
    <p v-if="!options.length && !fieldError">未找到分类，请更换关键词。</p>
    <p v-if="options.length === 100">只列出前 100 项，请缩小查找范围。</p>
    <p v-if="busy" role="status">正在查询…</p>
    <p v-else-if="error" role="alert">{{ error }}</p>
    <template v-else-if="result">
      <h2>检索结果 · {{ result.total }} 项</h2>
      <article v-for="item in result.items" :key="item.id" class="result-card">
        <span>{{ typeNames[item.achievement_type] }} · {{ item.year ?? '年份未知' }} {{ item.synthetic ? '· 模拟数据' : '' }}</span>
        <h2><RouterLink :to="detailLink(item, route.query)">{{ item.title }}</RouterLink></h2>
        <p v-if="item.excerpt" class="excerpt">
          <template v-for="(part, i) in fragments(item.excerpt, route.query)" :key="i">
            <mark v-if="i % 2">{{ part }}</mark><template v-else>{{ part }}</template>
          </template>
        </p>
      </article>
      <div v-if="page > 1 || result.total > 10" class="pagination">
        <button :disabled="page <= 1" @click="turn(page-1)">上一页</button>
        第 {{ page }} 页
        <button :disabled="page*10 >= result.total || page >= 10000" @click="turn(page+1)">下一页</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.field-search { max-width: 55rem; margin: 1.5rem auto; overflow-wrap: anywhere; }
form { display: flex; flex-wrap: wrap; align-items: end; gap: .75rem; margin: 1rem 0; }
input, select { flex: 1 1 17rem; min-width: 0; max-width: 100%; padding: .6rem; font: inherit; }
option { white-space: normal; overflow-wrap: anywhere; }
</style>
