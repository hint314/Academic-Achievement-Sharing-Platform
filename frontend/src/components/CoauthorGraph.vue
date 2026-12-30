<script setup lang="ts">
import { computed, shallowRef, ref } from 'vue'
import { authorLimit, loadCooperation, paperLimit, windowSize } from './cooperation'

type Result = Awaited<ReturnType<typeof loadCooperation>>
const result = shallowRef<Result>()
const active = shallowRef<Result['edges'][number]>()
const busy = ref(false)
const failed = ref(false)
const person = ref('')
const filtered = computed(() => (result.value?.edges || []).filter(e => !person.value || e.from === person.value || e.to === person.value))
function choose(id:string) {
  person.value = person.value === id ? '' : id
  active.value = undefined
}
function move(event:KeyboardEvent) {
  const current = event.currentTarget as SVGGElement
  const nodes = Array.from(current.ownerSVGElement!.querySelectorAll<SVGGElement>('g[role=button]'))
  const index = nodes.indexOf(current)
  const step = ['ArrowRight','ArrowDown'].includes(event.key) ? 1 : ['ArrowLeft','ArrowUp'].includes(event.key) ? -1 : 0
  if (!step && !['Home','End'].includes(event.key)) return
  event.preventDefault()
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? nodes.length - 1 : (index + step + nodes.length) % nodes.length
  current.setAttribute('tabindex','-1')
  nodes[next]!.setAttribute('tabindex','0')
  nodes[next]!.focus()
}

