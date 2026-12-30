<script setup lang="ts">
import { computed, onUnmounted, ref, watch, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { get, paperFile, ApiError, type Detail, type FullText } from '../api'
import { publicUrl } from '../research'
import type { PDFDocumentProxy, RenderTask, TextLayer } from 'pdfjs-dist'

type Block = ['heading' | 'text', string]
const route = useRoute()
const id = computed(() => String(route.params.id))
const html = computed(() => route.query.format === 'html')
const back = computed(() => {
  const {format,...query} = route.query
  return {name:'detail', params:{id:id.value}, query}
})
const root = ref<HTMLElement>(), surface = ref<HTMLDivElement>(), canvas = ref<HTMLCanvasElement>()
const detail = ref<Detail>(), links = ref<FullText>()
const fontSize = ref(18)
const chapters = computed(() => blocks.value.flatMap(([kind, text], index) =>
  kind === 'heading' ? [{ index, text }] : []))
function jumpToChapter(event: Event) {
  const picker = event.target as HTMLSelectElement
  const heading = document.getElementById('chapter-' + picker.value)
  heading?.focus({ preventScroll: true })
  heading?.scrollIntoView({ block: 'start' })
  picker.value = ''
}
const file = ref(''), blocks = ref<Block[]>([]), note = ref(''), error = ref('')
const page = ref(1), count = ref(0), zoom = ref(100), busy = ref(false)
const keyword = ref(''), match = ref(''), searching = ref(false), expanded = ref(false)
const textHost = ref<HTMLDivElement>(), textNotice = ref('')
let textTask: TextLayer | undefined
let doc: PDFDocumentProxy | undefined, task: RenderTask | undefined
let generation = 0, rendering = 0, controller = new AbortController()
const path = computed(() => '/achievements/' + id.value + '/fulltext')
const memory = computed(() => 'aasp:pdf:' + id.value + ':' + detail.value?.version)
function cleanup() {
  ++generation
  ++rendering
  textTask?.cancel()
  textNotice.value = ''
  controller.abort()
  task?.cancel()
  void doc?.destroy()
  doc = undefined
  if (file.value) URL.revokeObjectURL(file.value)
  file.value = ''
}
onUnmounted(cleanup)

async function render() {
  if (!doc || !canvas.value || !surface.value || html.value) return
  const run = ++rendering
  task?.cancel()
  textTask?.cancel()
  textHost.value?.replaceChildren()
  textNotice.value = ''
  try {
    const sheet = await doc.getPage(page.value)
    if (run !== rendering) return
    const fit = Math.max(240, Math.min(surface.value.clientWidth - 24, 950))
    const base = sheet.getViewport({ scale:1 })
    const width = fit * zoom.value / 100
    const scale = Math.min(width / base.width * Math.min(devicePixelRatio,2), 4500 / Math.max(base.width,base.height))
    const viewport = sheet.getViewport({ scale })
    const el = canvas.value
    el.width = Math.ceil(viewport.width)
    el.height = Math.ceil(viewport.height)
    el.style.width = width + 'px'
    el.style.height = width * base.height / base.width + 'px'
    task = sheet.render({canvas:el,viewport})
    await task.promise
    if (run !== rendering) return
    surface.value.scrollTo(0,0)
    // 文字坐标跟随 CSS 尺寸，不能套用高分屏画布的像素倍率。
    try {
      const { TextLayer } = await import('pdfjs-dist')
      if (run !== rendering || !textHost.value) return
      const layer = document.createElement('div')
      const view = sheet.getViewport({ scale:width / base.width })
      layer.style.setProperty('--total-scale-factor', String(view.scale * view.userUnit))
      layer.className = 'pdf-text'
      textHost.value.replaceChildren(layer)
      textTask = new TextLayer({ container:layer, viewport:view, textContentSource:sheet.streamTextContent() })
      await textTask.render()
      if (run !== rendering) return
      if (!layer.textContent?.trim()) textNotice.value = '本页没有可提取文字，可能为扫描页。'
    } catch {
      if (run !== rendering) return
      textHost.value?.replaceChildren()
      textNotice.value = '文字层加载失败，仍可查看原页或切换至 HTML 全文。'
    }
    try { localStorage.setItem(memory.value,String(page.value)) } catch { /* 不支持本地存储时仍可阅读 */ }
  } catch {
    if (run === rendering) error.value = '此页无法渲染，可下载 PDF 查看。'
  }
}
function turn(n:number) {
  if (Number.isInteger(n) && n >= 1 && n <= count.value) page.value = n
}
const expandButton = ref<HTMLButtonElement>()
watch(expanded, (open, _, onCleanup) => {
  nextTick(() => expandButton.value?.focus())
  if (!open) return
  // 全屏只遮住页面，不卸载阅读器，保留页码、选择和滚动位置。
  const background: HTMLElement[] = []
  let current: HTMLElement | null = root.value || null
  while (current?.parentElement && current.id !== 'app' && current !== document.body) {
    for (const child of current.parentElement.children) {
      if (child !== current && child instanceof HTMLElement && !child.inert) {
        child.inert = true
        background.push(child)
      }
    }
    current = current.parentElement
  }
  onCleanup(() => { for (const child of background) child.inert = false })
})
watch(surface, (element, _, onCleanup) => {
  if (!element) return
  let width = element.clientWidth
  let timer: ReturnType<typeof setTimeout>
  const observer = new ResizeObserver(() => {
    if (width === element.clientWidth) return
    width = element.clientWidth
    clearTimeout(timer)
    timer = setTimeout(render, 120)
  })
  observer.observe(element)
  onCleanup(() => { observer.disconnect(); clearTimeout(timer) })
})
watch([page,zoom,expanded],render,{flush:'post'})
async function pageText(pdf:PDFDocumentProxy, n:number) {
  const content = await (await pdf.getPage(n)).getTextContent()
  return content.items.map(x => 'str' in x ? x.str + (x.hasEOL ? '\n' : '') : '').join(' ')
}
async function find() {
  if (!doc || !keyword.value.trim() || searching.value) return
  const current = generation
  const pdf = doc, q = keyword.value.trim().toLowerCase()
  searching.value = true
  match.value = ''
  try {
    for (let i=0;i<pdf.numPages;i++) {
      const n = (page.value - 1 + i + (lastHit === page.value ? 1 : 0)) % pdf.numPages + 1
      const line = (await pageText(pdf,n)).replace(/\s+/g,' ')
      if (current !== generation) return
      const pos = line.toLowerCase().indexOf(q)
      if (pos >= 0) {
        match.value = '第 ' + n + ' 页 · …' + line.slice(Math.max(pos-28,0),pos+q.length+40) + '…'
        lastHit = n
        turn(n)
        return
      }
    }
    match.value = '未找到匹配文字，扫描件可能无法搜索。'
  } catch { if (current === generation) match.value = '暂时无法搜索此文件' }
  finally { if (current === generation) searching.value = false }
}
let lastHit = 0
watch(keyword,()=>{ lastHit = 0; match.value = '' })

async function load() {
  cleanup()
  const current = generation
  controller = new AbortController()
  const signal = controller.signal
  detail.value = links.value = undefined
  count.value = 0
  blocks.value = []
  busy.value = true
  searching.value = false
  error.value = note.value = match.value = keyword.value = ''
  zoom.value = 100
  try {
    if (!/^[1-9]\d{0,19}$/.test(id.value)) throw new Error()
    const [data, info] = await Promise.all([get<Detail>('/achievements/'+id.value),get<FullText>(path.value)])
    if (signal.aborted) return
    detail.value = data
    links.value = info
    if (html.value && info.html?.startsWith('https://europepmc.org/articles/')) {
      try {
        const article = await get<{sections:Block[]}>(path.value+'/article')
        if (signal.aborted) return
        blocks.value = article.sections
        note.value = 'Europe PMC · HTML 阅读版，图表、公式和版式请参阅原文。'
        return
      } catch (e) { if (signal.aborted || !info.pdf) throw e }
    }
    if (!info.pdf) throw new ApiError('暂无可在站内阅读的开放版本。',404)
    const [pdfjs, worker, blob] = await Promise.all([
      import('pdfjs-dist'),import('pdfjs-dist/build/pdf.worker.min.mjs?worker&url'),paperFile(path.value,signal),
    ])
    if (signal.aborted) return
    pdfjs.GlobalWorkerOptions.workerSrc = worker.default
    file.value = URL.createObjectURL(blob)
    const loading = pdfjs.getDocument({data:new Uint8Array(await blob.arrayBuffer()),isEvalSupported:false,maxImageSize:16000000})
    const pdf = await loading.promise
    if (current !== generation) { await pdf.destroy(); return }
    doc = pdf
    count.value = pdf.numPages
    if (html.value) {
      note.value = 'HTML 文字版 · 从 PDF 逐页提取，图表和排版请查看原版。'
      let readable = false
      for (let n=1;n<=pdf.numPages;n++) {
        const text = (await pageText(pdf,n)).trim()
        if (signal.aborted) return
        if (text) readable = true
        blocks.value.push(['heading','第 ' + n + ' 页'],['text',text || '本页无可提取文字。'])
      }
      if (!readable) error.value = '文件可能是扫描件，请切换到 PDF 阅读。'
    } else {
      page.value = 1
      try { turn(Number(localStorage.getItem(memory.value))) } catch { /* 隐私模式 */ }
      await nextTick()
      await render()
    }
  } catch (e) {
    if (!signal.aborted) error.value = e instanceof ApiError ? e.message : '暂时无法读取全文，请重试或前往来源网站。'
  } finally { if (current === generation) busy.value = false }
}
watch([id,html],load,{immediate:true})
</script>

<template>
  <section class="reader" :class="{expanded}" ref="root" @keydown.esc="expanded=false">
    <nav aria-label="论文阅读">
      <RouterLink :to="back">← 返回论文</RouterLink>
      <RouterLink v-if="links?.pdf" :to="{query:{...route.query,format:html?'pdf':'html'}}">{{ html ? '阅读 PDF' : 'HTML 全文' }}</RouterLink>
      <a v-if="file" :href="file" :download="'AASP-'+id+'.pdf'">下载 PDF</a>
      <a v-else-if="links?.pdf" :href="'/api'+path+'/pdf'" download>下载 PDF</a>
      <a v-if="links && publicUrl(links.html || links.source)" :href="publicUrl(links.html || links.source)" target="_blank" rel="noopener noreferrer">查看原文 ↗</a>
      <button ref="expandButton" :aria-pressed="expanded" @click="expanded=!expanded">{{ expanded ? '退出全屏' : '全屏阅读' }}</button>
    </nav>
    <header v-if="detail">
      <h1>{{ detail.title }}</h1>
      <small>{{ detail.authors.map(a=>a.name).slice(0,6).join(' · ') }} {{ detail.year }} {{ links?.license?.toUpperCase() }}</small>
    </header>
    <p v-if="error" class="reader-error" role="alert">{{ error }} <button @click="load">重试</button></p>
    <p v-if="busy" role="status">正在读取开放全文…</p>
    <template v-if="!html && count">
      <div class="tools" role="group" aria-label="PDF 翻页、缩放与查找">
        <button :disabled="page===1" @click="turn(page-1)">上一页</button>
        <input aria-label="页码" type="number" min="1" :max="count" :value="page"
          @change="turn(Number(($event.target as HTMLInputElement).value)); ($event.target as HTMLInputElement).value=String(page)">
        / {{ count }}
        <button :disabled="page===count" @click="turn(page+1)">下一页</button>
        <button aria-label="缩小" :disabled="zoom<=50" @click="zoom-=25">−</button>
        <button @click="zoom=100">{{ zoom }}%</button>
        <button aria-label="放大" :disabled="zoom>=250" @click="zoom+=25">＋</button>
        <form @submit.prevent="find"><input type="search" aria-label="在论文中查找" placeholder="查找正文" v-model="keyword" :disabled="searching"><button :disabled="searching">{{ searching?'查找中…':'查找下一页' }}</button></form>
      </div>
      <span class="sr-only" role="status">第 {{ page }} 页，共 {{ count }} 页，缩放 {{ zoom }}%</span>
      <small role="status" v-if="match">{{ match }}</small>
      <div class="sheet" ref="surface" tabindex="0" role="region" aria-label="PDF 页面，可用方向键滚动"><div class="pdf-page">
          <canvas ref="canvas" aria-hidden="true"></canvas>
          <div ref="textHost" role="group" :aria-label="'PDF 第 '+page+' 页正文'"></div>
        </div>
        <p v-if="textNotice" role="status">{{ textNotice }}</p>
      </div>
    </template>
    <div v-if="html && blocks.length" class="reading-tools" role="group" aria-label="正文排版">
      <select v-if="chapters.length" aria-label="跳至章节" @change="jumpToChapter">
        <option value="">章节目录</option>
        <option v-for="c in chapters" :key="c.index" :value="c.index">{{ c.text }}</option>
      </select>
      <button :disabled="fontSize <= 16" aria-label="缩小字号" @click="fontSize -= 2">小</button>
      <output aria-label="正文字号">{{ fontSize }} px</output>
      <button :disabled="fontSize >= 26" aria-label="放大字号" @click="fontSize += 2">大</button>
    </div>
    <article v-if="html && blocks.length" :style="{ '--body-size': fontSize + 'px' }">
      <small>{{ note }}</small>
      <template v-for="([kind,value],i) in blocks" :key="i">
        <h2 v-if="kind==='heading'" :id="'chapter-' + i" tabindex="-1">{{ value }}</h2>
        <p v-else>{{ value }}</p>
      </template>
    </article>
  </section>
</template>

<style scoped>
.reader { overflow-wrap:anywhere; }
.expanded { position:fixed; inset:0; z-index:1000; overflow:auto; background:var(--paper); padding:10px 3vw; }
nav,.tools,form { display:flex; align-items:center; flex-wrap:wrap; gap:8px; }
nav { color:var(--accent); gap:12px 22px; font-weight:600; }
nav a:first-child { margin-right:auto; }
button,input { background:#fffcf5; border:1px solid var(--line); padding:6px 10px; border-radius:4px; color:var(--ink); }
header { padding:16px 0; }
h1 { font:600 clamp(19px,2vw,26px)/1.3 Georgia,serif; margin:0 0 6px; }
small { color:var(--muted); }
.tools { font-size:14px; padding:10px; background:var(--ink); color:white; }
input[type=number] { width:70px; }
input[type=search] { width:145px; }
form { margin-left:auto; }
.sheet { height:76vh; overflow:auto; padding:12px; background:#d8d7cf; }
.pdf-page { position:relative; width:max-content; margin:auto; }
.pdf-page :deep(.pdf-text) { position:absolute; inset:0; overflow:clip; line-height:1; text-align:initial; transform-origin:0 0; text-size-adjust:none; forced-color-adjust:none; --min-font-size:1; }
.pdf-page :deep(.pdf-text :is(span,br)) { position:absolute; color:transparent; white-space:pre; cursor:text; transform-origin:0 0;
  font-size:calc(var(--total-scale-factor) * var(--min-font-size) * var(--font-height,0px));
  transform:rotate(var(--rotate,0deg)) scaleX(var(--scale-x,1)) scale(calc(1 / var(--min-font-size))); }
.pdf-page :deep(.pdf-text .markedContent) { display:contents; }
.pdf-page :deep(.pdf-text span::selection) { background:rgb(25 104 149 / 32%); color:transparent; }
canvas { display:block; max-width:none; box-shadow:0 2px 10px #0002; }
article { max-width:820px; margin:auto; padding:clamp(16px,4vw,48px); background:#fffdf8; }
.reading-tools {
  position:sticky; top:0; z-index:2; display:flex; align-items:center; gap:8px;
  background:var(--paper); border-bottom:1px solid var(--line); padding:4px 0;
}
.reading-tools select { margin-right:auto; min-width:0; max-width:60%; height:40px; color:var(--ink); background:var(--surface); border:1px solid var(--control-edge); }
.reading-tools button { min-width:40px; min-height:40px; }
.reading-tools output { white-space:nowrap; font-variant-numeric:tabular-nums; }
.reader article h2 { scroll-margin-top:64px; overflow-wrap:anywhere; }
article p { font:var(--body-size)/1.8 Georgia,serif; white-space:pre-line; }
.expanded header { display:none; }
.expanded .sheet { height:calc(100dvh - 140px); }
@media(max-width:600px){nav,.tools {font-size:13px;} form {margin-left:0;} button,input {padding:5px 7px;} }
.reader-error { padding:18px; background:var(--surface); border-inline-start:3px solid var(--error); color:var(--error); }
.reader-error button { margin-inline-start:8px; }
.reader nav a { display:inline-flex; align-items:center; min-height:44px; }
.reader article { max-width:74ch; }
.reader article p { overflow-wrap:anywhere; }
@media(max-width:600px) {
  .reader :is(button,input,select), .reader nav a { min-height:44px; }
  .reader nav a { display:inline-flex; align-items:center; }
  .tools form { width:100%; }
  .tools input[type=search] { min-width:0; flex:1; }
}
</style>
