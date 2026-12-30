import { expect, test } from '@playwright/test'

const items = Array.from({ length: 125 }, (_, i) => ({
  id: String(i + 1), title: '成果 ' + (i + 1), year: 2025, achievement_type: i % 2 ? 'paper' : 'patent',
}))

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
})

for (const width of [1366, 390]) {
  test('门户分批展示、键盘续读与分类切换 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await page.route('**/api/scholars/1', route => route.fulfill({ json: { id:'1', name:'甲', interests:[], items } }))
    await page.route('**/api/achievements/31', route => route.fulfill({ status:404 }))
    await page.goto('/scholars/1')
    const cards = page.locator('.result-card')
    const more = page.getByRole('button', { name:/显示更多成果/ })
    await expect(cards).toHaveCount(30)
    await expect(more).toContainText('30 / 125')
    await more.press('Enter')
    await expect(cards.nth(30).locator('h2 a')).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/\/achievements\/31/)
    await page.goBack()
    await expect(cards).toHaveCount(60)
    await page.locator('.category-strip button').filter({ hasText:'专利' }).click()
    await expect(cards).toHaveCount(30)
    await expect(more).toContainText('30 / 63')
    await more.click()
    await more.click()
    await expect(more).toHaveCount(0)
    await expect(cards.locator('h2')).toHaveText(items.filter(i => i.achievement_type === 'patent').map(i => i.title))
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  })
}

test('概览复用领域行，筛选回顶，年份读数独立更新', async ({ page }) => {
  const by_field = Array.from({ length: 4622 }, (_, i) => ({ key:String(i+1), label:'Science '+(i+1), count:4622-i }))
  await page.route('**/api/statistics', route => route.fulfill({ json: {
    total:1000000, by_field, by_year:[{year:2021,count:3},{year:2022,count:6}], by_type:{paper:1000000},
    generated_at:'2026-12-15T08:00:00Z',
  } }))
  await page.goto('/overview')
  await page.getByRole('button', { name:/查看全部/ }).click()
  const rows = page.locator('.fields li')
  await expect(rows).toHaveCount(50)
  const first = await rows.first().elementHandle()
  await page.getByRole('button', { name:/显示更多领域/ }).click()
  await expect(rows).toHaveCount(100)
  const list = page.locator('.fields ol')
  await list.evaluate(el => { el.scrollTop = 350 })
  const search = page.getByLabel('查找领域')
  await search.fill('SCI')
  await expect(rows).toHaveCount(50)
  expect(await list.evaluate(el => el.scrollTop)).toBe(0)
  expect(await first.evaluate(el => el.isConnected)).toBeTruthy()
  await page.locator('.plot a').first().focus()
  await expect(page.locator('.readout')).toContainText('2021')
  await search.fill('science 4622')
  await expect(rows).toHaveCount(1)
  await expect(rows.first().locator('a')).toHaveAttribute('href', /field_id=4622/)
  await expect(page.locator('.readout')).toContainText('2022')
  await search.fill('无匹配')
  await expect(rows).toHaveCount(0)
  await page.getByRole('button', { name:'收起领域' }).click()
  await expect(rows).toHaveCount(8)
  await expect(rows.first()).toContainText('Science 1')
})

test('稠密图谱筛选后恢复原始坐标和连线', async ({ page }) => {
  const groups = Array.from({ length:19 }, (_, i) => ({
    id:String(i+1), name:'机构 '+(i+1), works:i < 2 ? items.slice(0,2) : items.slice(0,1),
  }))
  await page.route('**/api/relations/institutions/1', route => route.fulfill({ json:{ groups, scope:'共同论文' } }))
  await page.goto('/graph?mode=institution&id=1')
  const lines = page.locator('.stage line')
  const positions = () => page.locator('.stage [role=button]').evaluateAll(nodes => nodes.map(n => n.getAttribute('transform')))
  await expect(lines).toHaveCount(171)
  const initial = await positions()
  const search = page.getByLabel('筛选共同论文')
  await search.fill('成果 2')
  await expect(lines).toHaveCount(1)
  await search.clear()
  await expect(lines).toHaveCount(171)
  expect(await positions()).toEqual(initial)
})
