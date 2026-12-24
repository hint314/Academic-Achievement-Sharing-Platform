import { test, expect, type Page } from '@playwright/test'

test.skip(!process.env.AASP_E2E_PASSWORD, '需要隔离测试库')

async function login(page: Page, name: string) {
  await page.goto('/login')
  await page.getByLabel('用户名', { exact: true }).fill(name)
  await page.getByLabel('密码', { exact: true }).fill(process.env.AASP_E2E_PASSWORD!)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/account$/)
}

test('移动端筛选、学者检索和合作统计', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByText('按机构或来源筛选').click()
  await page.getByLabel('数据来源', { exact: true }).fill('OpenAlex')
  await page.getByText('应用条件').click()
  await expect(page).toHaveURL(/source=OpenAlex/)
  await page.getByText('按姓名查找学者').click()
  await page.getByLabel('学者姓名').fill('Fixture Researcher')
  await page.getByText('检索学者').click()
  await page.locator('.finder a').first().click()
  await expect(page).toHaveURL(/scholars\/\d+.*source=OpenAlex/)
  await page.getByText('查看学者合作网络').click()
  await expect(page.getByText(/其中 1 项为模拟数据/)).toBeVisible()
  await expect(page.getByText(/样本不足，当前没有/)).toBeVisible()
  expect(await page.evaluate(() => document.body.scrollWidth <= innerWidth)).toBeTruthy()
})

test('学者提交补录线索后管理员独立受理', async ({ page, browser }) => {
  await login(page, process.env.AASP_E2E_SCHOLAR!)
  await page.getByText('查看门户授权').first().click()
  await page.getByText('管理成果与查看申请').click()
  await expect(page.getByText('暂无申请记录')).toBeVisible()
  await page.getByLabel('申请类型').selectOption('NEW')
  await page.getByLabel('说明与依据').fill('测试补录线索，仅用于隔离库')
  await page.getByText('提交成果申请').click()
  await expect(page.locator('.requests article')).toContainText('待审核')
  const admin = await browser.newPage()
  try {
    await login(admin, process.env.AASP_E2E_ADMIN!)
    await admin.goto('/admin/reviews')
    await admin.getByText('审核学者成果申请').click()
    await admin.locator('.requests textarea').fill('等待来源核实')
    await admin.getByText('受理线索', { exact: true }).click()
    await expect(admin.getByText('暂无待审申请')).toBeVisible()
    await page.getByText('刷新申请').click()
    await expect(page.locator('.requests article')).toContainText('线索已受理')
    await admin.getByLabel('办理阶段').selectOption('ACCEPTED')
    const response = await admin.request.get('/api/achievements?q=browser%20fixture%20paper')
    const work = (await response.json()).items[0]
    const input = admin.getByLabel('已入库的公开成果编号')
    await input.fill(work.id)
    await admin.getByText('预览并核对成果').click()
    await expect(admin.locator('.requests h3')).toContainText(work.title)
    await admin.getByLabel('办理依据（申请人可见）').fill('确认已公开并关联')
    const finish = admin.getByText('确认入库并办结')
    await expect(finish).toBeEnabled()
    await input.fill('999999')
    await expect(finish).toBeDisabled()
    await input.fill(work.id)
    await admin.getByText('预览并核对成果').click()
    await finish.click()
    await expect(admin.getByText('此阶段暂无记录')).toBeVisible()
    await admin.getByLabel('办理阶段').selectOption('FINISHED')
    await expect(admin.locator('.requests article')).toContainText('确认已公开并关联')
  } finally { await admin.close() }
  await page.getByText('刷新申请').click()
  await expect(page.locator('.requests article')).toContainText('已核实办结')
  await page.locator('.requests article a').click()
  await expect(page.locator('h1')).toContainText('AASP browser fixture paper')
})

test('摘要按字面高亮并保留纯文本', async ({ page }) => {
  await page.route('**/api/achievements/123', route => route.fulfill({ json: {
    id: '123', title: '研究案例', achievement_type: 'paper', year: 2025,
    abstract: '<img src=x>C++ 与 c++', authors: [], sources: [], type_details: {},
    version: '1', open_access_status: 'OPEN', updated_at: '2026-12-01T12:00:00Z',
  } }))
  await page.goto('/achievements/123?q=C%2B%2B')
  await expect(page.locator('.bio-text mark')).toHaveText(['C++', 'c++'])
  await expect(page.locator('.bio-text img')).toHaveCount(0)
})