async function load() {
  busy.value = true
  failed.value = false
  person.value = ''
  result.value = undefined
  active.value = undefined
  try {
    result.value = await loadCooperation()
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="cooperation" aria-labelledby="coauthor-heading">
    <header>
      <h2 id="coauthor-heading">论文合著图 <small>本地公开样本</small></h2>
      <button class="load" :disabled="busy" @click="load">
        {{ busy ? '正在取样…' : result ? '重新取样' : failed ? '重新加载合著图' : '查看合著图' }}
      </button>
    </header>
    <p class="scope">从最新 {{ windowSize }} 篇公开论文中选取至多 {{ paperLimit }} 篇非模拟论文，合计不超过 {{ authorLimit }} 位作者。</p>
    <p v-if="failed" role="alert">合著图加载失败，请重试。</p>
    <template v-if="result">
      <p v-if="result.papers.length && result.papers.length < 30">样本有限，合著关系仅反映本次取样。</p>
      <div class="metrics" role="status">
        <span><b>{{ result.papers.length }}</b> 篇论文</span>
        <span><b>{{ result.authors.size }}</b> 位作者</span>
        <span><b>{{ result.edges.length }}</b> 对合著者</span>
        <time :datetime="result.generatedAt.toISOString()">取样于 {{ result.generatedAt.toLocaleString('zh-CN') }}</time>
      </div>
      <p v-if="result.truncated || result.skipped || result.unavailable" class="note">
        <span v-if="result.truncated">已按取样上限截断。</span>
        <span v-if="result.skipped">因作者数上限跳过 {{ result.skipped }} 篇。</span>
        <span v-if="result.unavailable">另有 {{ result.unavailable }} 篇已不可用，未计入。</span>
      </p>
      <p v-if="!result.papers.length">本次范围内暂无符合条件的论文。</p>
      <p v-else-if="!result.edges.length">没有论文包含两位或以上作者，暂无合著关系。</p>
      <div v-else class="panels">
        <figure>
          <figcaption>选择作者圆点筛选合著明细，线越粗表示合著越多。方向键切换，回车选择，Esc 清除。</figcaption>
          <svg v-for="group in result.groups" :key="group.first" :viewBox="'0 0 320 ' + group.height"
               role="group" :aria-label="'合著关系，' + group.positions.size + ' 位作者'">
            <g v-for="edge in group.edges" :key="edge.from + '-' + edge.to"
               :class="{ selected: active === edge, muted: active ? active !== edge : person && ![edge.from,edge.to].includes(person) }">
              <title>{{ result.authors.get(edge.from) }} 与 {{ result.authors.get(edge.to) }} 合著 {{ edge.papers.length }} 篇</title>
              <line :x1="group.positions.get(edge.from)!.x" :y1="group.positions.get(edge.from)!.y"
                    :x2="group.positions.get(edge.to)!.x" :y2="group.positions.get(edge.to)!.y"
                    :stroke-width="1 + edge.papers.length * 1.5" />
              <text v-if="group.positions.size <= 3"
                    :x="(group.positions.get(edge.from)!.x + group.positions.get(edge.to)!.x) / 2"
                    :y="(group.positions.get(edge.from)!.y + group.positions.get(edge.to)!.y) / 2">
                {{ edge.papers.length }} 篇
              </text>
            </g>
            <g v-for="[id, point] in group.positions" :key="id" role="button" :tabindex="id === group.first ? 0 : -1"
               :aria-label="result.nodes.get(id)!.number + ' 号作者 ' + result.authors.get(id) + '，编号 ' + id"
               :aria-pressed="person === id" @click="choose(id)" @keydown="move" @keydown.enter.prevent="choose(id)"
               @keydown.space.prevent="choose(id)" @keydown.esc.prevent="choose('')" :transform="'translate(' + point.x + ',' + point.y + ')'">
              <title>{{ result.authors.get(id) }} · ID {{ id }}</title>
              <circle r="19" :class="{ highlighted: person === id || active?.from === id || active?.to === id }" />
              <text fill="white">{{ result.nodes.get(id)!.number }}</text>
            </g>
          </svg>
        </figure>
        <div class="pairs">
          <h3>合著明细</h3>
          <p role="status">{{ person ? result.authors.get(person) + ' · ' + filtered.length + ' 对合著关系' : '选择一对作者，查看共同发表的论文。' }}</p>
          <button v-if="person" class="secondary-button" @click="choose('')">显示全部合著者</button>
          <div class="rows">
            <div v-for="edge in filtered" :key="edge.from + '-' + edge.to" class="row">
              <button class="pair" :aria-expanded="active === edge" @click="active = active === edge ? undefined : edge">
                <span v-for="id in [edge.from, edge.to]" :key="id" class="person">
                  <i>{{ result.nodes.get(id)!.number }}</i>
                  <span><span class="name">{{ result.nodes.get(id)!.name }}</span><small>ID {{ id }}</small></span>
                </span>
                <strong>{{ edge.papers.length }} 篇</strong>
              </button>
              <div v-if="active === edge" class="links">
                <RouterLink v-for="paper in result.papers.filter(p => edge.papers.includes(p.id))" :key="paper.id"
                            :to="'/achievements/' + paper.id">{{ paper.title }}</RouterLink>
              </div>
            </div>
          </div>
        </div>
      </div>
      <details v-if="result.papers.length">
        <summary>核对取样论文与署名（{{ result.papers.length }} 篇）</summary>
        <ol>
          <li v-for="paper in result.papers" :key="paper.id">
            <RouterLink :to="'/achievements/' + paper.id">{{ paper.title }}</RouterLink>
            {{ paper.authors.map(id => result!.authors.get(id) + '（ID ' + id + '）').join('、') || '无作者署名' }}
          </li>
        </ol>
      </details>
    </template>
  </section>
</template>

<style scoped>
.cooperation { border-top: 1px solid var(--accent); padding:20px 0; overflow-wrap: anywhere; }
.scope { color:var(--muted); }
header, .metrics { display: flex; align-items: center; gap: 8px 20px; flex-wrap: wrap; }
h2, h3 { margin: 0; font: bold 22px 'Songti SC', SimSun, serif; }
h2 small { font: 14px sans-serif; color: #3d4935; border: 1px solid #879379; padding: 3px 7px; vertical-align: middle; }
button { background: none; border: 0; color: inherit; }
.load { margin-left: auto; border-radius: 3px; padding: 8px 16px; background: #3d4935; color: #fff; }
p { margin: 10px 0 0; }
.metrics { border-block: 1px solid #ddd5bf; padding: 10px 0; margin-top: 14px; }
b { font: bold 24px Georgia, serif; color: #815739; }
time { margin-left: auto; color: #605c50; font-size: 13px; }
.note, [role=alert], strong { color: #815739; }
.panels { display: grid; grid-template-columns: minmax(0, 4fr) minmax(0, 5fr); gap: 22px; margin-top: 16px; }
figure { margin: 0; background: #f3f2e9; padding: 16px; border: 1px solid #dfddce; }
figcaption, .pairs p { color: #605c50; font-size: 13px; margin: 0 0 10px; }
svg { display: block; width: min(100%, 350px); margin: auto; }
svg + svg { border-top: 1px dashed #c7c6b6; }
g[role=button] { cursor:pointer; }
g[role=button]:focus-visible { outline:3px solid var(--accent); outline-offset:3px; }
g[role=button]:focus:not(:focus-visible) { outline:none; }
g[role=button]:focus-visible circle, g[role=button]:hover circle { stroke:var(--accent); stroke-width:4px; }
g[aria-pressed=true] circle { stroke:#7a3d16; stroke-width:3px; stroke-dasharray:5 3; }
line { stroke: #916848; }
.selected line { stroke: #743410; }
.muted { opacity: .26; }
circle, i { fill: #3d4935; background: #3d4935; }
.highlighted, [aria-expanded=true] i { fill: #884c29; background: #884c29; }
text { text-anchor: middle; dominant-baseline: central; font: bold 16px Georgia, serif; }
line + text { font: bold 14px sans-serif; fill: #774826; stroke: #f3f2e9; stroke-width: 8; paint-order: stroke; }
h3 { font-size: 19px; margin-bottom: 4px; }
.rows { max-height: 410px; overflow: auto; }
.row { border-top: 1px solid #ddd5bf; }
.pair { width: 100%; display: grid; grid-template-columns: 1fr 1fr auto; gap: 12px; padding: 12px 6px; align-items: center; text-align: left; }
.pair:focus-visible { outline-offset: -2px; }
.pair:hover, [aria-expanded=true], .links { background: #f5efe3; }
.person { display: flex; align-items: center; gap: 8px; min-width: 0; }
i { font: bold 14px/24px Georgia, serif; flex: none; width: 24px; text-align: center; border-radius: 50%; color: white; }
.person small { display: block; color: #686050; font-size: 12px; }
details { border-top: 1px solid #ddd5bf; margin-top: 18px; padding-top: 12px; }
summary { cursor: pointer; color: #395539; font-weight: bold; }
li { margin-top: 12px; }
a { display: block; color: #315e47; text-decoration: underline; text-underline-offset: 3px; }
.links a { padding: 4px 12px 12px; }
@media (max-width: 800px) {
  header { gap: 10px; }
  h2 { font-size: 19px; }
  h2 small { font-size: 12px; padding: 3px 5px; }
  .load { padding: 8px 10px; }
  .panels { grid-template-columns: minmax(0, 1fr); }
  .rows { max-height:none; overflow:visible; }
  .metrics { gap: 6px 12px; }
  time { margin-left: 0; }
  .pair { grid-template-columns: 1fr auto; gap: 6px; }
  strong { grid-column: 2; grid-row: 1 / 3; }
}
</style>
