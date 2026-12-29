<script setup lang="ts">
import { ref } from 'vue'
import { get } from '../api'

type Ranking = {
  items: { id: string; name: string; count: number; rank: number }[]
  sample_size: number
  generated_at: string
}
const data = ref<Ranking>()
const busy = ref(false)
const failed = ref(false)

async function load() {
  busy.value = true
  failed.value = false
  data.value = undefined
  try {
    data.value = await get<Ranking>('/statistics/institutions')
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section aria-labelledby="org-title" class="ranking">
    <h2 id="org-title">机构成果排名</h2>
    <details><summary>排名规则</summary>全时段公开成果，排除模拟数据。仅统计有效署名机构，同一成果在每家机构只计一次，按数量并列，最多展示 20 家。</details>
    <button :disabled="busy" @click="load">{{ busy ? '统计中…' : data ? '刷新排名' : '查看排名' }}</button>
    <p v-if="failed" role="alert">机构排名加载失败，请重试。</p>
    <div v-if="data" aria-live="polite">
      <p>{{ data.sample_size }} 项成果 · 更新于 {{ new Date(data.generated_at).toLocaleString() }}</p>
      <p v-if="!data.items.length">暂无符合条件的机构。</p>
      <p v-else-if="data.sample_size < 30">样本有限，排名仅供参考。</p>
      <ol>
        <li v-for="row in data.items" :key="row.id">
          <span>第 {{ row.rank }} 名</span><RouterLink :to="{name:'graph', query:{mode:'institution', id:row.id}}">{{ row.name }} ↗</RouterLink><b>{{ row.count }} 项</b>
        </li>
      </ol>
    </div>
  </section>
</template>

<style scoped>
.ranking { margin-block: 1.5rem; padding: 20px 0; border-top: 1px solid var(--accent); display:grid; grid-template-columns:1fr auto; gap:10px; }
.ranking > button { grid-column:2; grid-row:1; }
.ranking > :is(details,p,div) { grid-column:1/-1; }
summary { cursor:pointer; color:var(--muted); }
h2 { margin: 0; font: bold 22px 'Songti SC',serif; }
button { padding: .6rem 1rem; background: var(--ink); color: white; border: 0; cursor: pointer; }
ol { padding: 0; }
li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 1rem; padding: .6rem 0; border-bottom: 1px solid #dedacb; overflow-wrap: anywhere; }
</style>
