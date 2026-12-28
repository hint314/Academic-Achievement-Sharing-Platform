import { ApiError, get, type Achievement, type Detail } from '../api'

export const windowSize = 20
export const paperLimit = 8
export const authorLimit = 12

// 用字符串保留完整 ID。每篇论文对同一无向边最多贡献一次。
export function coauthorEdges(byPaper: Map<string, Set<string>>) {
  const edges = new Map<string, { from: string; to: string; papers: string[] }>()
  for (const [paper, ids] of byPaper) {
    const people = [...ids].sort()
    people.forEach((from, index) => {
      for (const to of people.slice(index + 1)) {
        const key = JSON.stringify([from, to])
        const edge = edges.get(key) ?? { from, to, papers: [] }
        edge.papers.push(paper)
        edges.set(key, edge)
      }
    })
  }
  return [...edges.values()].sort((a, b) => b.papers.length - a.papers.length)
}

type Paper = Pick<Detail, 'id' | 'title' | 'authors' | 'synthetic' | 'achievement_type'>
const eligible = (row: Pick<Achievement, 'synthetic' | 'achievement_type'>) =>
  row.achievement_type === 'paper' && row.synthetic === false

export function buildGraph(details: Paper[]) {
  const authors = new Map<string, string>()
  const byPaper = new Map<string, Set<string>>()
  const papers = []
  let skipped = 0
  for (const work of details) {
    if (!eligible(work) || byPaper.has(work.id)) continue
    const people = new Map(work.authors.filter(a => a.role === 'AUTHOR').map(a => [a.id, a.name]))
    // 超出节点预算时整篇跳过，避免把一篇多人论文截成虚假的单作者论文。
    if (new Set([...authors.keys(), ...people.keys()]).size > authorLimit) {
      skipped++
      continue
    }
    for (const [id, name] of people) authors.set(id, name)
    byPaper.set(work.id, new Set(people.keys()))
    papers.push({ id: work.id, title: work.title, authors: [...people.keys()] })
  }
  const edges = coauthorEdges(byPaper)
  return { ...layout(edges, authors), edges, papers, skipped, authors }
}

function layout(edges: ReturnType<typeof coauthorEdges>, authors: Map<string, string>) {
  const nodes = new Map<string, { number: number; name: string }>()
  for (const { from, to } of edges) {
    for (const id of [from, to]) {
      if (!nodes.has(id)) nodes.set(id, { number: nodes.size + 1, name: authors.get(id)! })
    }
  }
  // 各连通分量单独布局，互不相干的作者群之间不出现交叉连线。
  const groups = []
  const remaining = new Set(nodes.keys())
  for (const first of remaining) {
    const ids = new Set([first])
    for (const id of ids) {
      remaining.delete(id)
      for (const { from, to } of edges) {
        if (id === from) ids.add(to)
        if (id === to) ids.add(from)
      }
    }
    const radius = Math.max(72, ids.size * 10)
    const height = ids.size === 2 ? 70 : 2 * radius + 64
    const positions = new Map([...ids].map((id, i) => {
      const angle = i * 2 * Math.PI / ids.size + (ids.size === 2 ? Math.PI : -Math.PI / 2)
      return [id, { x: 160 + radius * Math.cos(angle), y: height / 2 + radius * Math.sin(angle) }]
    }))
    groups.push({ first, height, positions, edges: edges.filter(edge => ids.has(edge.from)) })
  }
  return { groups, nodes }
}

export async function loadCooperation() {
  const page = await get<{ items: Achievement[]; total: number }>(
    '/achievements?achievement_type=paper&sort=newest&page=1&page_size=' + windowSize,
  )
  const candidates = page.items.filter(eligible)
  const sample = candidates.slice(0, paperLimit)
  const details: Detail[] = []
  // 每轮最多并发四次，详情重新执行公开校验。其他错误不展示残缺统计。
  for (let i = 0; i < sample.length; i += 4) {
    const batch = await Promise.all(sample.slice(i, i + 4).map(async row => {
      try {
        return await get<Detail>('/achievements/' + row.id)
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return
        throw error
      }
    }))
    for (const work of batch) if (work && eligible(work)) details.push(work)
  }
  return {
    ...buildGraph(details),
    truncated: page.total > page.items.length || candidates.length > paperLimit,
    unavailable: sample.length - details.length,
    generatedAt: new Date(),
  }
}
