<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, typeNames, type Achievement, type Statistics } from '../api'
import { detailLink } from '../research'

import { useGallery } from './useGallery'

const gallery = ref<HTMLElement>()
useGallery(gallery)
function returnToSearch() {
  gallery.value?.querySelector('input')?.focus({ preventScroll: true })
  window.scrollTo({ top: 0, behavior: motion.matches ? 'instant' : 'smooth' })
}

const router = useRouter()
const term = ref('')
function submit() {
  const q = term.value.trim()
  router.push({ name: 'search', query: q ? { q, sort: 'relevance' } : {} })
}

const pending = ref(true)
const recent = ref<Achievement[]>([])
const years = ref<Statistics['by_year']>([])
const selected = ref(0)
const timeline = computed(() => {
  const max = Math.max(1, ...years.value.map(row => row.count))
  return years.value.map((row, i) => ({
    ...row, x: 1000 * (i + .5) / years.value.length, y: 215 - row.count / max * 185
  }))
})
const current = computed(() => timeline.value[selected.value])
const points = computed(() => timeline.value.map(row => row.x + ',' + row.y).join(' '))

const scene = ref<HTMLElement>()
const archive = ref<HTMLElement>()
let observer: IntersectionObserver | undefined
const chart = ref<HTMLElement>()
let frame = 0
let motion: MediaQueryList
function scrollScene() {
  if (frame || motion.matches) return
  frame = requestAnimationFrame(() => {
    frame = 0
    const el = scene.value
    if (!el) return
    const progress = Math.min(1, window.scrollY / el.offsetHeight)
    el.style.setProperty('--progress', String(progress))
  })
}
function light(e: PointerEvent) {
  if (motion.matches || e.pointerType !== 'mouse') return
  const el = scene.value!
  const rect = el.getBoundingClientRect()
  el.style.setProperty('--x', (e.clientX - rect.left) + 'px')
  el.style.setProperty('--y', (e.clientY - rect.top) + 'px')
}
function browse() {
  archive.value?.scrollIntoView({ behavior: motion.matches ? 'instant' : 'smooth' })
}
watch(chart, (next, prev) => {
  if (prev) observer?.unobserve(prev)
  if (next) observer?.observe(next)
}, { flush:'post' })
onMounted(() => {
  motion = matchMedia('(prefers-reduced-motion: reduce)')
  window.addEventListener('scroll', scrollScene, { passive: true })
  scrollScene()
  observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        entry.target.classList.add('visible')
        observer?.unobserve(entry.target)
      }
    }
  }, { rootMargin: '0px 0px -8% 0px' })
  observer.observe(archive.value!.querySelector('.papers')!)
  // 两组数据独立加载，任一接口不可用时仍可检索。
  get<Statistics>('/statistics').then(data => {
    years.value = data.by_year.filter(row => row.count > 0).sort((a,b) => a.year - b.year).slice(-12)
    selected.value = Math.max(0, years.value.length - 1)
  }).catch(() => { years.value = [] })
  get<{ items: Achievement[] }>('/achievements?page=1&page_size=5&sort=newest')
    .then(data => { recent.value = data.items }).catch(() => { recent.value = [] }).finally(() => { pending.value = false })
})
onUnmounted(() => {
  observer?.disconnect()
  window.removeEventListener('scroll', scrollScene)
  cancelAnimationFrame(frame)
})
</script>

