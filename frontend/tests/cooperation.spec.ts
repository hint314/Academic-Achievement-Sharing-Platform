import { expect, test } from '@playwright/test'
import { authorLimit, buildGraph, paperLimit, windowSize } from '../src/components/cooperation'

// 两个同名 ID 超过 JS 安全整数范围，按数字转换会合并。
const [a, b, c] = ['9007199254740992', '9007199254740993', '3'] as const
function paper(id: string, ...ids: string[]) {
  return {
    id, title: '论文 ' + id, achievement_type: 'paper', synthetic: false,
    authors: ids.map((id, order) => ({ id, name: id === c ? '丙' : '同名作者', order, role: 'AUTHOR' })),
  }
}

test('按论文和学者 ID 去重，顺序无关，单作者和其他角色不产生边', () => {
  const solo = paper('4', c)
  solo.authors.push({ id: a, name: '同名作者', order: 1, role: 'EDITOR' })
  const graph = buildGraph([
    paper('1', a, b, a), paper('1', a, b), paper('2', b, a), paper('3', b, c), solo,
    { ...paper('5', a, c), synthetic: true }, { ...paper('6', a, c), achievement_type: 'patent' },
  ])
  expect(graph.papers).toHaveLength(4)
  expect(graph.edges).toEqual([
    { from: a, to: b, papers: ['1', '2'] },
    { from: c, to: b, papers: ['3'] },
  ])
  expect(graph.groups).toHaveLength(1)
  expect(graph.groups[0]!.positions.size).toBe(3)
  expect(buildGraph([]).groups).toEqual([])
})

test('整篇跳过超限稿，最多 12 个节点均有独立位置，所有合著对均保留', () => {
  const ids = Array.from({ length: authorLimit }, (_, i) => String(i + 1))
  const graph = buildGraph([paper('1', ...ids, '99'), paper('2', ...ids.slice(0, 10)), paper('3', ...ids.slice(10))])
  expect(graph.skipped).toBe(1)
  expect(graph.groups).toHaveLength(2)
  expect(graph.edges).toHaveLength(46)
  for (const group of graph.groups) {
    const points = [...group.positions.values()]
    expect(new Set(points.map(p => JSON.stringify(p))).size).toBe(points.length)
    for (const p of points) {
      expect(Math.min(p.x, 320 - p.x, p.y, group.height - p.y)).toBeGreaterThan(19)
    }
  }
})

for (const width of [1366, 390]) {
  test('AB、BA、BC 与已撤权 AC 手算核验及重新取样 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    let state = 'first'
    const works = [paper('1', a, b), paper('2', b, a), paper('3', b, c), paper('4', a, c)]
    await page.route('**/api/achievements?*', route => {
      const params = new URL(route.request().url()).searchParams
      expect(Object.fromEntries(params)).toEqual({
        achievement_type: 'paper', sort: 'newest', page: '1', page_size: String(windowSize),
      })
      const items = state === 'empty' ? [] : works
      return route.fulfill({ json: { items, total: items.length } })
    })
    await page.route('**/api/achievements/*', route => {
      const id = route.request().url().split('/').pop()
      if (id === '4') return route.fulfill({ status: 404 })
      if (state === 'error' && id === '2') return route.fulfill({ status: 503 })
      return route.fulfill({ json: works.find(w => w.id === id) })
    })
    await page.goto('/examples/cooperation')
    const panel = page.getByRole('region', { name: /论文合著图/ })
    await panel.getByText('查看合著图').click()
    await expect(panel).toContainText('1 篇已不可用')
    await expect(panel).toContainText('样本有限')
    await expect(panel.locator('circle')).toHaveCount(3)
    await expect(panel.locator('line')).toHaveCount(2)
    if (width === 390) await expect(panel.locator('.rows')).toHaveCSS('max-height','none')
    const pairs = panel.locator('.pair')
    await expect(pairs.locator('strong')).toHaveText(['2 篇', '1 篇'])
    await expect(pairs.first().locator('small')).toHaveText(['ID ' + a, 'ID ' + b])
    const nodes = panel.locator('svg g[role=button]')
    await nodes.first().focus()
    await page.keyboard.press('ArrowRight')
    await expect(nodes.nth(1)).toBeFocused()
    await page.keyboard.press('End')
    await expect(nodes.last()).toBeFocused()
    await page.keyboard.press('Home')
    await page.keyboard.press('Enter')
    await expect(nodes.first()).toHaveAttribute('aria-pressed','true')
    await expect(pairs).toHaveCount(1)
    await page.keyboard.press('Escape')
    await expect(pairs).toHaveCount(2)
    await pairs.first().click()
    await expect(panel.getByRole('link')).toHaveText(['论文 1', '论文 2'])
    await expect(panel.getByRole('link').first()).toHaveAttribute('href', '/achievements/1')
    await panel.locator('summary').click()
    await expect(panel.locator('li')).toHaveCount(3)
    await expect(panel).not.toContainText('论文 4')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    state = 'error'
    await panel.getByText('重新取样').click()
    await expect(panel.getByRole('alert')).toBeVisible()
    await expect(pairs).toHaveCount(0)
    state = 'empty'
    await panel.getByText('重新加载合著图').click()
    await expect(panel).toContainText('暂无符合条件的论文')
    await expect(panel.locator('svg')).toHaveCount(0)
  })
}

test('限量读取，跳过模拟论文、超限作者和变为模拟的详情，单作者可查署名', async ({ page }) => {
  const items = Array.from({ length: windowSize }, (_, i) => paper(String(i + 1), a))
  items[0]!.synthetic = true
  const requests: string[] = []
  await page.route('**/api/achievements?*', route => route.fulfill({ json: { items, total: 500 } }))
  await page.route('**/api/achievements/*', route => {
    const id = route.request().url().split('/').pop()!
    requests.push(id)
    const json = id === '2' ? paper(id, ...Array.from({ length: authorLimit + 1 }, (_, i) => String(i)))
      : { ...paper(id, a), synthetic: id === '3' }
    return route.fulfill({ json })
  })
  await page.goto('/examples/cooperation')
  const panel = page.getByRole('region', { name: /论文合著图/ })
  await panel.getByText('查看合著图').click()
  await expect(panel).toContainText('暂无合著关系')
  await expect(panel).toContainText('已按取样上限截断')
  await expect(panel).toContainText('因作者数上限跳过 1 篇')
  await expect(panel).toContainText('1 篇已不可用')
  expect(requests.sort()).toEqual(items.slice(1, paperLimit + 1).map(w => w.id).sort())
  await panel.locator('summary').click()
  await expect(panel.locator('li')).toHaveCount(paperLimit - 2)
})

test('手机端 12 位同篇作者可展开最后一对，长姓名不撑宽页面', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const work = paper('1', ...Array.from({ length: authorLimit }, (_, i) => String(i + 1)))
  work.authors[0]!.name = 'LongName'.repeat(12)
  await page.route('**/api/achievements?*', route => route.fulfill({ json: { items: [work], total: 1 } }))
  await page.route('**/api/achievements/1', route => route.fulfill({ json: work }))
  await page.goto('/examples/cooperation')
  const panel = page.getByRole('region', { name: /论文合著图/ })
  await panel.getByText('查看合著图').click()
  await expect(panel.locator('circle')).toHaveCount(12)
  await expect(panel.locator('line')).toHaveCount(66)
  await panel.locator('.pair').last().click()
  await expect(panel.getByRole('link')).toHaveText('论文 1')
  await expect(panel.locator('circle.highlighted')).toHaveCount(2)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})
