import { expect, test } from '@playwright/test'

const fields = ['计算机科学', '材料科学', '应用数学', '信息工程', '生物医学', '物理学', '建筑学', '社会科学', '教育学']
const sample = {
  total: 45,
  by_field: fields.map((label, i) => ({ key: String(i + 1), label, count: 9 - i })),
  by_type: { paper: 28, patent: 9, project: 6, award: 2 },
  by_year: [4, 6, 10, 15, 9].map((count, i) => ({ year: 2021 + i, count })),
  definition: '已发布、未合并且至少有一个获许可来源的成果，每项按主领域计一次，年度分布略去未知年份。',
  generated_at: '2026-12-15T08:00:00Z',
}

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
})

for (const width of [1366, 390]) {
  test('概览分布与领域展开 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.route('**/api/statistics', route => route.fulfill({ json: sample }))
    await page.goto('/overview')
    await expect(page.getByText('公开成果总量 45 项')).toBeVisible()
    await expect(page.getByText('年份未知')).toBeVisible()
    await expect(page.getByRole('listitem').filter({ hasText: '论文' })).toContainText('28')
    await expect(page.getByText('教育学')).toHaveCount(0)
    await page.getByRole('button', { name: /查看全部/ }).click()
    await expect(page.getByText('教育学')).toBeAttached()
    await page.getByRole('button', { name: '收起领域' }).click()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  })
}

test('刷新时清除旧统计，失败后可重试', async ({ page }) => {
  let request = 0
  await page.route('**/api/statistics', route => {
    request++
    if (request === 1) return route.fulfill({ json: sample })
    if (request === 2) return route.fulfill({ status: 503 })
    return route.fulfill({ json: { ...sample, total: 0, by_type: {}, by_year: [], by_field: [] } })
  })
  await page.goto('/overview')
  await page.getByRole('button', { name: '刷新统计' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByText('计算机科学')).toHaveCount(0)
  await page.getByRole('button', { name: '重试' }).click()
  await expect(page.getByText('暂无符合公开条件的成果。')).toBeVisible()
})

test('全库分布样本提示以 30 项为界', async ({ page }) => {
  for (const total of [29, 30]) {
    await page.route('**/api/statistics', route => route.fulfill({ json: {
      ...sample, total, by_type: { paper: total }, by_year: [{ year: 2025, count: total }],
      by_field: [{ key: '1', label: '数学', count: total }],
    } }), { times: 1 })
    await page.goto('/overview')
    await expect(page.getByText(`公开成果总量 ${total} 项`)).toBeVisible()
    await expect(page.getByText(/样本有限，公开成果/)).toHaveCount(total < 30 ? 1 : 0)
  }
})