<template>
  <div class="gallery" ref="gallery">
    <svg class="thread" aria-hidden="true" fill="none">
      <path v-for="i in 3" :key="i" pathLength="1" stroke-dasharray="1"/>
      <g>
        <circle r="13" fill="var(--paper)" stroke="var(--accent)" />
        <path fill="var(--accent)" d="M0 -12 3 -3 11 0 3 3 0 12 -3 3 -11 0 -3 -3Z"/>
      </g>
    </svg>
  <section ref="scene" class="academy" @pointermove="light">
    <div class="invitation">
      <h1>知源</h1>
      <p>学术成果分享平台</p>
      <form role="search" class="search-form" @submit.prevent="submit">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
          <circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>
        </svg>
        <input v-model="term" maxlength="200" aria-label="检索关键词" placeholder="搜索成果题名或学者姓名">
        <button class="primary">检索</button>
      </form>
      <nav aria-label="按成果类型浏览">
        <RouterLink v-for="(name, key) in typeNames" :key="key"
          :to="{ name: 'search', query: { achievement_type: key } }">{{ name }}</RouterLink>
      </nav>
    </div>
    <div class="art" aria-hidden="true">
      <div class="gate"><img src="../assets/gate.webp" alt="" fetchpriority="high"></div>
      <svg class="dial" viewBox="-300 -300 600 600" fill="none" stroke="currentColor">
        <circle r="278" opacity=".45"/>
        <path v-for="n in 90" :key="n" :transform="'rotate(' + n*4 + ')'" :d="n%5 ? 'M0 -267v5' : 'M0 -275v13'"/>
        <path fill="var(--ink)" d="M0 -296 5 -283 16 -278 5 -274 0 -259 -5 -274 -16 -278 -5 -283Z"/>
        <circle r="278" stroke-width="4" stroke-linecap="round" stroke-dasharray="1 1746" class="orbit"/>
      </svg>
    </div>
    <i class="nib" data-stop></i>
    <img class="quill" src="../assets/quill.webp" alt="">
    <button class="down" @click="browse">
      <svg viewBox="0 0 40 40" width="40" fill="none" stroke="currentColor" aria-hidden="true">
        <circle cx="20" cy="20" r="19" opacity=".55"/><path d="M20 10v20m-7-7 7 7 7-7"/>
      </svg>浏览成果
    </button>
  </section>
  <div class="archive" ref="archive">
    <section v-if="current && timeline.length > 1" class="chronicle">
      <div class="figure geometer" aria-hidden="true">
        <svg class="construction" viewBox="0 0 400 400" fill="none" stroke="currentColor">
          <circle cx="200" cy="200" r="186"/>
          <circle cx="200" cy="200" r="176" stroke-dasharray="1 6"/>
          <path d="M200 14 361 293H39ZM200 386 39 107H361ZM0 200H400M200 0V400"/>
          <circle cx="200" cy="14" r="5" fill="var(--paper)"/>
          <circle cx="361" cy="107" r="4" fill="var(--accent)"/>
        </svg>
        <i data-stop></i>
      </div>
      <div class="years">
      <header><h2>按年浏览</h2><RouterLink to="/overview">数据概览 ↗</RouterLink></header>
      <RouterLink class="reading" :to="{name:'search', query:{year:current.year}}">
        <b>{{ current.year }}</b>年　{{ current.count.toLocaleString('zh-CN') }} 项成果 →
      </RouterLink>
      <div class="chart" ref="chart">
        <svg viewBox="0 0 1000 220" preserveAspectRatio="none" aria-hidden="true">
          <polygon :points="timeline[0]?.x + ',220 ' + points + ' ' + timeline[timeline.length-1]?.x + ',220'" fill="currentColor" opacity=".07"/>
          <polyline :points="points" pathLength="1" fill="none" stroke="currentColor" stroke-width="2"/>
        </svg>
        <RouterLink v-for="(row,i) in timeline" :key="row.year" :class="{chosen:i === selected}"
          :aria-label="row.year+'年，'+row.count+'项成果'" :to="{name:'search',query:{year:row.year}}"
          @mouseenter="selected=i" @focus="selected=i">
          <i :style="{top: row.y / 2.2 + '%'}"></i><span>{{ row.year }}</span>
        </RouterLink>
      </div>
      </div>
    </section>
    <section class="recent">
      <div class="figure reader" aria-hidden="true">
        <svg class="construction" viewBox="0 0 400 400" fill="none" stroke="currentColor">
          <circle cx="200" cy="200" r="186"/>
          <circle cx="200" cy="200" r="174" stroke-dasharray="1 5"/>
          <path d="M14 200 200 14 386 200 200 386Z"/>
          <path v-for="n in 48" :key="n" :transform="'rotate(' + n*7.5 + ' 200 200)'" d="M200 14v18"/>
        </svg>
        <i data-stop></i></div>
      <div class="papers">
      <header><h2>近期成果</h2><RouterLink to="/">浏览全部 →</RouterLink></header>
      <RouterLink v-for="item in recent" :key="item.id" :to="detailLink(item, {})">
        <span>{{ item.year ?? '年份未知' }} · {{ typeNames[item.achievement_type] }}</span>
        <strong>{{ item.title }} <small v-if="item.synthetic">（模拟数据）</small></strong>
        <span aria-hidden="true">↗</span>
      </RouterLink>
      <RouterLink v-if="!pending && !recent.length" to="/">前往成果发现 →</RouterLink>
      </div>
    </section>
  </div>
  <footer class="epilogue">
    <div class="portico" aria-hidden="true"><i data-stop></i><div></div></div>
    <div class="colophon">
      <strong>知源</strong>
      <RouterLink to="/">成果发现</RouterLink>
      <RouterLink to="/overview">数据概览</RouterLink>
      <button @click="returnToSearch">回到检索 ↑</button>
    </div>
  </footer>
  </div>
