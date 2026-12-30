import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'

const reviews = '/admin/reviews'
const menu = (page: Page) => page.getByRole('link', { name: '成果复核', exact: true })
const isList = (url: string) => new URL(url).pathname === '/api/admin/reviews'
const mobile = { width: 390, height: 844 }

async function fits(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
}

async function capture(page: Page, name: string) {
  const output = process.env.AASP_QA_OUTPUT
  if (output) await page.screenshot({
    path: join(output, 'p09-' + name + '.png'), mask: [page.locator('.account-link')], maskColor: '#5b6154',
  })
}

// 使用正式前端路由，不向应用注入测试路由。
for (const role of ['ANONYMOUS', 'USER', 'SCHOLAR', 'ADMIN']) {
  test('复核入口与直接访问 · ' + role, async ({ page }) => {
    await page.setViewportSize(mobile)
    let reads = 0
    await page.route('**/api/auth/me', route => route.fulfill(role === 'ANONYMOUS'
      ? { status: 401 } : { json: { account: { id: '1', login_name: '演示账号', role, active: true } } }))
    await page.route('**/api/admin/reviews**', route => {
      reads++
      return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } })
    })
    await page.goto('/forbidden')
    await expect(page.locator('.account-nav')).toBeVisible()
    await page.getByRole('button', { name: '菜单', exact: true }).click()
    if (role === 'ADMIN') {
      await menu(page).click()
      await expect(page).toHaveURL(/\/admin\/reviews$/)
      await expect(page.getByText('当前筛选下没有复核记录。')).toBeVisible()
      expect(reads).toBe(1)
    } else {
      await expect(menu(page)).toHaveCount(0)
      await page.goto(reviews)
      if (role === 'ANONYMOUS') {
        await expect(page).toHaveURL(/\/login\?next=/)
        expect(new URL(page.url()).searchParams.get('next')).toBe(reviews)
      } else {
        await expect(page).toHaveURL(/\/forbidden$/)
        await expect(page.getByRole('heading', { name: '没有访问权限' })).toBeVisible()
      }
      expect(reads).toBe(0)
    }
    await fits(page)
  })
}

test('隔离库 · 实际登录后通过主导航访问复核列表，核对 401、403 和 200', async ({ page }) => {
  const { AASP_E2E_USER, AASP_E2E_ADMIN, AASP_E2E_PASSWORD } = process.env
  test.skip(!AASP_E2E_USER || !AASP_E2E_ADMIN || !AASP_E2E_PASSWORD, '需要隔离浏览器测试账号')
  await page.setViewportSize(mobile)
  await page.goto(reviews)
  await expect(page).toHaveURL(/\/login\?next=/)
  expect((await page.request.get('/api/admin/reviews')).status()).toBe(401)
  for (const name of [AASP_E2E_USER, AASP_E2E_ADMIN]) {
    await page.getByLabel('用户名', { exact: true }).fill(name!)
    await page.getByLabel('密码', { exact: true }).fill(AASP_E2E_PASSWORD!)
    await page.getByRole('button', { name: '登录', exact: true }).click()
    if (name === AASP_E2E_USER) {
      await expect(page).toHaveURL(/\/forbidden$/)
      await page.getByRole('button', { name: '菜单', exact: true }).click()
      await expect(menu(page)).toHaveCount(0)
      expect((await page.request.get('/api/admin/reviews')).status()).toBe(403)
      await capture(page, 'forbidden')
      await page.getByText('退出登录').click()
      await expect(page).toHaveURL(/\/$/)
      await page.goto('/login')
    } else {
      await expect(page).toHaveURL(/\/account$/)
      await page.getByRole('button', { name: '菜单', exact: true }).click()
      const response = page.waitForResponse(r => isList(r.url()))
      await menu(page).click()
      const list = await response
      expect(list.status()).toBe(200)
      const { total } = await list.json()
      await expect(page.getByRole('heading', { name: '去重与来源复核' })).toBeVisible()
      await expect(page.getByText('共 ' + total + ' 项', { exact: true })).toBeVisible()
      await expect(page.getByText('正在读取待复核记录…')).toHaveCount(0)
      if (total) await expect(page.getByRole('article').first()).toBeVisible()
      else await expect(page.getByText('当前筛选下没有复核记录。')).toBeVisible()
      await fits(page)
      await capture(page, 'reviews')
    }
  }
})

