import { join } from 'node:path'
import { expect, test } from '@playwright/test'

const output = process.env.AASP_QA_OUTPUT

for (const width of [1366, 390]) {
  test(`领域筛选、翻页和空结果 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
    await page.route('**/api/statistics', route => route.fulfill({ json: {
      total: 13, by_type: { paper: 13 }, by_year: [{ year: 2025, count: 13 }],
      by_field: [
        { key: '12', label: '计算机科学', count: 11 },
        { key: '24', label: '数学', count: 1 },
        { key: '36', label: '跨学科领域'.repeat(16), count: 1 },
      ],
    } }))
    await page.route('**/api/achievements?*', route => {
      const params = new URL(route.request().url()).searchParams
      const number = Number(params.get('page'))
      const total = params.get('field_id') === '24' ? 0 : 11
      const items = total ? [{
        id: String(number), title: `图检索样本 ${number}`, achievement_type: 'paper', year: 2025,
        synthetic: true, version: '1', open_access_status: 'OPEN', updated_at: '2026-12-15T12:00:00Z',
      }] : []
      return route.fulfill({ json: { items, total, page: number, page_size: 10 } })
    })
    await page.goto('/?q=图检索&achievement_type=paper&year=2025&open_access=OPEN&sort=oldest&page=2')
    const select = page.getByLabel('领域', { exact: true })
    await expect(page.getByText('第 2 页')).toBeVisible()
    const combinedSearch = page.waitForRequest(request => {
      const url = new URL(request.url())
      return url.pathname === '/api/achievements' && url.searchParams.get('field_id') === '12'
    })
    await select.selectOption({ label: '计算机科学' })
    const params = new URL((await combinedSearch).url()).searchParams
    expect(Object.fromEntries(params)).toEqual({
      q: '图检索', page: '1', page_size: '10', sort: 'oldest',
      achievement_type: 'paper', field_id: '12', year: '2025', open_access: 'OPEN',
    })
    await expect(page.getByText('第 1 页')).toBeVisible()
    await page.getByRole('button', { name: '下一页' }).click()
    await expect(page.getByRole('link', { name: '图检索样本 2' })).toBeVisible()
    await expect(page.getByRole('link', { name: '图检索样本 2' })).toHaveAttribute('href', /field_id=12.*page=2/)
    await page.reload()
    await expect(select).toHaveValue('12')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    if (output) await page.screenshot({ path: join(output, `search-${width}.png`), fullPage: true })

    await select.selectOption({ label: '数学' })
    await expect(page.getByText(/暂无匹配成果/)).toBeVisible()
    await expect(page.getByText('第 1 页')).toBeVisible()
    await expect(page.getByRole('button', { name: '下一页' })).toBeDisabled()
    await select.selectOption('')
    await expect(page.getByRole('link', { name: '图检索样本 1' })).toBeVisible()
    expect(new URL(page.url()).searchParams.has('field_id')).toBe(false)
  })
}

test('领域统计不可用时保留链接筛选，失败可重试并清空条件', async ({ page }) => {
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
  await page.route('**/api/statistics', route => route.fulfill({ status: 503 }))
  let fail = true
  await page.route('**/api/achievements?*', route => fail
    ? route.fulfill({ status: 503 })
    : route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 10 } }))
  await page.goto('/?q=测试&field_id=12&achievement_type=paper&year=2025&sort=oldest&open_access=OPEN&page=2')
  await expect(page.getByLabel('领域', { exact: true })).toHaveValue('12')
  await expect(page.getByRole('alert')).toContainText('检索失败')
  await expect(page.getByRole('button', { name: '上一页' })).toBeDisabled()
  await expect(page.getByRole('button', { name: '下一页' })).toBeDisabled()
  fail = false
  await page.getByRole('button', { name: '重试', exact: true }).click()
  await expect(page.getByText('暂无匹配成果', { exact: false })).toBeVisible()
  const cleared = page.waitForRequest(request => {
    const url = new URL(request.url())
    return url.pathname === '/api/achievements' && url.searchParams.get('q') === ''
  })
  await page.getByRole('button', { name: '清空筛选' }).click()
  const params = new URL((await cleared).url()).searchParams
  expect(Object.fromEntries(params)).toEqual({ q: '', page: '1', page_size: '10', sort: 'newest' })
  await expect(page.getByLabel('领域', { exact: true })).toHaveValue('')
  await expect(page.getByLabel('检索关键词')).toHaveValue('')
  await expect(page.getByLabel('年份')).toHaveValue('')
  await page.goBack()
  await expect(page.getByLabel('领域', { exact: true })).toHaveValue('12')
  await expect(page.getByLabel('检索关键词')).toHaveValue('测试')
})

test('多领域链接刷新和翻页保留并集，主动换选后只查新领域', async ({ page }) => {
  const queries: URLSearchParams[] = []
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
  await page.route('**/api/statistics', route => route.fulfill({ json: {
    total: 12, by_type: { paper: 12 }, by_year: [], by_field: [
      { key: '12', label: '计算机科学', count: 8 }, { key: '24', label: '数学', count: 4 },
    ],
  } }))
  await page.route('**/api/achievements?*', route => {
    queries.push(new URL(route.request().url()).searchParams)
    return route.fulfill({ json: { total: 12, items: [] } })
  })
  await page.goto('/?q=已提交&field_id=12&field_id=24')
  await expect(page.getByRole('heading', { name: '检索结果 12 项' })).toBeVisible()
  await expect(page.getByLabel('领域', { exact: true }).locator('option:checked')).toHaveText('计算机科学、数学')
  await page.getByLabel('检索关键词').fill('尚未提交')
  await page.getByRole('button', { name: '下一页' }).click()
  await expect(page.getByText('第 2 页')).toBeVisible()
  await expect(page.getByRole('button', { name: '上一页' })).toBeEnabled()
  await page.reload()
  await expect(page.getByRole('button', { name: '上一页' })).toBeEnabled()
  expect(queries.map(q => q.get('page'))).toEqual(['1', '2', '2'])
  for (const params of queries) {
    expect(params.getAll('field_id')).toEqual(['12', '24'])
    expect(params.get('q')).toBe('已提交')
  }
  await page.getByLabel('领域', { exact: true }).selectOption('24')
  await expect(page.getByText('第 1 页')).toBeVisible()
  await expect.poll(() => queries.at(-1)?.getAll('field_id')).toEqual(['24'])
})

test('慢请求返回时保留最新筛选的结果', async ({ page }) => {
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
  await page.route('**/api/statistics', route => route.fulfill({ status: 503 }))
  let release!: () => void
  let started!: () => void
  const held = new Promise<void>(resolve => { release = resolve })
  const pending = new Promise<void>(resolve => { started = resolve })
  await page.route('**/api/achievements?*', async route => {
    const keyword = new URL(route.request().url()).searchParams.get('q')
    if (keyword === '旧条件') { started(); await held }
    await route.fulfill({ json: { items: [], total: keyword === '旧条件' ? 99 : 0 } })
  })
  await page.goto('/?q=旧条件')
  await pending
  await page.getByLabel('检索关键词').fill('新条件')
  await page.getByLabel('领域', { exact: true }).selectOption('')
  // 筛选变更可以在原请求未结束时提交下一次检索。
  await page.getByLabel('年份').fill('2025')
  await page.getByLabel('年份').press('Tab')
  await expect(page.getByText('暂无匹配成果', { exact: false })).toBeVisible()
  const oldResponse = page.waitForResponse(response => new URL(response.url()).searchParams.get('q') === '旧条件')
  release()
  await oldResponse
  await expect(page.getByLabel('检索关键词')).toHaveValue('新条件')
  await expect(page.getByRole('heading', { name: '检索结果 0 项' })).toBeVisible()
})