</template>

<style scoped>
.academy {
  --progress: 0; --size:min(39vw,70svh);
  position: relative; isolation: isolate; overflow: hidden;
  min-height: clamp(620px, calc(100svh - 82px), 66vw);
  display: flex; align-items: center; background: var(--ink); color: var(--paper);
  border-top: 1px solid color-mix(in srgb, var(--line) 22%, transparent);
}
.academy::before {
  content: ''; position: absolute; inset: 0; z-index: -2;
  background: radial-gradient(ellipse at 70% 60%, var(--muted), transparent 62%);
  opacity: .47;
}
.academy::after {
  content: ''; position:absolute; inset:0; pointer-events:none; opacity:0; transition:opacity .55s;
  background: radial-gradient(380px at var(--x) var(--y), var(--paper), transparent);
}
.academy:hover::after { opacity: .075; }
.invitation { width: 40%; margin: 0 0 3vw 7%; z-index:1; }
h1, p, h2 { margin: 0; font-family: 'Songti SC', SimSun, serif; }
h1 { font-size: clamp(84px, 8.4vw, 156px); letter-spacing:.16em; line-height:1.16; margin-left:-.04em; }
p { margin: 1.1vw 0 3vw; font-size:clamp(19px,1.65vw,34px); letter-spacing:.34em; }
.search-form { align-items:center; margin:0; padding-left:18px; color:var(--ink); background:var(--paper); border:1px solid var(--line); }
.search-form .primary { padding:12px 2vw; color:var(--paper); transition:background .25s; }
.search-form:focus-within { outline:1px solid var(--line); outline-offset:5px; }
.search-form input { min-height:40px; font-size:16px; }
.search-form input:focus { outline:none; }
nav { display:flex; margin:14px 0 0 -1.45em; font-size:15px; }
nav a { padding:10px 1.45em; position:relative; }
nav a + a::before { content:''; position:absolute; left:0; top:36%; height:28%; border-left:1px solid var(--line); }
nav a:hover { text-decoration:underline; text-underline-offset:6px; }
.academy :is(a,.down):focus-visible { outline-color:var(--paper); }
.down { position:absolute; bottom:5%; left:7%; display:flex; align-items:center; gap:14px; color:var(--line); background:none; border:0; padding:0; letter-spacing:.18em; }
.down svg { transition:transform .35s; }
.down:hover svg { transform:translateY(5px); }
.art { width:min(39vw, 64svh); position:absolute; left:73%; top:50%; transform:translate(-50%,-46%); aspect-ratio: .83; }
.gate { position:absolute; inset:0; border-radius:50% 50% 0 0 / 41.5% 41.5% 0 0; overflow:hidden; outline:1px solid var(--line); outline-offset:8px; }
.gate img { width:100%; height:100%; object-fit:cover; transform:scale(calc(1 + var(--progress) * .23)); }
.dial { width:120%; position:absolute; left:-10%; top:-8.3%; color:var(--line); clip-path:inset(0 0 50%); }
.quill { position:absolute; right:-3%; bottom:-1%; width:var(--size); pointer-events:none; transform-origin:4.4% 97%; transform:rotate(calc(var(--progress) * 6deg)); filter:saturate(.74); }

header,.papers > a { display:flex; align-items:center; gap:3vw; padding:20px 0; border-bottom:1px solid var(--line); }
header { justify-content:space-between; border-color:var(--accent); }
h2 { font-size:clamp(26px,2.5vw,42px); letter-spacing:.08em; }
header a,.recent span,.recent small { color:var(--accent); font:15px sans-serif; }
.recent span:first-child { min-width:8em; }
.recent strong { flex:1; font:normal 21px/1.5 Georgia,'Songti SC',serif; overflow-wrap:anywhere; }
.papers > a { transition:color .3s; }
.papers > a:hover { color:var(--accent); }
.papers > a span:last-child { transition:transform .3s; }
.papers > a:hover span:last-child { transform:translate(3px,-3px); }
header a:hover,.reading:hover { text-decoration:underline; text-underline-offset:5px; }

