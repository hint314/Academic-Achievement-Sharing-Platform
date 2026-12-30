import { expect, test } from '@playwright/test'

for (const width of [390, 1440]) {
  test('首页检索与类型导航 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
    await page.route('**/api/achievements?*', r => r.fulfill({ json: { items: [], total: 0 } }))
    await page.goto('/welcome')
    expect(await page.evaluate(() => document.body.scrollWidth <= innerWidth)).toBe(true)
    await page.getByLabel('检索关键词').fill('  图神经网络  ')
    await page.getByLabel('检索关键词').press('Enter')
    await expect(page.getByLabel('检索关键词')).toHaveValue('图神经网络')
    await expect(page.getByLabel('排序')).toHaveValue('relevance')
    if (width === 390) await page.getByRole('button', { name: '菜单', exact: true }).click()
    await page.getByRole('link', { name: '首页' }).click()
    await page.getByRole('link', { name: '专利', exact: true }).click()
    await expect(page.getByLabel('成果类型')).toHaveValue('patent')
  })
}

test('按年浏览支持键盘跳转并尊重减少动态效果设置', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
  await page.route('**/api/achievements?*', r => r.fulfill({ json: { items: [], total: 0 } }))
  await page.route('**/api/statistics', r => r.fulfill({ json: {
    by_year: [{ year: 2025, count: 19 }, { year: 2024, count: 8 }],
    by_type: {}, by_field: [], total: 27,
  } }))
  await page.goto('/welcome')
  await page.getByRole('button', { name: '浏览成果' }).click()
  const year = page.getByRole('link', { name: '2024年，8项成果' })
  await year.focus()
  await expect(page.locator('.reading')).toContainText('8 项成果')
  expect(await page.locator('.academy').evaluate(el => el.getAnimations({ subtree: true }).length)).toBe(0)
  await year.press('Enter')
  await expect(page).toHaveURL(/\?year=2024$/)
})

for (const width of [390, 1440]) {
  test('星标抵达拱顶并返回检索 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
    await page.route('**/api/achievements?*', r => r.fulfill({ json: { items: [], total: 0 } }))
    await page.route('**/api/statistics', r => r.fulfill({ json: {
      by_year: [{ year: 2024, count: 8 }, { year: 2025, count: 12 }],
    } }))
    await page.goto('/welcome')
    await expect(page.locator('.chart')).toBeVisible()
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
    await expect.poll(() => page.evaluate(() => {
      const star = document.querySelector('.thread circle')!.getBoundingClientRect()
      const top = document.querySelector('.portico i')!.getBoundingClientRect()
      return Math.hypot(star.x + star.width / 2 - top.x, star.y + star.height / 2 - top.y)
    })).toBeLessThan(2)
    await page.getByRole('button', { name: '回到检索' }).click()
    await expect(page.getByLabel('检索关键词')).toBeFocused()
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0)
  })
}
