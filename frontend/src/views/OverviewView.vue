<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import InstitutionRanking from '../components/InstitutionRanking.vue'
import SampleRelations from '../components/SampleRelations.vue'
import { get, typeNames, type Statistics } from '../api'

const stats = ref<Statistics>()
const loading = ref(false)
const failed = ref(false)
const expanded = ref(false)
const format = new Intl.NumberFormat('zh-CN').format

async function load() {
  loading.value = true
  failed.value = false
  expanded.value = false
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

const distributions = computed(() => {
  const data = stats.value
  if (!data?.total) return []
  const types = Object.keys({ ...typeNames, ...data.by_type }).map((key) => ({
    key, label: typeNames[key] ?? key, count: data.by_type[key] ?? 0,
  }))
  const years = data.by_year.map(({ year, count }) => ({ key: String(year), label: String(year), count }))
  const missing = data.total - years.reduce((sum, row) => sum + row.count, 0)
  if (missing > 0) years.push({ key: 'unknown', label: '年份未知', count: missing })
  return [
    { title: '研究领域分布', rows: data.by_field, color: '#3d4935' },
    { title: '成果类型分布', rows: types, color: '#815739' },
    { title: '年度成果分布', rows: years, color: '#315e47' },
  ].map(group => ({
    ...group,
    peak: group.rows.reduce((max, row) => Math.max(max, row.count), 1),
  }))
})
</script>

<template>
  <article class="overview" :aria-busy="loading">
    <header class="banner">
      <h1>数据概览</h1>
      <p>全时段公开成果 · 主领域、类型与年度分布</p>
    </header>
    <p v-if="loading" role="status">正在统计公开成果…</p>
    <div v-else-if="failed" class="summary">
      <span role="alert">统计数据加载失败，请稍后重试。</span>
      <button @click="load">重试</button>
    </div>
    <template v-else-if="stats">
      <div class="summary">
        <div>公开成果总量 <strong>{{ format(stats.total) }}</strong> 项</div>
        <div>覆盖 <strong>{{ format(stats.by_field.length) }}</strong> 个主领域</div>
        <time :datetime="stats.generated_at">更新于 {{ new Date(stats.generated_at).toLocaleString('zh-CN') }}</time>
        <button @click="load">刷新统计</button>
      </div>
      <p v-if="!stats.total" role="status">暂无符合公开条件的成果。</p>
      <p v-else-if="stats.total < 30" class="notice">样本有限，公开成果不足 30 项，分布仅供参考。</p>
      <div v-if="stats.total" class="charts">
        <section v-for="(group, index) in distributions" :key="group.title">
          <h2>{{ group.title }}<small>单位：项</small></h2>
          <ul>
            <li v-for="row in index === 0 && !expanded ? group.rows.slice(0, 8) : group.rows" :key="row.key">
              <span>{{ row.label }}</span>
              <b>{{ format(row.count) }}</b>
              <div class="track" aria-hidden="true">
                <div :style="{ width: row.count / group.peak * 100 + '%', background: group.color }"></div>
              </div>
            </li>
          </ul>
          <button v-if="index === 0 && group.rows.length > 8" :aria-expanded="expanded" @click="expanded = !expanded">
            {{ expanded ? '收起领域' : '查看全部 ' + format(group.rows.length) + ' 个领域' }}
          </button>
        </section>
      </div>
      <p class="definition">统计口径 · {{ stats.definition }}</p>
    </template>
    <InstitutionRanking v-if="stats" />
    <SampleRelations />
  </article>
</template>

<style scoped>
.overview { background: #f3f0e6; color: #2b2c24; padding: clamp(14px, 2vw, 28px); font-size: 14px; line-height: 1.6; font-variant-numeric: tabular-nums; }
.banner { padding: clamp(24px, 4vw, 56px) 5%; background: linear-gradient(90deg, #30352b 0%, #30352be6 30%, #30352b15 85%), url('../assets/academy-fresco.png') center 47% / cover; color: #fffdf4; }
h1, h2 { font-family: 'Songti SC', SimSun, serif; margin: 0; }
h1 { font-size: clamp(32px, 4vw, 50px); letter-spacing: .08em; }
.banner p { margin: 6px 0 0; }
.summary, h2 { display: flex; align-items: center; gap: 12px 28px; flex-wrap: wrap; }
.summary { padding: 22px 0; border-bottom: 1px solid #d5cdb9; }
strong { font: bold 32px Georgia, serif; color: #815739; margin: 0 5px; }
time, small { margin-left: auto; font: 13px/1.6 sans-serif; color: #605c50; }
button { padding: 7px 16px; background: #3d4935; color: white; border: 0; border-radius: 3px; }
button:hover { background: #30352b; }
button:focus-visible { outline: 2px solid #815739; }
[role=alert] { color: #963a32; }
.notice { color: #815739; }
.charts { display: grid; gap: 16px; grid-template-columns: 1.3fr 1fr 1fr; margin-top: 20px; align-items: start; }
section { background: #fffdf7; border: 1px solid #d5cdb9; padding: 20px; min-width: 0; }
h2 { font-size: 21px; border-bottom: 1px solid #d5cdb9; padding-bottom: 12px; gap: 4px; }
ul { padding: 0; margin: 0; list-style: none; max-height: 470px; overflow-y: auto; }
li { display: grid; grid-template-columns: 1fr auto; gap: 6px 12px; padding: 10px 0; overflow-wrap: anywhere; }
.track { grid-column: 1 / -1; height: 7px; background: #eeeade; }
.track div { height: 100%; }
section button { margin-top: 14px; }
.definition { color: #605c50; margin: 20px 0 0; }
@media (max-width: 1000px) {
  .charts { grid-template-columns: 1fr 1fr; }
  section:first-child { grid-column: 1 / -1; }
  time { margin-left: 0; }
}
@media (max-width: 680px) {
  .charts { grid-template-columns: 1fr; }
  .banner { background-image: linear-gradient(#30352bc9, #30352bc9), url('../assets/academy-fresco.png'); }
  .summary { justify-content: space-between; gap: 10px; }
  strong { font-size: 24px; }
}
</style>
