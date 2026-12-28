<script setup lang="ts">
import FieldPicker from '../components/FieldPicker.vue'
import ScholarFinder from '../components/ScholarFinder.vue'
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { get, typeNames, type Achievement, type Statistics } from '../api'
import { accessNames, detailLink, fragments, updated } from '../research'

const route = useRoute()
const router = useRouter()
const institution = ref(''), source = ref('')
const q = ref(''), kind = ref(''), year = ref(''), sort = ref('newest'), access = ref('')
const field = ref<string[]>([])
const expanded = ref(false)
const fieldButton = ref<HTMLButtonElement>()
const page = ref(1), total = ref(0), items = ref<Achievement[]>([])
const busy = ref(false), error = ref('')
const stats = ref<Statistics>()
const fields = computed(() => stats.value?.by_field ?? [])
const retry = ref(0)
const maxYear = new Date().getFullYear() + 1

const fieldState = ref<'loading' | 'ready' | 'error'>('loading')

async function loadFields() {
  fieldState.value = 'loading'
  try {
    stats.value = await get<Statistics>('/statistics')
    fieldState.value = 'ready'
  } catch {
    fieldState.value = 'error'
  }
}

onMounted(loadFields)

function submitSearch() {
  if (q.value.trim() && !route.query.q && !route.query.sort && sort.value === 'newest') sort.value = 'relevance'
  search()
}

function search() {
  const query = {
    institution: institution.value.trim() || undefined, source: source.value.trim() || undefined,
    q: q.value.trim() || undefined, achievement_type: kind.value || undefined,
    field_id: field.value.length ? field.value : undefined,
    year: year.value || undefined, open_access: access.value || undefined,
    sort: sort.value !== 'newest' ? sort.value : undefined,
  }
  const to = { name: 'search', query }
  if (router.resolve(to).fullPath === route.fullPath) retry.value++
  else router.push(to)
}

function paginate(target: number) {
  // 翻页使用上一次已提交的条件，尚未提交的输入不应改变结果集。
  router.push({ name: 'search', query: { ...route.query, page: target > 1 ? String(target) : undefined } })
}

function clearFilters() {
  expanded.value = false
  field.value = []
  institution.value = source.value = ''
  q.value = kind.value = year.value = access.value = ''
  sort.value = 'newest'
  search()
}

watch([() => route.fullPath, retry], async (_, __, onCleanup) => {
  if (route.name !== 'search') return
  let current = true
  onCleanup(() => { current = false })
  const param = (key: string) => typeof route.query[key] === 'string' ? route.query[key] : ''
  q.value = param('q').slice(0, 200)
  kind.value = Object.hasOwn(typeNames, param('achievement_type')) ? param('achievement_type') : ''
  institution.value = param('institution')
  source.value = param('source')
  const ids = route.query.field_id
  field.value = [...new Set((Array.isArray(ids) ? ids : [ids]).filter((id): id is string => !!id))]
  access.value = Object.hasOwn(accessNames, param('open_access')) ? param('open_access') : ''
  year.value = param('year')
  sort.value = ['oldest', 'relevance'].includes(param('sort')) ? param('sort') : 'newest'
  const number = Number(param('page'))
  page.value = Number.isInteger(number) && number > 0 && number <= 10000 ? number : 1
  busy.value = true
  error.value = ''
  const params = new URLSearchParams({ q: q.value, page: String(page.value), page_size: '10', sort: sort.value })
  if (institution.value) params.set('institution', institution.value)
  if (source.value) params.set('source', source.value)
  if (kind.value) params.set('achievement_type', kind.value)
  for (const id of field.value) params.append('field_id', id)
  if (year.value) params.set('year', year.value)
  if (access.value) params.set('open_access', access.value)
  try {
    const result = await get<{ items: Achievement[]; total: number }>('/achievements?' + params)
    if (!current) return
    items.value = result.items
    total.value = result.total
  } catch {
    if (current) error.value = '检索失败，请检查筛选条件或稍后重试。'
  } finally {
    if (current) busy.value = false
  }
}, { immediate: true })
</script>