test('390px · 多领域检索、来源、门户分类和返回路径', async ({ page }) => {
  await page.setViewportSize(mobile)
  const item = {
    id: '17', title: '知识图谱中的跨领域成果检索', year: 2025, achievement_type: 'paper',
    version: '3', updated_at: '2026-12-15T12:00:00Z', open_access_status: 'OPEN', synthetic: true,
  }
  const author = { id: '21', name: '示例学者', role: 'AUTHOR', order: 1 }
  const source = { name: 'OpenAlex', ingested_at: item.updated_at }
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
  await page.route('**/api/statistics', r => r.fulfill({ json: { total: 11, by_type: { paper: 11 }, by_field: [] } }))
  await page.route('**/api/achievements?*', r => r.fulfill({ json: { items: [item], total: 11 } }))
  await page.route('**/api/achievements/17', r => r.fulfill({ json: {
    ...item, authors: [author], type_details: {}, abstract: '跨领域检索的公开摘要。'.repeat(18),
    sources: [
      { ...source, url: 'https://openalex.org/W123' },
      { ...source, url: 'https://openalex.org/W456' },
      { ...source, url: null }, { ...source, url: 'javascript:void(0)' },
    ],
  } }))
  await page.route('**/api/scholars/21', r => r.fulfill({ json: {
    ...author, claimed: false, portal_id: '901', items: [item], interests: ['知识图谱'],
  } }))
  const query = 'q=图谱&achievement_type=paper&field_id=12&field_id=23&year=2025&open_access=OPEN&sort=oldest&page=2'
  await page.goto('/?' + query)
  await page.getByText(item.title).click()
  await page.getByRole('button', { name: /查看来源/ }).click()
  await expect(page.locator('#record-sources')).toBeFocused()
  await expect(page.locator('#record-sources')).toBeInViewport()
  await expect(page.locator('.source-location')).toHaveText(['openalex.org/W123', 'openalex.org/W456'])
  await expect(page.locator('#record-sources a')).toHaveCount(2)
  await expect(page.getByText('暂无可用来源链接')).toHaveCount(2)
  await expect(page.getByRole('link', { name: '返回成果发现' })).toBeInViewport()
  await fits(page)
  await capture(page, 'sources')
  await page.getByRole('link', { name: author.name }).click()
  await expect(page).toHaveURL(/\/scholars\/21\?/)
  await page.getByRole('button', { name: /论文/ }).click()
  await expect(page.getByRole('button', { name: /论文/ })).toHaveAttribute('aria-pressed', 'true')
  await capture(page, 'portal')
  await page.getByText(item.title).click()
  await page.reload()
  await page.getByText('返回学者门户').click()
  await expect(page.getByRole('button', { name: /论文/ })).toHaveAttribute('aria-pressed', 'true')
  await fits(page)
  await page.getByRole('button', { name: '菜单', exact: true }).click()
  await page.getByRole('navigation', { name: '主导航' }).getByText('成果发现').click()
  await expect(page.getByText('第 2 页')).toBeVisible()
  expect([...new URL(page.url()).searchParams]).toEqual([...new URLSearchParams(query)])
  await page.getByText(item.title).click()
  await page.getByRole('link', { name: author.name }).click()
  await page.getByText('返回成果详情').click()
  await expect(page.getByRole('heading', { name: item.title })).toBeVisible()
  await page.getByRole('link', { name: '返回成果发现' }).click()
  await expect(page.getByText('第 2 页')).toBeVisible()
  expect([...new URL(page.url()).searchParams]).toEqual([...new URLSearchParams(query)])
  await fits(page)
})
