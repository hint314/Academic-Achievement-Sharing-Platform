<script setup lang="ts">
import AiSearch from '../components/AiSearch.vue'
import SavePaper from '../components/SavePaper.vue'
import { paperEntry } from '../library'
import { searchPage } from '../yearRange'
import FieldSearch from '../components/FieldSearch.vue'
import FieldPicker from '../components/FieldPicker.vue'
import { computed, ref, shallowRef, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { get, typeNames, type Achievement, type Statistics } from '../api'
import { accessNames, detailLink, fragments } from '../research'

const emit = defineEmits<{ draft:[value:string] }>()
const aiMode = ref(false)
const route = useRoute()
watch(() => route.fullPath, () => { aiMode.value = false })
const router = useRouter()
const institution = ref(''), source = ref('')
const q = ref(''), kind = ref(''), year = ref(''), sort = ref('newest'), access = ref('')
const field = ref<string[]>([])
const secondary = ref(false)
const expanded = ref(false)
const showMore = ref(false)
const compact = ref(true)
const advancedCount = computed(() => [year.value || until.value, access.value, institution.value, source.value].filter(Boolean).length)
const suggestions = ref<string[]>([])
let loaded = false
async function suggestInstitutions() {
  if (loaded) return
  loaded = true
  try {
    const ranking = await get<{items:{name:string}[]}>('/statistics/institutions')
    suggestions.value = ranking.items.map(row => row.name)
  } catch {
    // 推荐机构不可用时仍允许直接输入机构名称。
    loaded = false
  }
}
function removeCondition(key: 'institution' | 'source') {
  router.push({name:'search', query:{ ...route.query, [key]:undefined, page:undefined }})
}
const fieldButton = ref<HTMLButtonElement>()
const page = ref(1), total = ref(0), items = ref<Achievement[]>([])
const busy = ref(false), error = ref('')
const stats = shallowRef<Statistics>()
const unfilteredTotal = ref<number>()
const catalogTotal = computed(() => stats.value?.total ?? unfilteredTotal.value)
const fields = computed(() => stats.value?.by_field ?? [])
const retry = ref(0)
const rangeTotal = computed(() => {
  const params = route.query
  if (!partial.value || !stats.value?.by_year || params.q || params.field_id || params.open_access ||
    params.achievement_type || params.institution || params.source) return null
  return stats.value.by_year.reduce((n, row) =>
    row.year >= Number(params.year_from) && row.year <= Number(params.year_to) ? n + row.count : n, 0)
})
const thisYear = new Date().getFullYear()
const maxYear = thisYear + 1
const until = ref(''), invalid = ref(''), partial = ref(false)
const ranged = computed(() => !!year.value && !!until.value && String(year.value) !== String(until.value))

function preset(n: number) {
  year.value = n ? String(thisYear - n + 1) : ''
  until.value = n ? String(thisYear) : ''
  search()
}

const fieldState = ref<'loading' | 'ready' | 'error'>('loading')
let requested = false

async function loadFields() {
  requested = true
  fieldState.value = 'loading'
  try {
    stats.value = await get<Statistics>('/statistics')
    fieldState.value = 'ready'
  } catch {
    fieldState.value = 'error'
  }
}

// 默认列表已有全库总数，仅在需要领域、分年统计或直达筛选结果时读取完整统计。
watch(expanded, open => {
  if (open && !requested) void loadFields()
})

function submitSearch() {
  if (q.value.trim() && !route.query.q && !route.query.sort && sort.value === 'newest') sort.value = 'relevance'
  search()
  compact.value = !!q.value.trim() && !invalid.value && !advancedCount.value && !kind.value && !field.value.length && !expanded.value
}

function search() {
  invalid.value = ''
  const start = Number(year.value || until.value)
  const end = Number(until.value || year.value)
  if (year.value || until.value) {
    if (![start, end].every(n => Number.isInteger(n) && n >= 1900 && n <= maxYear)) {
      invalid.value = '请输入 1900 至 ' + maxYear + ' 之间的年份'
      return
    }
    if (start > end) {
      invalid.value = '开始年份不能晚于结束年份'
      return
    }
  }
  if (ranged.value && sort.value === 'relevance') sort.value = 'newest'
  const query = {
    institution: institution.value.trim() || undefined, source: source.value.trim() || undefined,
    q: q.value.trim() || undefined, achievement_type: kind.value || undefined,
    include_secondary: field.value.length && secondary.value ? 'true' : undefined,
    field_id: field.value.length ? field.value : undefined,
    year: !ranged.value && start ? String(start) : undefined,
    year_from: ranged.value ? String(start) : undefined,
    year_to: ranged.value ? String(end) : undefined,
    open_access: access.value || undefined,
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
  compact.value = false
  expanded.value = false
  secondary.value = false
  field.value = []
  institution.value = source.value = ''
  q.value = kind.value = year.value = until.value = access.value = ''
  sort.value = 'newest'
  search()
}

watch([() => route.fullPath, retry], async (_, __, onCleanup) => {
  if (route.name !== 'search') return
  const controller = new AbortController()
  const { signal } = controller
  onCleanup(() => controller.abort())
  const param = (key: string) => typeof route.query[key] === 'string' ? route.query[key] : ''
  q.value = param('q').slice(0, 200)
  kind.value = Object.hasOwn(typeNames, param('achievement_type')) ? param('achievement_type') : ''
  institution.value = param('institution')
  source.value = param('source')
  const ids = route.query.field_id
  field.value = [...new Set((Array.isArray(ids) ? ids : [ids]).filter((id): id is string => !!id))]
  secondary.value = param('include_secondary') === 'true'
  if (secondary.value && !field.value.length) expanded.value = true
  access.value = Object.hasOwn(accessNames, param('open_access')) ? param('open_access') : ''
  invalid.value = ''
  year.value = param('year_from') || param('year')
  until.value = param('year_to')
  if (advancedCount.value) showMore.value = true
  if (advancedCount.value || kind.value || field.value.length) compact.value = false
  sort.value = ['oldest', 'relevance'].includes(param('sort')) ? param('sort') : 'newest'
  if (ranged.value && sort.value === 'relevance') sort.value = 'newest'
  const number = Number(param('page'))
  page.value = Number.isInteger(number) && number > 0 && number <= 10000 ? number : 1
  busy.value = true
  error.value = ''
  const params = new URLSearchParams({ q: q.value, page: String(page.value), page_size: '10', sort: sort.value })
  if (secondary.value && field.value.length) params.set('include_secondary', 'true')
  if (institution.value) params.set('institution', institution.value)
  if (source.value) params.set('source', source.value)
  if (kind.value) params.set('achievement_type', kind.value)
  for (const id of field.value) params.append('field_id', id)
  if (param('year_from') || param('year_to')) {
    params.set('year_from', year.value)
    params.set('year_to', until.value)
  } else if (year.value) params.set('year', year.value)
  if (access.value) params.set('open_access', access.value)
  const unfiltered = !q.value && !kind.value && !field.value.length && !institution.value &&
    !source.value && !year.value && !until.value && !access.value
  if (!requested && (field.value.length || expanded.value || ranged.value ||
      (!unfiltered && unfilteredTotal.value === undefined))) void loadFields()
  try {
    const result = await searchPage(params, signal)
    if (signal.aborted) return
    if (unfiltered) unfilteredTotal.value = result.total
    items.value = result.items
    total.value = result.total
    partial.value = !!result.partial
  } catch {
    if (!signal.aborted) error.value = '检索失败，请检查筛选条件或稍后重试。'
  } finally {
    if (!signal.aborted) busy.value = false
  }
}, { immediate: true })
</script>

<template>

    <div id="discovery-search">
      <section class="discovery-banner">
        <div class="mode">
          <h1>成果发现</h1>
          <button type="button" :aria-pressed="aiMode" @click="aiMode = !aiMode">{{ aiMode ? '← 普通检索' : '✦ AI 搜索' }}</button>
        </div>
        <AiSearch v-if="aiMode" @applied="aiMode = false" />
        <form v-else class="search-form" @submit.prevent="submitSearch()">
          <input v-model="q" @input="emit('draft', ($event.target as HTMLInputElement).value)" aria-label="检索关键词" maxlength="200" placeholder="搜索成果题名或学者姓名…">
          <button class="primary" type="submit" :disabled="busy">{{ busy ? '检索中…' : '检索成果' }}</button>
        </form>
      </section>
    </div>
    <div class="record-grid">
      <aside class="refine">
        <header>
          <h2>筛选</h2>
          <button class="filter-toggle" aria-controls="refinements" :aria-expanded="!compact" @click="compact = !compact">
            {{ compact ? '展开筛选 ＋' : '收起条件 −' }}
          </button>
          <button type="button" @click="clearFilters">清空筛选</button></header>
        <div class="filters" id="refinements" :class="{ compact }">
          <select v-model="kind" aria-label="成果类型" @change="search()">
            <option value="">全部类型</option>
            <option v-for="(name,key) in typeNames" :key="key" :value="key">{{ name }}</option>
          </select>
          <button type="button" ref="fieldButton" class="secondary-button" :aria-expanded="expanded"
            aria-controls="field-panel" @click="expanded = !expanded">
            {{ field.length ? '已选领域 · ' + field.length : '全部领域' }} {{ expanded ? '▴' : '▾' }}
          </button>
          <FieldSearch v-if="field.length || expanded" :secondary="secondary"
            @select="value => { secondary = value; if (field.length) search() }" />
          <FieldPicker id="field-panel" :expanded="expanded" :options="fields" :selected="field"
            :state="fieldState" @retry="loadFields"
            @change="ids => { field = ids; search() }" @close="expanded = false; fieldButton?.focus()" />
          <button class="more-filters" type="button" aria-controls="advanced-filters"
            :aria-expanded="showMore" @click="showMore = !showMore">
            {{ showMore ? '收起筛选' : '年份、全文、机构与来源' }}
            <span v-if="advancedCount"> · {{ advancedCount }} 项</span>
            <span aria-hidden="true">{{ showMore ? ' −' : ' ＋' }}</span>
          </button>
          <div id="advanced-filters" :class="{ opened: showMore }">
            <section class="dates">
              <h3>发表年份</h3>
              <div class="presets">
                <button v-for="n in [0,3,5,10]" :key="n" type="button" :aria-pressed="n ? Number(year) === thisYear-n+1 && Number(until) === thisYear : !year && !until"
                  @click="preset(n)">{{ n ? '近' + n + '年' : '不限' }}</button>
              </div>
              <form class="range" @submit.prevent="search" novalidate>
                <input v-model="year" aria-label="开始年份" :aria-invalid="!!invalid" :aria-describedby="invalid ? 'year-error' : undefined" inputmode="numeric" maxlength="4" placeholder="起始">
                <span>至</span>
                <input v-model="until" aria-label="结束年份" :aria-invalid="!!invalid" :aria-describedby="invalid ? 'year-error' : undefined" inputmode="numeric" maxlength="4" placeholder="结束">
                <button>应用</button>
              </form>
              <p v-if="invalid" id="year-error" role="alert">{{ invalid }}</p>
            </section>
            <label class="availability">全文获取
              <select v-model="access" aria-label="全文获取" @change="search()">
                <option value="">不限</option>
                <option v-for="(name,key) in accessNames" :key="key" :value="key">{{ name }}</option>
              </select>
            </label>
            <form class="origin" @submit.prevent="search">
              <label>署名机构
                <input v-model="institution" type="search" maxlength="255" list="institutions"
                  placeholder="机构名称" @focus="suggestInstitutions">
                <datalist id="institutions"><option v-for="name in suggestions" :key="name" :value="name" /></datalist>
              </label>
              <label>数据来源
                <input v-model="source" type="search" maxlength="100" list="databases" placeholder="如 OpenAlex">
                <datalist id="databases"><option value="OpenAlex" /></datalist>
              </label>
              <button type="submit" aria-label="应用机构与来源"><span>应用机构与来源</span><span>确定</span></button>
            </form>
          </div>
        </div>
        <RouterLink v-if="catalogTotal !== undefined" class="catalog" to="/overview">全库 {{ catalogTotal.toLocaleString('zh-CN') }} 项成果 ↗</RouterLink>
      </aside>
      <section aria-label="检索结果">
        <header><h2 class="list-title" aria-live="polite" aria-atomic="true">检索结果 <small v-if="!busy && !error">{{ partial && rangeTotal === null ? '至少 ' : '' }}{{ (rangeTotal ?? total).toLocaleString('zh-CN') }} 项</small></h2>
          <select v-model="sort" aria-label="排序" @change="search()">
            <option v-if="!ranged" value="relevance">相关性优先</option>
            <option value="newest">年份从新到旧</option><option value="oldest">年份从旧到新</option>
          </select>
        </header>
        <div v-if="route.query.institution || route.query.source" class="applied">
          <button v-if="route.query.institution" @click="removeCondition('institution')">机构 · {{ route.query.institution }} ×</button>
          <button v-if="route.query.source" @click="removeCondition('source')">来源 · {{ route.query.source }} ×</button>
        </div>
        <div v-if="error" class="error" role="alert">{{ error }} <button @click="retry++">重试</button></div>
        <div v-else-if="busy" class="loading" role="status">正在查找成果…</div>
        <template v-else>
          <article v-for="item in items" :key="item.id" class="result-card">
            <div class="record-line">
              <span>{{ typeNames[item.achievement_type] }}</span>
              <span>{{ item.year ?? '年份未知' }}</span><span v-if="item.open_access_status !== 'UNKNOWN'">{{ accessNames[item.open_access_status] }}</span>
              <span v-if="item.synthetic">模拟数据</span>
          <SavePaper :entry="paperEntry(item)" />
            </div>
            <h2><RouterLink :to="detailLink(item, route.query)">{{ item.title }}</RouterLink></h2>
            <p v-if="item.excerpt" class="excerpt">
              <template v-for="(part, i) in fragments(item.excerpt, route.query)" :key="i">
                <mark v-if="i % 2">{{ part }}</mark><template v-else>{{ part }}</template>
              </template>
            </p>
          </article>
          <div v-if="!items.length" class="empty">暂无匹配成果。可以尝试更换关键词或放宽筛选条件。</div>
        </template>
        <div class="pagination">
          <button :disabled="page===1 || busy || !!error" @click="paginate(page-1)">上一页</button>
          <span>第 {{ page }} 页</span>
          <button :disabled="page*10>=total || page>=10000 || busy || !!error" @click="paginate(page+1)">下一页</button>
        </div>
      </section>
    </div>
</template>

<style scoped>
.mode button { color: var(--accent); border: 0; background: none; padding: 4px 0; font-weight: 600; }
@media(max-width:900px) { .mode { display:flex; align-items:baseline; gap:18px; } }
.discovery-banner { margin-bottom:16px; }
.filters .origin { grid-column:1/-1; }
.origin { display:grid; border-top:1px solid var(--line); padding-top:14px; gap:14px; }
.origin label { min-width:0; font-weight:600; }
.refine .origin input { display:block; width:100%; margin-top:6px; font:14px sans-serif; }
.refine .filters .origin button { border-color:var(--accent); color:var(--accent); min-height:42px; }
.applied { display:flex; gap:8px; flex-wrap:wrap; margin:12px 0; }
.applied button { background:none; border:1px solid var(--line); color:var(--accent); padding:6px 10px; overflow-wrap:anywhere; }
.applied button:hover { border-color:var(--accent); }
@media(max-width:760px) {
  .origin { grid-template-columns:repeat(2,minmax(0,1fr)) auto; gap:6px; align-items:end; }
  .refine .filters .origin button { padding:6px 10px; min-height:40px; }
  .origin button span:first-child { display:none; }
  .discovery-banner h1 { font-size:22px; margin:0; }
}
@media(min-width:761px) { .origin button span:last-child { display:none; } }
@media(min-width: 901px) {
  .discovery-banner { display:grid; grid-template-columns:minmax(264px,25%) 1fr; gap:5vw; }
  .discovery-banner .search-form { max-width:none; }
}
.record-grid { grid-template-columns: minmax(264px,25%) minmax(0,1fr); gap:5vw; }
header { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; min-height:52px; border-bottom:1px solid var(--accent); }
header .list-title { border:0; padding:0; }
header button, header select { color:var(--accent); font-size:14px; padding:8px 0; border:0; background:none; }
.refine .filters { display:grid; grid-template-columns:1fr; gap:14px; margin:20px 0; }
.refine .filters > * { width:100%; text-align:left; min-width:0; font-size:15px; min-height:44px; }
.catalog { display:block; border-top:1px solid var(--line); padding:18px 0; color:var(--accent); font-size:14px; }
.result-card h2 { font:500 clamp(19px,1.6vw,22px)/1.38 Georgia,'Songti SC',serif; margin:7px 0 0; }
.result-card .record-line { gap:10px; }
.record-line span + span::before { content:'·'; margin-right:10px; }
.excerpt { margin-top:10px; color:var(--muted); }
@media(max-width:760px) {
  .record-grid { grid-template-columns:minmax(0,1fr); gap:0; }
  .refine .filters { grid-template-columns:repeat(2,minmax(0,1fr)); margin:8px 0 20px; gap:8px; }
  .refine header { border:0; min-height:36px; }
  .refine header h2 { font-size:17px; }
  .catalog { display:none; }
}
.dates, .availability { grid-column:1/-1; border-top:1px solid var(--line); padding-top:15px; }
.dates h3, .availability { font:600 16px/1.5 'Songti SC',serif; margin:0; }
.availability select { font:14px sans-serif; width:100%; margin-top:10px; }
.presets,.range { display:flex; align-items:center; justify-content:space-between; gap:6px; margin-top:8px; }
.dates .presets button { border:0; padding:6px 2px; color:var(--muted); }
.dates .presets button[aria-pressed=true] { color:var(--accent); box-shadow: inset 0 -2px var(--accent); font-weight:600; }
.dates .range input { flex:1; min-width:0; padding:6px; text-align:center; font-size:15px; }
.dates .range button { padding:7px 10px; flex:none; background:var(--ink); color:var(--paper); }
.dates p { color:var(--error); }
.refine .picker :deep(input[type=checkbox]) { width:18px; min-height:18px; }
.refine .picker :deep(input[type=search]) { width:100%; min-width:100px; background:transparent; }
.refine .picker :deep(.choices label) { padding:8px 0; }
.refine .picker :deep(.choices span) { min-width:0; }
.refine .filters .picker { grid-column:1/-1; min-height:0; }
@media(max-width:760px) {
  .availability { display:flex; align-items:center; justify-content:space-between; }
  .availability select { width:65%; margin:0; }
}
.filter-toggle, .filters .more-filters { display:none; }
#advanced-filters { display:grid; grid-column:1/-1; gap:14px; }
@media(max-width:760px) {
  .refine header h2, .refine .filters.compact { display:none; }
  .refine header .filter-toggle { display:inline-flex; align-items:center; font-weight:600; }
  .refine .filters .more-filters { display:block; grid-column:1/-1; text-align:center; color:var(--accent); }
  #advanced-filters:not(.opened) { display:none; }
  .refine:has(.compact) { margin-block:4px; padding-block:0; }
  .mode { justify-content:space-between; align-items:center; margin-bottom:8px; }
  .mode button, .refine header button, .presets button { min-height:40px; }
}
</style>
