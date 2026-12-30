<script setup lang="ts">
import { computed, ref, watch, onMounted, onUnmounted } from 'vue'
import type { Graph, Mode } from '../relations'

const props=defineProps<{graph:Graph; mode:Mode; selected:string}>()
const emit=defineEmits<{select:[id:string]}>()
const svg=ref<SVGSVGElement>()
const width=ref(0),height=ref(0)
const scale=ref(1),x=ref(0),y=ref(0),hover=ref('')
const focus=computed(()=>hover.value||props.selected)
const links=computed(()=>props.graph.edges)
const neighbors=computed(()=>{
  const map=new Map(props.graph.nodes.map(n=>[n.id,new Set([n.id])]))
  for(const {a,b} of links.value){
    map.get(a)!.add(b)
    map.get(b)!.add(a)
  }
  return map
})
const visible=computed(()=>neighbors.value.get(focus.value) ?? new Set<string>())
const points=computed(()=>{
  const w=width.value,h=height.value
  // 等待容器实测尺寸，避免先按假定宽度计算一遍布局。
  if(!w || !h)return []
  const nodes=props.graph.nodes.map((n,i)=>{
    const total=neighbors.value.get(n.id)!.size-1
    const angle=i*2.39996
    const r=i===0?0:Math.sqrt((i+3)/(props.graph.nodes.length+2))
    const dx=Math.cos(angle)*r*(w*.46-28),dy=Math.sin(angle)*r*(h*.46-32)
    return {...n,i,dx,dy,x:w/2+dx,y:h/2+dy,size:i?Math.min(18,8+Math.sqrt(total)*2.6):23}
  })
  // 起点居中，关联节点相互吸引。按标签宽度留出碰撞间距，避免随机重排。
  const map=new Map(nodes.map(n=>[n.id,n]))
  const springs=links.value.map(link=>({
    a:map.get(link.a)!,b:map.get(link.b)!,f:.005*Math.min(1,link.weight*1.5)
  })).filter(({a,b})=>a.i && b.i)
  const movable=nodes.slice(1)
  const gap=w<480?91:Math.min(w/5,155)
  for(let step=0;step<100;step++){
    for(const {a,b,f} of springs) {
      const dx=(a.x-b.x)*f,dy=(a.y-b.y)*f
      a.x-=dx;a.y-=dy;b.x+=dx;b.y+=dy
    }
    for(const a of movable) {
      a.x+=(w/2+a.dx-a.x)*.035
      a.y+=(h/2+a.dy-a.y)*.035
      for(const b of nodes) {
        if(a===b)continue
        const dx=a.x-b.x,dy=a.y-b.y
        const limit=gap+(b.i?0:24)
        if(Math.abs(dx)>=limit || Math.abs(dy*1.45)>=limit)continue
        const d=Math.hypot(dx,dy*1.45)||1
        if(d<limit){
          const force=(limit-d)/d*.33
          a.x+=dx*force;a.y+=dy*force
        }
      }
      a.x=Math.max(w<480?42:71,Math.min(w-(w<480?42:71),a.x))
      a.y=Math.max(32,Math.min(h-54,a.y))
    }
  }
  return nodes
})
const edges=computed(()=>{
  const lookup=new Map(points.value.map(n=>[n.id,n]))
  return links.value.map(e=>({a:lookup.get(e.a)!,b:lookup.get(e.b)!,weight:e.weight}))
})
const years=computed(()=>points.value.flatMap(n=>n.year?[n.year]:[]))
const minYear=computed(()=>Math.min(...years.value)),maxYear=computed(()=>Math.max(...years.value))
function tone(year:number|null|undefined) {
  if(!year)return 'var(--muted)'
  const ratio=(year-minYear.value)/Math.max(1,maxYear.value-minYear.value)
  return 'color-mix(in srgb,var(--ink) '+(ratio*95)+'%,var(--line))'
}
function short(name:string) {
  const max=width.value<480?9:width.value<650?13:18
  return name.length>max?name.slice(0,max-1)+'…':name
}
// 先放置当前节点的标签，再为其余节点尝试上下两个位置，避免覆盖相邻圆点。
const labels = computed(() => {
  const offsets = new Map<string, {x:number; y:number}>()
  const placed: {x:number; y:number; half:number}[] = []
  const font = width.value < 480 ? 12 : 14
  const nodes = points.value
  for (const n of [...nodes].sort((a,b) => Number(b.id===focus.value)-Number(a.id===focus.value))) {
    const half = short(n.label || n.name).length * font / 2 + 4
    const cx = Math.max(half, Math.min(width.value - half, n.x))
    for (const offset of [n.size + 19, -n.size - 12]) {
      const cy = n.y + offset - 5
      if (cy < 11 || cy > height.value-11) continue
      if (nodes.some(p => p !== n && Math.abs(p.y-cy)<p.size+12 && Math.abs(p.x-cx)<p.size+half)) continue
      if (placed.some(p => Math.abs(p.y-cy)<font+7 && Math.abs(p.x-cx)<p.half+half)) continue
      offsets.set(n.id, {x:cx-n.x,y:offset})
      placed.push({x:cx,y:cy,half})
      break
    }
  }
  return offsets
})
function reset(){scale.value=1;x.value=y.value=0}
function zoom(z:number){scale.value=Math.max(1,Math.min(3,scale.value+z));if(scale.value===1)reset()}
let start:{x:number;y:number;id:number}|undefined
function down(e:PointerEvent){
  if(e.button!==0||scale.value===1||(e.target as Element).closest('[role=button]'))return
  start={x:e.clientX-x.value,y:e.clientY-y.value,id:e.pointerId}
  svg.value?.setPointerCapture(e.pointerId)
}
function move(e:PointerEvent){
  if(!start||start.id!==e.pointerId)return
  const clamp=(value:number,range:number)=>Math.min(range,Math.max(-range,value))
  x.value=clamp(e.clientX-start.x,width.value*(scale.value-1)/2)
  y.value=clamp(e.clientY-start.y,height.value*(scale.value-1)/2)
}
function focusNode(index:number) {
  const node = points.value[index]
  if (!node) return
  hover.value = node.id
  if (scale.value === 1) return
  // 放大时移动视窗，保证键盘焦点不会落在画布外。
  const offset = (pos:number, extent:number) => {
    const range = extent * (scale.value - 1) / 2
    return Math.max(-range, Math.min(range, (extent / 2 - pos) * scale.value))
  }
  x.value = offset(node.x, width.value)
  y.value = offset(node.y, height.value)
}
function navigate(event:KeyboardEvent, index:number) {
  if (!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key)) return
  event.preventDefault()
  const nodes = svg.value?.querySelectorAll<SVGGElement>('g[role=button]')
  if (!nodes?.length) return
  const delta = ['ArrowLeft','ArrowUp'].includes(event.key) ? -1 : 1
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? nodes.length-1 : (index + delta + nodes.length) % nodes.length
  nodes[next]?.focus({preventScroll:true})
}
let observer:ResizeObserver
onMounted(()=>{
  observer=new ResizeObserver(([entry])=>{
    if(!entry)return
    width.value=entry.contentRect.width
    height.value=entry.contentRect.height
    reset()
  })
  observer.observe(svg.value!)
})
onUnmounted(()=>observer.disconnect())
watch(()=>props.graph,()=>{hover.value='';reset()})
</script>

