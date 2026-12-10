<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { get, typeNames, detailNames, type Achievement, type Detail, type Statistics, type PublicScholar } from '../api'

const route = useRoute()
const q = ref(''), kind = ref(''), year = ref(''), sort = ref('newest')
const page = ref(1), total = ref(0), items = ref<Achievement[]>([])
const busy = ref(false), error = ref('')
const stats = ref<Statistics | null>(null)
const detail = ref<Detail | null>(null)
const person = ref<PublicScholar | null>(null)
const mode = computed(() => String(route.name))
const largestYear = computed(() => Math.max(1, ...(stats.value?.by_year.map(row => row.count) ?? [])))
let request = 0

async function search(reset = true) {
  if (reset) page.value = 1
  const sequence = ++request
  busy.value = true
  error.value = ''
  const params = new URLSearchParams({ q: q.value, page: String(page.value), page_size: '10', sort: sort.value })
  if (kind.value) params.set('achievement_type', kind.value)
  if (year.value) params.set('year', year.value)
  try {
    const result = await get<{ items: Achievement[]; total: number }>('/achievements?' + params)
    if (sequence !== request) return
    items.value = result.items
    total.value = result.total
  } catch (e) {
    if (sequence === request) error.value = (e as Error).message
  } finally {
    if (sequence === request) busy.value = false
  }
}

function paginate(value: number) {
  page.value = value
  search(false)
}

watch(() => route.fullPath, async () => {
  const sequence = ++request
  busy.value = true
  error.value = ''
  detail.value = null
  person.value = null
  try {
    if (mode.value === 'search') {
      await search(false)
      stats.value = await get<Statistics>('/statistics')
      return
    }
    if (mode.value === 'detail') {
      const result = await get<Detail>('/achievements/' + route.params.id)
      if (sequence === request) detail.value = result
    } else if (mode.value === 'scholar') {
      const result = await get<PublicScholar>('/scholars/' + route.params.id)
      if (sequence === request) person.value = result
    } else {
      const result = await get<Statistics>('/statistics')
      if (sequence === request) stats.value = result
    }
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    if (sequence === request) busy.value = false
  }
}, { immediate: true })
</script>

