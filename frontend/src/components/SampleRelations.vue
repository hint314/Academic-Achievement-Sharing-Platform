<script setup lang="ts">
import { computed, ref } from 'vue'
import { samples, summarize } from './sampleRelations'
import CoauthorGraph from './CoauthorGraph.vue'

const revoked = ref(false)
const result = computed(() => summarize(revoked.value
  ? samples.map(work => ({ ...work, approved: work.id !== 'A' && work.approved }))
  : samples))
const points: Record<string, { x: number; y: number }> = {
  甲: { x: 42, y: 32 }, 乙: { x: 238, y: 32 },
  丙: { x: 42, y: 152 }, 丁: { x: 238, y: 152 },
}
const nodes = computed(() => [...new Set(result.value.edges.flatMap(e => [e.from, e.to]))])
</script>

<template>
  <h1 class="example-heading">合作分析示例</h1>
  <CoauthorGraph />
  <section aria-labelledby="sample-heading" class="demo">
    <h2 id="sample-heading">机构与合作分析 <small>固定样例</small></h2>
    <p>以下机构与学者均为虚构，不计入上方全库统计。成果 A 由松林大学的甲、乙与星河研究院的丙共同完成。</p>
    <div class="actions">
      <button @click="revoked = !revoked">{{ revoked ? '恢复' : '撤销' }}样例 A 的来源许可</button>
      <span role="status">样例中可见成果 {{ result.total }} 项</span>
    </div>
    <div class="panels">
      <div>
        <h3>机构排名</h3>
        <p>同一成果在每家机构只计一次，数量相同并列。</p>
        <ol>
          <li v-for="row in result.ranking" :key="row.name">
            <span>第 {{ result.ranking.findIndex(item => item.count === row.count) + 1 }} 名</span>
            {{ row.name }} <b>{{ row.count }} 项</b>
          </li>
        </ol>
      </div>
      <div>
        <h3>学者合作图</h3>
        <p>连线数字表示两人共同发表的成果数。</p>
        <svg viewBox="0 0 280 184" role="img" aria-label="样例学者合作图">
          <g v-for="edge in result.edges" :key="edge.from + edge.to">
            <line :x1="points[edge.from]!.x" :y1="points[edge.from]!.y"
                  :x2="points[edge.to]!.x" :y2="points[edge.to]!.y"
                  stroke="#815739" :stroke-width="edge.count * 2" />
            <text :x="(points[edge.from]!.x + points[edge.to]!.x) / 2"
                  :y="(points[edge.from]!.y + points[edge.to]!.y) / 2"
                  stroke="#fffdf7" stroke-width="7" paint-order="stroke">{{ edge.count }}</text>
          </g>
          <g v-for="name in nodes" :key="name" :transform="'translate(' + points[name]!.x + ',' + points[name]!.y + ')'">
            <circle r="19" fill="#3d4935" /><text fill="white">{{ name }}</text>
          </g>
        </svg>
        <p class="pairs">{{ result.edges.map(e => e.from + '与' + e.to + ' ' + e.count + ' 项').join('、') }}</p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.demo { border-top: 2px solid #815739; margin-top: 28px; padding-top: 20px; }
h2, h3 { font: bold 22px 'Songti SC', SimSun, serif; margin: 0; }
small { background: #815739; color: white; font: 14px sans-serif; padding: 4px 8px; vertical-align: middle; }
.actions, li { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; }
button { padding: 8px 14px; border: none; border-radius: 3px; background: #3d4935; color: white; }
.panels { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 18px; }
.panels > div { min-width: 0; background: #fffdf7; border: 1px solid #d5cdb9; padding: 18px; }
ol { padding: 0; }
li { border-top: 1px solid #d5cdb9; padding: 15px 0; }
li span { color: #815739; }
b { margin-left: auto; }
svg { display: block; width: min(100%, 340px); margin: auto; }
text { text-anchor: middle; dominant-baseline: central; font-size: 14px; }
.pairs { text-align: center; margin-bottom: 0; }
@media (max-width: 760px) { .panels { grid-template-columns: 1fr; } }
</style>
