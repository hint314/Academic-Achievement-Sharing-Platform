import { test, expect } from '@playwright/test'

for (const width of [390, 1366]) {
  test('机构统计按需读取、失败重试和刷新撤权 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 880 })
    await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
    await page.route('**/api/statistics', route => route.fulfill({ json: {
      total: 0, by_type: {}, by_year: [], by_field: [], definition: '仅公开成果',
      generated_at: '2026-12-15T08:00:00Z',
    } }))
    let calls = 0
    await page.route('**/api/statistics/institutions', route => {
      calls++
      if (calls === 1) return route.fulfill({ status: 503 })
      return route.fulfill({ json: {
        sample_size: calls === 2 ? 1 : 0, generated_at: '2026-12-15T08:00:00Z',
        items: calls === 2 ? [{ id: '5', name: '研究中心' + 'A'.repeat(80), count: 1, rank: 1 }] : [],
      } })
    })
    await page.goto('/overview')
    const section = page.getByRole('region', { name: '机构成果排名' })
    await expect(section).toBeVisible()
    expect(calls).toBe(0)
    await section.getByRole('button').click()
    await expect(section.getByRole('alert')).toBeVisible()
    await section.getByRole('button').click()
    await expect(section).toContainText('研究中心')
    await expect(section).toContainText('样本有限')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    await section.getByRole('button').click()
    await expect(section).toContainText('暂无符合条件的机构')
    await expect(section).not.toContainText('研究中心')
  })
}