<template>
  <div class="research discovery">
    <form @submit.prevent="submitSearch()">
      <section class="fresco discovery-banner">
        <div class="kicker">学术成果分享平台</div>
        <h1>成果发现</h1>
        <div class="search-form">
          <input v-model="q" aria-label="检索关键词" maxlength="200" placeholder="搜索成果题名或学者姓名…">
          <button class="primary" type="submit" :disabled="busy">{{ busy ? '检索中…' : '检索成果' }}</button>
        </div>
      </section>
      <div class="filters">
        <select v-model="kind" aria-label="成果类型" @change="search()">
          <option value="">全部类型</option>
          <option v-for="(name,key) in typeNames" :key="key" :value="key">{{ name }}</option>
        </select>
        <button type="button" ref="fieldButton" class="secondary-button" :aria-expanded="expanded"
          aria-controls="field-panel" @click="expanded = !expanded">
          {{ field.length ? '已选领域 · ' + field.length : '全部领域' }} {{ expanded ? '▴' : '▾' }}
        </button>
        <input v-model="year" type="number" min="1900" :max="maxYear" aria-label="年份" placeholder="年份" @change="search()">
        <select v-model="access" aria-label="开放状态" @change="search()">
          <option value="">全部开放状态</option>
          <option v-for="(name,key) in accessNames" :key="key" :value="key">{{ name }}</option>
        </select>
        <select v-model="sort" aria-label="排序" @change="search()">
          <option value="relevance">最相关（有关键词时）</option>
          <option value="newest">年份从新到旧</option><option value="oldest">年份从旧到新</option>
        </select>
        <button type="button" @click="clearFilters">清空筛选</button>
      </div>
      <FieldPicker id="field-panel" :expanded="expanded" :options="fields" :selected="field"
        :state="fieldState" @retry="loadFields"
        @change="ids => { field = ids; search() }" @close="expanded = false; fieldButton?.focus()" />
      <details class="extras" :open="!!(route.query.institution || route.query.source)">
        <summary>按机构或来源筛选</summary>
        <div class="filters">
          <input v-model="institution" maxlength="255" aria-label="署名机构" placeholder="署名机构名称">
          <input v-model="source" maxlength="100" aria-label="数据来源" placeholder="来源名称，如 OpenAlex">
          <button type="submit" :disabled="busy">应用条件</button>
        </div>
      </details>
    </form>
    <ScholarFinder />
    <div class="record-grid">
      <section aria-label="检索结果">
        <h2 class="list-title">检索结果 <small v-if="!busy && !error">{{ total }} 项</small></h2>
        <div v-if="error" class="error" role="alert">{{ error }} <button @click="retry++">重试</button></div>
        <div v-else-if="busy" class="loading" role="status">正在查找成果…</div>
        <template v-else>
          <article v-for="item in items" :key="item.id" class="result-card">
            <div class="record-line">
              <span class="type-label">{{ typeNames[item.achievement_type] }}</span>
              <span>{{ item.year ?? '年份未知' }}</span><span>{{ accessNames[item.open_access_status] }}</span>
              <span v-if="item.synthetic">模拟数据</span>
            </div>
            <h2><RouterLink :to="detailLink(item, route.query)">{{ item.title }}</RouterLink></h2>
            <p v-if="item.excerpt" class="excerpt">
              <template v-for="(part, i) in fragments(item.excerpt, route.query)" :key="i">
                <mark v-if="i % 2">{{ part }}</mark><template v-else>{{ part }}</template>
              </template>
            </p>
            <div class="card-bottom">
              <span>更新于 {{ updated(item.updated_at) }}</span>
              <RouterLink :to="detailLink(item, route.query)" class="arrow">查看详情 <span aria-hidden="true">→</span></RouterLink>
            </div>
          </article>
          <div v-if="!items.length" class="empty">暂无匹配成果。可以尝试更换关键词或放宽筛选条件。</div>
        </template>
        <div class="pagination">
          <button :disabled="page===1 || busy || !!error" @click="paginate(page-1)">上一页</button>
          <span>第 {{ page }} 页</span>
          <button :disabled="page*10>=total || page>=10000 || busy || !!error" @click="paginate(page+1)">下一页</button>
        </div>
      </section>
      <aside class="provenance">
        <h2>全库公开成果</h2>
        <template v-if="stats">
          <div class="big-number">{{ stats.total }}</div>
          <div v-for="(name,key) in typeNames" :key="key" class="stat-row">
            <span>{{ name }}</span><span>{{ stats.by_type[key] ?? 0 }}</span>
          </div>
        </template>
        <RouterLink class="arrow" to="/overview">查看数据概览 →</RouterLink>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.extras { margin: 12px 0; }
.extras summary { cursor: pointer; }
.extras input { max-width: 100%; min-width: 0; }
</style>
