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
