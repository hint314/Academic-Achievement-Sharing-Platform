import { test, expect } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('**/api/statistics', route => route.fulfill({
    json: { total: 1, by_field: [{ key: '42', label: '测试领域' }], by_year: [] },
  }))
  await page.route('**/api/achievements?*', route => route.fulfill({ json: { items: [], total: 0 } }))
})

test('身份未返回时允许公开检索，个人页面仍等待验证', async ({ page }) => {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let checks = 0
  await page.route('**/api/auth/me', async route => {
    checks++
    await gate
    await route.fulfill({ status: 401 })
  })
  try {
    await page.goto('/', { waitUntil: 'domcontentloaded' })
    await expect(page.getByRole('button', { name: '检索成果' })).toBeEnabled()
    await expect(page.getByRole('link', { name: '我的书房' })).toHaveCount(0)
    await page.goto('/account', { waitUntil: 'domcontentloaded' })
    await expect.poll(() => checks).toBe(2)
    await expect(page.locator('main form')).toHaveCount(0)
  } finally { release() }
  await expect(page).toHaveURL(/login.*next=/)
})

test('离开旧检索时取消请求，新检索不显示旧错误', async ({ page }) => {
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
  await page.addInitScript(() => {
    const original = window.fetch
    window.fetch = (input, init) => {
      if (String(input).includes('/achievements?q=slow&')) {
        return new Promise<Response>((_, reject) => {
          document.body.dataset.pending = 'yes'
          init?.signal?.addEventListener('abort', () => {
            document.body.dataset.cancelled = 'yes'
            reject(new DOMException('已取消', 'AbortError'))
          })
        })
      }
      return original(input, init)
    }
  })
  await page.goto('/?q=slow')
  await expect(page.locator('body')).toHaveAttribute('data-pending', 'yes')
  await page.getByRole('button', { name: '清空筛选' }).click()
  await expect(page.locator('body')).toHaveAttribute('data-cancelled', 'yes')
  await expect(page.getByRole('button', { name: '检索成果' })).toBeEnabled()
  await expect(page.getByText(/检索失败/)).toHaveCount(0)
})

test('未展开领域时不请求分类表，分类表不可用时仍可勾选', async ({ page }) => {
  let attempts = 0
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
  await page.route(/\/subjects(?:-[^/]+\.js|\.ts)(?:\?.*)?$/, route => {
    attempts++
    return route.abort()
  })
  await page.goto('/')
  const fields = page.getByRole('button', { name: /全部领域/ })
  await expect(fields).toBeVisible()
  expect(attempts).toBe(0)
  await fields.click()
  await expect(page.getByText(/分类暂不可用/)).toBeVisible()
  await page.getByRole('checkbox', { name: /测试领域/ }).check()
  await expect(page).toHaveURL(/field_id=42/)
})

test('默认列表复用全库总数，打开领域才请求统计，重复打开不重取', async ({ page }) => {
  let requests = 0
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
  await page.route('**/api/statistics', r => {
    requests++
    return r.fulfill({ json: { total: 8, by_field: [{key:'12', label:'计算机科学'}] } })
  })
  await page.route('**/api/achievements?*', r => {
    const filtered = new URL(r.request().url()).searchParams.has('achievement_type')
    return r.fulfill({ json: { total: filtered ? 2 : 8, items: [] } })
  })
  await page.goto('/')
  await expect(page.locator('.catalog')).toContainText('全库 8 项')
  expect(requests).toBe(0)
  await page.getByLabel('成果类型').selectOption('patent')
  await expect(page.locator('.list-title')).toContainText('2 项')
  await expect(page.locator('.catalog')).toContainText('全库 8 项')
  expect(requests).toBe(0)
  const fields = page.getByRole('button', {name:/全部领域/})
  await fields.click()
  await expect(page.getByRole('checkbox', { name: /计算机科学/ })).toBeVisible()
  await fields.click()
  await fields.click()
  await expect(page.getByRole('checkbox', { name: /计算机科学/ })).toBeVisible()
  expect(requests).toBe(1)
})

test('页面切换复用未完成的统计请求，手动刷新重新读数', async ({ page }) => {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let requests = 0
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
  await page.route('**/api/statistics', async r => {
    const count = ++requests
    await gate
    await r.fulfill({ json: { total: count, by_type: {}, by_year: [], by_field: [],
      generated_at: '2026-12-30T10:00:00Z', definition: '公开成果' } })
  })
  try {
    await page.goto('/?q=demo', { waitUntil: 'domcontentloaded' })
    await expect.poll(() => requests).toBe(1)
    await page.getByRole('link', { name:'数据概览', exact:true }).click()
    await expect(page.getByText('正在统计公开成果…')).toBeVisible()
  } finally { release() }
  await expect(page.getByText('公开成果总量 1 项')).toBeVisible()
  expect(requests).toBe(1)
  await page.getByRole('button', { name:'刷新统计' }).click()
  await expect(page.getByText('公开成果总量 2 项')).toBeVisible()
  expect(requests).toBe(2)
})
