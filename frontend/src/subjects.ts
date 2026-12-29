// OpenAlex 官方分类，按 2026-12 版层级归类，同时兼容 10 月版旧名称。
// https://github.com/ourresearch/openalex-topic-classification/tree/main/v2/data/topics
import catalog from './assets/subjects.json'

const paths = new Map<string, readonly [string, string, string]>()
for (const [domain, fields] of Object.entries(catalog)) {
  for (const [field, subjects] of Object.entries(fields)) {
    for (const [branch, topics] of Object.entries(subjects as Record<string, string[]>)) {
      for (const topic of topics) paths.set(topic, [domain, field, branch])
    }
  }
}
export function subjectPath(label: string): readonly [string, string, string] {
  return paths.get(label) ?? ['其他学科', '未分类', '其他主题']
}