<template>
  <div class="stage">
    <svg ref="svg" :viewBox="width && height ? '0 0 '+width+' '+height : undefined" :class="{zoomed:scale>1}" aria-label="可交互的学术关系图"
      @pointerdown="down" @pointermove="move" @lostpointercapture="start=undefined" @pointerup="start=undefined">
      <g v-if="points.length" :transform="'translate('+(width/2+x)+' '+(height/2+y)+') scale('+scale+') translate('+(-width/2)+' '+(-height/2)+')'">
        <line v-for="e in edges" :key="e.a.id+'-'+e.b.id" :x1="e.a.x" :y1="e.a.y" :x2="e.b.x" :y2="e.b.y"
          :class="{near:focus===e.a.id||focus===e.b.id}" :stroke-width=".75+Math.min(2.6,e.weight*(mode==='paper'?2:.4))"/>
        <g v-for="n in points" :key="n.id" role="button" :tabindex="n.id===selected ? 0 : -1" @keydown="navigate($event,n.i)" :aria-label="n.name" :aria-pressed="n.id===selected"
          :class="{dim:!visible.has(n.id)}" :transform="'translate('+n.x+' '+n.y+')'" @click="emit('select',n.id)"
          @keydown.enter.prevent="emit('select',n.id)" @keydown.space.prevent="emit('select',n.id)"
          @mouseenter="hover=n.id" @mouseleave="hover=''" @focus="focusNode(n.i)" @blur="hover=''">
          <title>{{ n.name }}</title>
          <rect x="-21" y="-21" width="42" :height="n.size+46" fill="transparent"/>
          <circle v-if="n.id===focus || n.id===selected" :r="n.size+5" fill="none" stroke="var(--accent)"/>
          <circle :r="n.size" :fill="n.i===0?'var(--accent)':tone(n.year)" stroke="var(--ink)" stroke-width=".8"/>
          <path v-if="!n.i" d="M0 -15 3 -3 14 0 3 3 0 15 -3 3 -14 0 -3 -3Z" fill="var(--paper)"/>
          <text v-else-if="mode!=='paper'" y="4" class="number">{{ n.works.length }}</text>
          <text v-if="labels.has(n.id)" class="label" :x="labels.get(n.id)?.x" :y="labels.get(n.id)?.y">{{ short(n.label || n.name) }}</text>
        </g>
      </g>
    </svg>
    <div class="under">
      <div v-if="mode==='paper'" class="scale"><template v-if="years.length">{{ minYear }} <template v-if="maxYear!==minYear"><i/> {{ maxYear }}</template></template></div>
      <span v-else>{{ mode==='institution'?'数字为重合论文数':'数字为与起点合著的篇数' }}</span>
      <div class="tools">
        <button aria-label="缩小图谱" @click="zoom(-.5)" :disabled="scale===1">−</button>
        <button aria-label="重置图谱" @click="reset">{{ Math.round(scale*100) }}%</button>
        <button aria-label="放大图谱" @click="zoom(.5)" :disabled="scale===3">＋</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stage { background:radial-gradient(circle at 1px 1px,color-mix(in srgb,var(--accent) 16%,transparent) .8px,transparent 1px) 0 0/21px 21px; }