.reading { display:inline-block; margin-top:24px; }
.reading b { font:46px Georgia,serif; margin-right:8px; }
.chart { position:relative; display:flex; height:clamp(140px,16vw,225px); margin:16px 0 42px; color:var(--accent); border-bottom:1px solid var(--line); }
.chart svg { position:absolute; width:100%; height:100%; pointer-events:none; }
.chart a { flex:1; position:relative; text-align:center; }
.chart span { position:absolute; top:100%; left:0; width:100%; padding-top:9px; font:16px Georgia,serif; }
.chart i { position:absolute; left:50%; transform:translate(-50%,-50%); width:10px; height:10px; border-radius:50%; background:var(--paper); border:2px solid currentColor; transition:box-shadow .25s; }
.chosen i { background:var(--ink); box-shadow:0 0 0 6px color-mix(in srgb,var(--accent) 18%,transparent); }
.chart .chosen span { font-weight:bold; color:var(--ink); }
@media (prefers-reduced-motion:no-preference) {
  .invitation h1,.invitation p,.papers.visible h2 { animation:focus-in .85s both; }
  .invitation p { animation-delay:.1s; }
  .art { animation:reveal 1.15s cubic-bezier(.2,.7,.2,1) both; }
  .quill { animation:write 1.45s cubic-bezier(.2,.7,.2,1) both; }
  .orbit { animation:trace 14s linear infinite; }
  .chart.visible polyline { stroke-dasharray:1; animation:draw 1.15s cubic-bezier(.3,.1,.25,1); }
  .chart.visible polygon { animation:arrive .8s .25s both; }
  .papers.visible > a { animation:leaf .58s cubic-bezier(.23,.7,.23,1) both; }
  .papers.visible > a:nth-child(3) { animation-delay:.06s; }
  .papers.visible > a:nth-child(4) { animation-delay:.12s; }
  .papers.visible > a:nth-child(5) { animation-delay:.18s; }
  .papers.visible > a:nth-child(6) { animation-delay:.24s; }
}
@keyframes focus-in { from { opacity:0; filter:blur(7px); transform:translateY(15px); } }
@keyframes reveal { from { opacity:0; clip-path:inset(20% -15% 0 round 50% 50% 0 0); } to {clip-path:inset(-15%);} }
@keyframes write { from { translate:20% 12%; opacity:0; } to {translate:0 0;} }
@keyframes trace { from {stroke-dashoffset:-873;} to {stroke-dashoffset:-1746;} }
@keyframes leaf { from { opacity:0; translate:0 12px; } }
@keyframes draw { from {stroke-dashoffset:1;} }
@media (prefers-reduced-motion:reduce) {
  .academy::after { display:none; }
  .quill,.gate img,.down:hover svg { transform:none; }
  .academy *, .archive * { transition:none; }
}
@media (max-width:900px), (max-aspect-ratio:1/1) {
  .academy { display:block; min-height:0; padding:48px 0 0; }
  .invitation { width:min(90%,570px); margin:auto; text-align:center; }
  h1 { font-size:clamp(64px,14vw,92px); text-indent:.16em; }
  p { font-size:17px; margin:12px 0 26px; text-indent:.34em; }
  .search-form { padding-left:10px; }
  .search-form .primary { padding:11px 16px; }
  nav { margin:8px 0 0; justify-content:center; }
  nav a { padding:10px min(4vw,30px); }
  .art { position:relative; left:auto; top:auto; transform:none; width:min(73vw,470px); margin: min(16vw,100px) auto 0; }
  .academy { --size:min(67vw,430px); }
  .down { display:none; }
}
@media (max-width:650px) {

  .papers > a { display:grid; grid-template-columns:1fr auto; }
  .recent span:first-child { grid-column:1/-1; }
  .recent strong { font-size:18px; }
  .chart span { font-size:clamp(10px,3.1vw,13px); }
  .chart a:nth-of-type(even) span { padding-top:29px; }
  .reading b { font-size:36px; }
}
.gallery { position:relative; overflow:clip; isolation:isolate; }
.thread { position:absolute; inset:0; width:100%; height:100%; pointer-events:none; z-index:2; }
.thread > path { stroke:var(--accent); stroke-opacity:.72; stroke-width:1.2; stroke-dashoffset:1; }

.thread g { animation:arrive .4s 1.3s both; }
@keyframes arrive { from {opacity:0} }
[data-stop] { position:absolute; width:0; height:0; }
.nib { right:calc(var(--size) * .956 - 3%); bottom:calc(var(--size) * .02 - 1%); }
/* 首屏画布和衣袖沿同一道浅弧线收边。 */
.archive { position:relative; background:radial-gradient(ellipse 64% 35% at 0% 34%,var(--line),transparent 96%),radial-gradient(ellipse 65% 36% at 100% 70%,var(--line),transparent 82%),var(--paper); }
.academy { clip-path:ellipse(172% 100% at 50% 0); }
.gallery { background:var(--paper); }
.academy::before { mask-image:linear-gradient(black 60%,transparent); }
.chronicle,.recent { position:relative; }

