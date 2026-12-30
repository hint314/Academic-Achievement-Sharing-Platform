<script setup lang="ts">
import { computed, onMounted, ref, shallowRef } from 'vue'
import InstitutionRanking from '../components/InstitutionRanking.vue'
import { get, typeNames, type Statistics } from '../api'

const stats = shallowRef<Statistics>()
const loading = ref(false)
const failed = ref(false)
const expanded = ref(false)
const fieldTerm = ref('')
const limit = ref(50)
const allYears = ref(false)
const hovered = ref<number>()
const format = new Intl.NumberFormat('zh-CN').format

async function load() {
  loading.value = true
  failed.value = expanded.value = allYears.value = false
  limit.value = 50
  fieldTerm.value = ''
  hovered.value = undefined
  stats.value = undefined
  try {
    stats.value = await get<Statistics>('/statistics')
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}
onMounted(load)

const types = computed(() => Object.keys({ ...typeNames, ...stats.value?.by_type }).map(key => ({
  key, label: typeNames[key] ?? key, count: stats.value?.by_type[key] ?? 0,
})))
const ranked = computed(() => [...(stats.value?.by_field ?? [])].sort((a,b) => b.count - a.count))
const labels = computed(() => ranked.value.map(row => row.label.toLowerCase()))
const fieldList = ref<HTMLOListElement>()
function resetFields() {
  limit.value = 50
  if (fieldList.value) fieldList.value.scrollTop = 0
}
const fields = computed(() => {
  if (!expanded.value) return ranked.value.slice(0, 8)
  const term = fieldTerm.value.trim().toLowerCase()
  if (!term) return ranked.value
  const names = labels.value
  return ranked.value.filter((_, i) => names[i]!.includes(term))
})
const years = computed(() => [...(stats.value?.by_year ?? [])].sort((a,b) => a.year - b.year))
const missing = computed(() => (stats.value?.total ?? 0) - years.value.reduce((sum, y) => sum + y.count, 0))
const visibleYears = computed(() => allYears.value ? years.value : years.value.slice(-20))
const peak = computed(() => visibleYears.value.reduce((best, row) => !best || row.count > best.count ? row : best, undefined as Statistics['by_year'][number] | undefined))
const selected = computed(() => visibleYears.value.find(y => y.year === hovered.value) ?? peak.value)

function showYear(index: number) {
  const length = visibleYears.value.length
  if (index === 0 || index === length - 1) return true
  if (allYears.value) return index % 5 === 0 && index < length - 2
  return length > 5 && index === Math.floor(length / 2)
}
</script>

<template>
  <article class="overview" :aria-busy="loading">
    <header>
      <h1>数据概览</h1>
      <template v-if="stats">
        <time :datetime="stats.generated_at">更新于 {{ new Date(stats.generated_at).toLocaleString('zh-CN') }}</time>
        <button @click="load">刷新统计</button>
      </template>
    </header>
    <p v-if="loading" role="status">正在统计公开成果…</p>
    <div v-else-if="failed">
      <span role="alert">统计数据加载失败，请稍后重试。</span>
      <button @click="load">重试</button>
    </div>
    <template v-else-if="stats">
      <div class="summary">
        <div>公开成果总量 <strong>{{ format(stats.total) }}</strong> 项</div>
        <div>覆盖 <strong>{{ format(stats.by_field.length) }}</strong> 个主领域</div>
      </div>
      <p v-if="!stats.total" role="status">暂无符合公开条件的成果。</p>
      <p v-else-if="stats.total < 30">样本有限，公开成果不足 30 项，分布仅供参考。</p>
      <div v-if="stats.total" class="charts">
        <section class="annual">
          <header>
            <h2>年度成果分布</h2>
            <button v-if="years.length > 20" :aria-pressed="allYears" @click="allYears = !allYears; hovered = undefined">
              {{ allYears ? '最近 20 个年份' : '所有年份' }}
            </button>
          </header>
          <p v-if="selected" class="readout">{{ selected === peak ? '峰值 · ' : '' }}{{ selected.year }} 年　<b>{{ format(selected.count) }}</b> 项</p>
          <div class="viewport">
            <div v-if="peak" class="plot" :class="{ history: allYears }" @mouseleave="hovered = undefined" @focusout="hovered = undefined">
              <RouterLink v-for="(row,i) in visibleYears" :key="row.year" v-memo="[row, allYears, row === selected]"
                :to="{name:'search',query:{year:String(row.year)}}"
                :aria-label="row.year + ' 年，' + format(row.count) + ' 项'"
                :class="{ active: row === selected }" @mouseenter="hovered = row.year" @focus="hovered = row.year">
                <i :style="{ height: row.count / Math.max(1,peak.count) * 100 + '%' }"></i>
                <span v-if="showYear(i)">{{ row.year }}</span>
              </RouterLink>
            </div>
          </div>
          <p v-if="missing > 0">年份未知　{{ format(missing) }} 项</p>
        </section>
        <section class="fields">
          <header>
            <h2>研究领域分布</h2>
            <button v-if="ranked.length > 8" :aria-expanded="expanded" @click="expanded = !expanded; fieldTerm = ''; resetFields()">
              {{ expanded ? '收起领域' : '查看全部 ' + format(ranked.length) + ' 个领域' }}
            </button>
          </header>
          <input v-if="expanded" v-model="fieldTerm" @input="resetFields" type="search" aria-label="查找领域" placeholder="按领域名称查找">
          <p v-if="!fields.length">暂无匹配领域</p>
          <ol ref="fieldList" :class="{ expanded }">
            <li v-for="row in fields.slice(0, limit)" :key="row.key" v-memo="[row]">
              <RouterLink :to="{name:'search',query:{field_id:row.key}}">
                <span>{{ row.label }}</span><b>{{ format(row.count) }}</b>
                <i :style="{width: row.count / (ranked[0]?.count || 1) * 100 + '%'}"></i>
              </RouterLink>
            </li>
          </ol>
          <button v-if="fields.length > limit" @click="limit += 50">显示更多领域（{{ limit }} / {{ format(fields.length) }}）</button>
        </section>
        <section class="types">
          <h2>成果类型分布</h2>
          <ul>
            <li v-for="row in types" :key="row.key">
              <RouterLink v-if="row.count && typeNames[row.key]" :to="{name:'search',query:{achievement_type:row.key}}">{{ row.label }} ↗</RouterLink>
              <span v-else>{{ row.label }}</span>
              <b>{{ format(row.count) }}</b>
            </li>
          </ul>
        </section>
      </div>
      <details><summary>统计口径</summary>{{ stats.definition }}</details>
    </template>
    <InstitutionRanking v-if="stats" />
  </article>
</template>

<style scoped>
.overview { font-size: 14px; font-variant-numeric: tabular-nums; }
header, .summary, .types li { display:flex; align-items:center; flex-wrap:wrap; gap: 8px 20px; }
header { margin-bottom: 16px; }
h1,h2 { margin:0 auto 0 0; font-family:'Songti SC',SimSun,serif; }
h1 { font-size:34px; }
h2 { font-size:23px; }
time, details, .types span { color:var(--muted); }
button, summary { color:var(--accent); background:none; border:0; padding:8px 0; cursor:pointer; }
button:hover, a:hover { text-decoration:underline; text-underline-offset:4px; }
[role=alert] { color:var(--error); }
.summary { gap:8px 5vw; border-block:1px solid var(--line); padding:16px 0; }
strong { margin:0 6px; font: 40px Georgia,serif; }
.charts { display:grid; grid-template-columns: 1.45fr 1fr; gap:32px 5vw; margin:30px 0; }
section { min-width:0; }
.fields { grid-column:2; grid-row:1 / 3; }
input { padding:10px; width:100%; background:transparent; border:1px solid var(--accent); margin-bottom:10px; }
ol,ul { padding:0; margin:0; list-style:none; }
.expanded { max-height:480px; overflow:auto; }
.fields a { display:grid; grid-template-columns:1fr auto; gap:8px 14px; padding:10px 0; overflow-wrap:anywhere; }
.fields i { grid-column:1 / -1; background:var(--accent); height:3px; }
.types li { justify-content:space-between; padding:10px 0; border-bottom:1px solid var(--line); }
.readout { color:var(--accent); margin:0 0 10px; }
.readout b { font:26px Georgia,serif; }
.viewport { overflow-x:auto; }
.plot.history a { min-width:24px; }
.plot { display:flex; height:200px; margin:0 0 32px; border-bottom:1px solid var(--line); }
.plot a { display:flex; position:relative; align-items:flex-end; flex:1; min-width:0; }
.plot i { width:80%; max-width:50px; margin:auto auto 0; background:var(--ink); min-height:1px; }
.plot .active i { background:var(--accent); }
.plot span { position:absolute; top:calc(100% + 6px); left:50%; transform:translateX(-50%); color:var(--muted); }
.plot a:first-child span { left:0; transform:none; }
.plot a:last-child:not(:first-child) span { left:auto; right:0; transform:none; }
@media(max-width:800px) {
  .charts { display:flex; flex-direction:column; }
  h1 { width:100%; font-size:28px; }
  header { gap:4px 10px; }
  .summary { justify-content:space-between; }
  strong { font-size:26px; margin:0; }
  .plot { height:150px; }
}
</style>