svg { display:block; width:100%; height:clamp(450px,58vh,680px); user-select:none; }
.zoomed { cursor:grab; touch-action:none; }
line { stroke:var(--muted); opacity:.22; transition:opacity .2s; }
line.near { stroke:var(--accent); opacity:.64; }
g[role] { cursor:pointer; transition:opacity .2s; }
g[role]:focus-visible { outline:2px solid var(--accent); }
.dim { opacity:.35; }
text { text-anchor:middle; font:14px Georgia,'Songti SC',serif; fill:var(--ink); }
.label { pointer-events:none; stroke:var(--paper); stroke-width:5px; paint-order:stroke; stroke-linejoin:round; }
.number { fill:var(--paper); font:bold 13px Georgia,serif; }
.under,.tools,.scale { display:flex; align-items:center; }
.under { font-size:13px; color:var(--muted); justify-content:space-between; padding:10px 15px; gap:6px; background:var(--paper); border-top:1px solid var(--line); }
.scale {gap:10px}
.scale i { width:76px; height:7px; background:linear-gradient(to right,var(--line),var(--ink)); }
.tools { border:1px solid var(--line); }
button { background:var(--paper); border:0; color:var(--ink); padding:6px 10px; min-width:44px; min-height:44px; }
button:hover {background:var(--line)}
@media(max-width:540px){.label {font-size:12px} .under {padding:8px} .scale i{width:22px} .scale{gap:4px} svg{height:clamp(340px,53svh,510px)}}
@media(prefers-reduced-motion:reduce){line,g[role]{transition:none}}
</style>