.chronicle,.recent { display:flex; align-items:center; justify-content:space-between; }
.chronicle { padding:7vw 7% 0 0; }
.recent { padding:4vw 0 0 7%; }
.figure { position:relative; flex:none; width:37%; aspect-ratio:3/4; align-self:flex-end; }
.construction { position:absolute; width:104%; top:0; opacity:.42; color:var(--accent); }
.geometer .construction { left:-16%; }
.reader { order:1; }
.reader .construction { right:-19%; }
.figure::after { content:''; position:absolute; inset:0; background:url('../assets/scholars.webp') left bottom / 200% 100% no-repeat; mask-image:radial-gradient(ellipse 134% 84% at 0 15%,black 99.7%,transparent 100%); }
.reader::after { background-position:right bottom; mask-image:radial-gradient(ellipse 134% 84% at 100% 15%,black 99.7%,transparent 100%); }
.geometer i { top:74.6%; left:92.5%; }
.reader i { top:65%; left:25%; }
.years,.papers { position:relative; width:57%; z-index:3; }
.years { margin:0 0 8vw; }
.papers { margin:0 0 6vw; }
.papers > a { gap:1.6vw; padding:18px 0; }
.papers span:first-child { min-width:6.4em; }
.papers strong { font-size:clamp(17px,1.38vw,23px); }
.epilogue { position:relative; display:block; max-width:none; padding:clamp(66px,7vw,124px) 0 0; background:var(--ink); color:var(--paper); border:0; font-size:16px; }
.epilogue::before { content:''; position:absolute; inset:-1px 0 0; background:var(--paper); clip-path:ellipse(76% 34% at 50% 0); }
.portico { position:relative; width:86%; margin:auto; height:36vw; border-radius:50% 50% 0 0 / 90% 90% 0 0; outline:1px solid var(--accent); outline-offset:12px; }
.portico::before { content:''; position:absolute; inset:-7px; border:1px solid var(--line); border-radius:inherit; }
.portico i { top:-13px; left:50%; }
.portico div { width:100%; height:100%; border-radius:inherit; overflow:hidden; }
.portico div::before { content:''; display:block; height:100%; background:url('../assets/gate.webp') center 68% / cover; transform:scale(calc(1.15 - var(--arrival,1) * .15)); }
.colophon { display:flex; align-items:center; gap:3vw; position:relative; background:var(--ink); padding:34px 7%; border-top:1px solid var(--line); }
.colophon strong { font:700 34px 'Songti SC',serif; letter-spacing:.18em; margin-right:auto; }
.colophon button { border:1px solid var(--line); padding:10px 22px; background:transparent; color:inherit; }
.colophon button:hover { background:var(--paper); color:var(--ink); }
.colophon a:hover { text-decoration:underline; text-underline-offset:6px; }
.colophon :focus-visible { outline-color:var(--line); }
@media (max-width:1050px) {
  .papers > a { display:grid; grid-template-columns:1fr auto; gap:6px; }
  .papers span:first-child { grid-column:1/-1; }
  .chart span { font-size:13px; }
}
@media (max-width:760px) {
  .chronicle,.recent { display:block; padding:0; }


  .reader { margin-left:auto; }

  .years,.papers { margin:auto; width:82%; padding-bottom:65px; }
  .figure { width:54%; }

  .reader::after { background-position:right bottom; }

  .years { padding-top:0; }
  .chronicle { padding-top:40px; }
  .recent { padding-top:30px; }
  .chart span { font-size:clamp(10px,3.1vw,13px); }
  .colophon { font-size:14px; flex-wrap:wrap; gap:18px; padding:24px 7%; }
  .colophon strong { font-size:26px; }
  .colophon button { width:100%; }
  .portico { height:60vw; border-radius:50% 50% 0 0 / 72% 72% 0 0; }
}
@media (prefers-reduced-motion:reduce) {
  .thread g { animation:none; }
}
@supports (animation-timeline:view()) {
  @media (prefers-reduced-motion:no-preference) {
    .figure { view-timeline:--portrait; }
    .figure::after,.construction {
      animation:turn-page linear both;
      animation-timeline:--portrait;
      animation-range:entry 0% entry 85%;
    }
    .construction { animation-name:engrave; animation-range:entry 0% cover 70%; }
    .geometer { --shift:-6%; }
    .reader { --shift:6%; }
  }
}
@keyframes turn-page { from { translate:var(--shift) 0; opacity:.25; } to { translate:0 0; opacity:1; } }
@keyframes engrave { from { rotate:-16deg; opacity:0; } to { rotate:0deg; opacity:.42; } }
</style>