<template>
  <template v-if="mode === 'search'">
    <section class="hero">
      <div class="eyebrow">Academic Discovery</div>
      <h1>连接研究，发现成果。</h1>
      <p class="muted">从论文、专利、科研项目与获奖中，查找你关心的研究。</p>
      <form class="search-form" @submit.prevent="search()">
        <input v-model="q" aria-label="检索关键词" placeholder="搜索成果题名或学者姓名…">
        <button class="primary" type="submit" :disabled="busy">{{ busy ? '检索中…' : '检索成果' }}</button>
      </form>
      <div class="filters">
        <span class="muted">筛选</span>
        <select v-model="kind" aria-label="成果类型" @change="search()"><option value="">全部类型</option><option v-for="(name,key) in typeNames" :key="key" :value="key">{{ name }}</option></select>
        <input v-model="year" type="number" min="1900" :max="new Date().getFullYear()+1" aria-label="年份" placeholder="年份" @change="search()">
        <select v-model="sort" aria-label="排序" @change="search()"><option value="newest">年份从新到旧</option><option value="oldest">年份从旧到新</option></select>
      </div>
    </section>
    <div class="layout">
      <section aria-label="检索结果">
        <div class="results-header"><span>检索结果 <span class="muted">{{ total }} 项</span></span><span class="muted">公开成果</span></div>
        <div v-if="error" class="error" role="alert">{{ error }} <button @click="search(false)">重试</button></div>
        <div v-else-if="busy" class="loading">正在查找成果…</div>
        <template v-else>
          <article v-for="item in items" :key="item.id" class="result-card">
            <div class="card-top"><span class="type-label">{{ typeNames[item.achievement_type] }}</span><span>{{ item.year ?? '年份未知' }}</span><span v-if="item.synthetic">模拟数据</span></div>
            <h2><RouterLink :to="'/achievements/'+item.id">{{ item.title }}</RouterLink></h2>
            <div class="card-bottom"><span>{{ item.open_access_status === 'OPEN' ? '开放获取' : '元数据记录' }}</span><RouterLink :to="'/achievements/'+item.id" class="arrow">查看详情</RouterLink></div>
          </article>
          <div v-if="!items.length" class="empty">暂无匹配成果。可以尝试更换关键词或放宽筛选条件。</div>
        </template>
        <div class="pagination"><button :disabled="page===1 || busy" @click="paginate(page-1)">上一页</button><span>第 {{ page }} 页</span><button :disabled="page*10>=total || busy" @click="paginate(page+1)">下一页</button></div>
      </section>
      <aside class="side-panel"><h2>已公开成果</h2><div class="big-number">{{ stats?.total ?? '—' }}</div><p class="muted">来自许可明确的数据源</p><div v-for="(name,key) in typeNames" :key="key" class="stat-row"><span>{{ name }}</span><span>{{ stats?.by_type[key] ?? 0 }}</span></div><p class="note">详情页保留来源与更新时间。模拟数据会单独标记；未确认的记录进入复核流程。</p></aside>
    </div>
  </template>
  <template v-else>
    <RouterLink to="/" class="back">返回成果发现</RouterLink>
    <div v-if="error" class="error" role="alert">{{ error }}</div>
    <div v-else-if="busy" class="loading">正在加载…</div>
    <article v-else-if="detail" class="detail">
      <div class="eyebrow">{{ typeNames[detail.achievement_type] }} · {{ detail.year ?? '年份未知' }} <span v-if="detail.synthetic">· 模拟数据</span></div>
      <h1>{{ detail.title }}</h1>
      <div class="author-list"><RouterLink v-for="author in detail.authors" :key="author.id" :to="'/scholars/'+author.id">{{ author.name }}</RouterLink></div>
      <h2>成果信息</h2><dl class="metadata"><template v-for="(value,key) in detail.type_details" :key="key"><dt>{{ detailNames[key] ?? key }}</dt><dd>{{ Array.isArray(value) ? value.join('、') : value ?? '来源未提供' }}</dd></template><dt>数据更新时间</dt><dd>{{ new Date(detail.updated_at).toLocaleString() }}</dd></dl>
      <template v-if="detail.abstract"><h2>摘要</h2><p>{{ detail.abstract }}</p></template>
      <h2>来源与追溯</h2><div v-for="source in detail.sources" :key="source.name"><a v-if="source.url" :href="source.url" target="_blank" rel="noopener noreferrer" class="source-link">{{ source.name }}</a><span v-else>{{ source.name }}</span><p class="muted">获取于 {{ new Date(source.ingested_at).toLocaleString() }}</p></div>
    </article>
    <template v-else-if="person"><section class="hero"><div class="eyebrow">Researcher Profile</div><h1>{{ person.name }}</h1><p class="muted">根据公开来源建立的学者记录 · 已公开成果 {{ person.items.length }} 项</p><p v-if="person.public_bio" class="bio-text">{{ person.public_bio }}</p><p v-if="person.interests.length">研究兴趣：{{ person.interests.join('、') }}</p><p v-if="person.homepage_url"><a :href="person.homepage_url" target="_blank" rel="noopener noreferrer" class="source-link">个人主页</a></p><span v-if="person.claimed" class="role-badge">已认领</span><RouterLink v-else :to="'/scholars/' + person.id + '/claim'" class="secondary-button">认领此门户</RouterLink></section><article v-for="item in person.items" :key="item.id" class="result-card"><div class="card-top">{{ typeNames[item.achievement_type] }} · {{ item.year }}</div><h2><RouterLink :to="'/achievements/'+item.id">{{ item.title }}</RouterLink></h2></article></template>
    <template v-else-if="stats && mode === 'overview'"><section class="hero"><div class="eyebrow">Collection Overview</div><h1>数据概览</h1><p class="muted">按当前可公开的规范成果统计，展示数据覆盖范围。</p></section><div class="overview-grid"><section v-for="(name,key) in typeNames" :key="key" class="metric"><p class="muted">{{ name }}</p><div class="big-number">{{ stats.by_type[key] ?? 0 }}</div></section></div><section class="detail"><h2>年度成果分布</h2><div v-for="row in stats.by_year" :key="row.year" class="bar-row"><span>{{ row.year }}</span><div class="bar-track"><div class="bar" :style="{width:row.count/largestYear*100+'%'}"></div></div><span>{{ row.count }}</span></div><p v-if="stats.total<30" class="note">样本有限。</p><p class="note">{{ stats.definition }}。生成于 {{ new Date(stats.generated_at).toLocaleString() }}。</p></section></template>
  </template>
</template>
