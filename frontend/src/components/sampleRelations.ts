import { coauthorEdges } from './cooperation'

// 仅供本地演示。样例作者和机构以唯一代号区分，成果 ID 为规范成果 ID。
export interface SampleWork {
  id: string
  published: boolean
  merged: boolean
  approved: boolean
  authors: [string, string][]
}

export const samples: SampleWork[] = [
  { id: 'A', published: true, merged: false, approved: true,
    authors: [['甲', '松林大学'], ['乙', '松林大学'], ['丙', '星河研究院']] },
  { id: 'B', published: true, merged: false, approved: true,
    authors: [['乙', '松林大学'], ['甲', '松林大学']] },
  { id: 'C', published: true, merged: false, approved: true,
    authors: [['丙', '星河研究院'], ['丁', '南山学院']] },
  { id: 'D', published: true, merged: false, approved: true,
    authors: [['乙', '松林大学'], ['丁', '南山学院']] },
]

export function summarize(works: SampleWork[]) {
  const authors = new Map<string, Set<string>>()
  const institutions = new Map<string, Set<string>>()
  for (const work of works) {
    if (!work.published || work.merged || !work.approved) continue
    const people = authors.get(work.id) ?? new Set<string>()
    authors.set(work.id, people)
    for (const [person, institution] of work.authors) {
      people.add(person)
      const ids = institutions.get(institution) ?? new Set<string>()
      institutions.set(institution, ids.add(work.id))
    }
  }
  const edges = coauthorEdges(authors).map(({ from, to, papers }) => ({ from, to, count: papers.length }))
  const ranking = [...institutions].map(([name, ids]) => ({ name, count: ids.size }))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, 'zh-CN'))
  return { total: authors.size, ranking, edges }
}
