import { onMounted, onUnmounted, type Ref } from 'vue'

// 轨迹锚定在画中的笔尖、圆规、书脊和拱顶，随标题换行和数据加载重新排布。
export function useGallery(root: Ref<HTMLElement | undefined>) {
  let resize: ResizeObserver
  let motion: MediaQueryList
  let frame = 0
  let stops: { x: number; y: number }[] = []
  let lengths: number[] = []
  let paths: SVGPathElement[] = []
  let star: SVGGElement
  let end = 0
  let position = 0
  let previous = 0

  function measure() {
    const el = root.value!
    const box = el.getBoundingClientRect()
    stops = Array.from(el.querySelectorAll<HTMLElement>('[data-stop]'), node => {
      const point = node.getBoundingClientRect()
      return { x: point.left - box.left, y: point.top - box.top }
    })
    end = Math.floor(box.height + box.top + window.scrollY - innerHeight)
    const narrow = box.width <= 760
    // 版块可有自己的定位容器，所有控制点均换算到 SVG 的局部坐标。
    const mid = el.querySelector<HTMLElement>('.recent')!.getBoundingClientRect().top - box.top
    const bottom = el.querySelector<HTMLElement>('footer')!.getBoundingClientRect().top - box.top
    lengths = paths.map((path, i) => {
      const a = stops[i], b = stops[i + 1]
      if (!a || !b) {
        path.removeAttribute('d')
        return 0
      }
      const w = box.width
      const rim = w * .043
      let curve: string
      if (i === 0 && stops.length === 4) {
        const seam = el.querySelector<HTMLElement>('.academy')!.offsetHeight
        curve = narrow
          ? `C ${a.x} ${seam + 35} ${b.x} ${seam} ${b.x} ${b.y - 10} L`
          : `C ${a.x - w * .06} ${seam + 100} ${b.x} ${seam - 50}`
      } else if (i === 0) {
        curve = `C ${a.x} ${mid + 80} ${b.x} ${mid + 40}`
      } else if (i !== stops.length - 2) {
        curve = narrow
          ? `C ${a.x} ${a.y + 90} ${rim} ${a.y + 20} ${rim} ${a.y + 110}
             V ${mid - 50} C ${rim} ${mid + 65} ${b.x} ${mid - 55}`
          : `C ${a.x} ${mid + 95} ${b.x} ${mid - 95}`
      } else {
        curve = narrow
          ? `C ${a.x} ${a.y + 70} ${w-rim} ${a.y + 20} ${w-rim} ${a.y + 90}
             V ${bottom - 55} C ${w-rim} ${bottom + 48} ${b.x} ${bottom - 12}`
          : `C ${a.x} ${bottom + 60} ${b.x} ${bottom - 80}`
      }
      path.setAttribute('d', `M ${a.x} ${a.y} ${curve} ${b.x} ${b.y}`)
      return path.getTotalLength()
    })
    position = window.scrollY
    render()
  }

  function render() {
    const el = root.value!
    const y = position
    const last = stops.length - 1
    let start = 0
    let active = false
    for (let i = 0; i < last; i++) {
      const stop = stops[i + 1]!
      const finish = i + 1 === last ? end : Math.min(end - 80, stop.y - innerHeight * .54)
      const t = motion.matches ? 1 : Math.max(0, Math.min(1, (y - start) / Math.max(1, finish - start)))
      // 交接处略微减速，避免星标经过圆规和书脊时突然转向。
      const progress = t - .42 * Math.sin(t * 2 * Math.PI) / (2 * Math.PI)
      const path = paths[i]!
      path.style.strokeDashoffset = String(1 - progress)
      if (!active && (t < 1 || i + 1 === last)) {
        const point = path.getPointAtLength(progress * lengths[i]!)
        star.setAttribute('transform', `translate(${point.x} ${point.y}) rotate(${progress * 180}) scale(${innerWidth <= 760 ? .78 : 1})`)
        active = true
      }
      start = finish
    }
    el.style.setProperty('--arrival', String(motion.matches ? 1 : Math.min(1, Math.max(0, 1 - (end - y) / innerHeight))))
  }
  function tick(now: number) {
    const target = window.scrollY
    const elapsed = Math.max(1, now - previous)
    const settle = motion.matches || Math.abs(target - position) < .5
    position = settle ? target : target + (position - target) * Math.exp(-elapsed / 60)
    previous = now
    render()
    frame = settle ? 0 : requestAnimationFrame(tick)
  }
  function schedule() {
    if (frame) return
    previous = performance.now()
    frame = requestAnimationFrame(tick)
  }
  onMounted(() => {
    const el = root.value!
    motion = matchMedia('(prefers-reduced-motion: reduce)')
    paths = Array.from(el.querySelectorAll<SVGPathElement>('.thread > path'))
    star = el.querySelector<SVGGElement>('.thread g')!
    resize = new ResizeObserver(measure)
    resize.observe(el)
    el.querySelectorAll('section, footer').forEach(node => resize.observe(node))
    window.addEventListener('scroll', schedule, { passive: true })
    window.addEventListener('resize', measure)
    motion.addEventListener('change', schedule)
  })
  onUnmounted(() => {
    resize.disconnect()
    window.removeEventListener('scroll', schedule)
    window.removeEventListener('resize', measure)
    motion.removeEventListener('change', schedule)
    cancelAnimationFrame(frame)
  })
}
