import { expect, test, type Page } from '@playwright/test'

const item = {
  id: '17', title: '学术数据治理与知识图谱' + 'A'.repeat(80), year: 2025, achievement_type: 'paper',
  version: '3', updated_at: '2026-12-15T12:00:00Z', open_access_status: 'OPEN', synthetic: true,
}
const profile = {
  id: '21', portal_id: '905', name: '演示学者', claimed: false, homepage_url: null,
  public_bio: '研究数据治理。', interests: ['数据治理'], items: [item],
}
const detail = {
  ...item, abstract: '这是公开摘要。', authors: [{ id: profile.id, name: profile.name, role: 'AUTHOR', order: 1 }],
  type_details: { doi: '10.1000/' + 'x'.repeat(120), internal_note: '不应公开的备注' },
  sources: [
    { name: 'OpenAlex', url: 'https://openalex.org/W123', ingested_at: item.updated_at },
    { name: '同名来源', url: null, ingested_at: item.updated_at },
    { name: '同名来源', url: 'javascript:void(0)', ingested_at: item.updated_at },
  ],
}

async function fits(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
}

for (const width of [1366, 390]) {
  test('检索条件、来源和学者门户往返 ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
    await page.route('**/api/statistics', r => r.fulfill({ status: 503 }))
    await page.route('**/api/achievements?*', r => r.fulfill({ json: { total: 11, items: [item] } }))
    await page.route('**/api/achievements/17', r => r.fulfill({ json: detail }))
    await page.route('**/api/scholars/21', r => r.fulfill({ json: profile }))
    await page.goto('/?q=治理&year=2025&open_access=OPEN&sort=oldest&page=2')
    await page.locator('.result-card h2 a').click()
    await expect(page.getByText(detail.abstract)).toBeVisible()
    await expect(page.getByText('不应公开的备注')).toHaveCount(0)
    await expect(page.locator('.provenance a')).toHaveCount(1)
    await expect(page.locator('.provenance a')).toHaveAttribute('href', 'https://openalex.org/W123')
    await expect(page.getByText('暂无可用来源链接')).toHaveCount(2)
    await fits(page)
    await page.getByRole('link', { name: profile.name }).click()
    await expect(page.getByText('认领此门户')).toBeVisible()
    await page.getByRole('button', { name: /专利/ }).click()
    await expect(page.getByText('暂无该类型的公开成果')).toBeVisible()
    await page.getByRole('button', { name: /论文/ }).click()
    await expect(page.locator('.result-card')).toHaveCount(1)
    await fits(page)
    await page.getByRole('link', { name: '成果详情' }).click()
    await page.getByRole('link', { name: '返回成果发现' }).click()
    await expect(page.getByLabel('检索关键词')).toHaveValue('治理')
    await expect(page.getByLabel('开始年份')).toHaveValue('2025')
    await expect(page.getByLabel('全文获取')).toHaveValue('OPEN')
    await expect(page.getByLabel('排序')).toHaveValue('oldest')
    await expect(page.getByText('第 2 页')).toBeVisible()
    await fits(page)
  })
}

test('门户不可用时允许重试，仅获授权的学者能看到维护入口', async ({ page }) => {
  await page.route('**/api/auth/me', r => r.fulfill({ json: { account: { role: 'SCHOLAR' } } }))
  let attempts = 0
  await page.route('**/api/scholars/21', r => ++attempts === 1
    ? r.fulfill({ status: 404, json: { detail: '门户未公开' } })
    : r.fulfill({ json: { ...profile, claimed: true, items: [] } }))
  await page.route('**/api/me/portals', r => r.fulfill({ json: { items: [{ id: '905' }] } }))
  await page.goto('/scholars/21')
  await expect(page.getByRole('alert')).toContainText('门户未公开')
  await page.getByText('重试').click()
  await expect(page.getByText('编辑个人资料')).toHaveAttribute('href', '/account/portals/905')
  await expect(page.getByText('认领此门户')).toHaveCount(0)
  await expect(page.getByText('暂无公开成果')).toBeVisible()
  await page.route('**/api/me/portals', r => r.fulfill({ json: { items: [{ id: '21' }] } }))
  const grant = page.waitForResponse('**/api/me/portals')
  await page.reload()
  await grant
  await expect(page.getByText('已认领')).toBeVisible()
  await expect(page.getByText('编辑个人资料')).toHaveCount(0)
})

test('管理员导航接入真实采集列表，普通用户无法访问', async ({ page }) => {
  test.skip(process.env.VITE_COLLECTION_TASKS !== 'true' || !process.env.AASP_E2E_PASSWORD,
    '需要在已挂载采集模块的隔离环境启用 VITE_COLLECTION_TASKS 与测试账号')
  for (const role of ['USER', 'ADMIN']) {
    await page.goto('/login')
    await page.getByLabel('用户名', { exact: true }).fill(process.env['AASP_E2E_' + role]!)
    await page.getByLabel('密码', { exact: true }).fill(process.env.AASP_E2E_PASSWORD!)
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await expect(page).toHaveURL(/\/account$/)
    const link = page.getByRole('link', { name: '采集任务', exact: true })
    if (role === 'USER') {
      await expect(link).toHaveCount(0)
      await page.goto('/admin/collection-tasks')
      await expect(page).toHaveURL(/\/forbidden$/)
      expect((await page.request.get('/api/admin/collection-tasks')).status()).toBe(403)
      await page.getByText('退出登录').click()
      await expect(page).toHaveURL(/\/$/)
    } else {
      const list = page.waitForResponse('**/api/admin/collection-tasks')
      await link.click()
      expect((await list).status()).toBe(200)
      await expect(page.getByRole('heading', { name: '采集任务管理' })).toBeVisible()
    }
  }
})
