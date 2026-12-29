import { expect, test } from '@playwright/test'
import { samples, summarize } from '../src/components/sampleRelations'

test('同篇同机构去重，合并、未发布和撤权样例不进入排名与合作图', () => {
  const first = samples[0]!
  const result = summarize([
    ...samples, first,
    { ...first, id: 'E', published: false },
    { ...first, id: 'F', merged: true },
    { ...first, id: 'G', approved: false },
  ])
  expect(result.total).toBe(4)
  expect(result.ranking.map(row => row.count)).toEqual([3, 2, 2])
  expect(result.edges).toHaveLength(5)
  expect(result.edges.every(edge => edge.from !== edge.to)).toBe(true)
  expect(result.edges.filter(edge => edge.count === 2)).toHaveLength(1)
  expect(summarize([])).toEqual({ total: 0, ranking: [], edges: [] })
})

for (const width of [1366, 390]) {
  test('撤权和恢复仅影响固定样例 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
    await page.route('**/api/statistics', route => route.fulfill({ json: {
      total: 0, by_type: {}, by_year: [], by_field: [],
      definition: '仅公开成果', generated_at: '2026-12-15T08:00:00Z',
    } }))
    await page.goto('/overview')
    await expect(page.getByText('暂无符合公开条件的成果。')).toBeVisible()
    await expect(page.getByText(/固定样例|论文合著图/)).toHaveCount(0)
    await page.goto('/examples/cooperation')
    const demo = page.getByRole('region', { name: /固定样例/ })
    const school = demo.getByRole('listitem').filter({ hasText: '松林大学' })
    await expect(school).toContainText('3 项')
    await expect(demo.locator('line')).toHaveCount(5)
    await demo.getByRole('button', { name: /撤销/ }).click()
    await expect(school).toContainText('2 项')
    await expect(demo.locator('line')).toHaveCount(3)
    await expect(demo).not.toContainText('丙与甲')
    await expect(demo).toContainText('样例中可见成果 3 项')
    await demo.getByRole('button', { name: /恢复/ }).click()
    await expect(demo.locator('line')).toHaveCount(5)
    await expect(school).toContainText('3 项')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  })
}
