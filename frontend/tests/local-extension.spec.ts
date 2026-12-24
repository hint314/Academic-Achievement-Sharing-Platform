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

test('管理员维护分类、拦截循环并关联辅助领域', async ({ page }) => {
  await login(page, process.env.AASP_E2E_ADMIN!)
  await page.goto('/admin/reviews')
  await page.getByText('领域管理与成果导入').click()
  const panel = page.locator('.catalog')
  await panel.getByLabel('领域名称').fill('交叉领域')
  await panel.getByLabel('领域编码').fill('LOCAL-CROSS')
  await panel.getByLabel('别名').fill('跨学科')
  await panel.getByRole('button', {name: '保存领域', exact:true}).click()
  const status = panel.getByRole('status')
  await expect(status).toContainText('已保存领域')
  const id = (await status.innerText()).split('#')[1]!
  await panel.getByLabel('上级编号').fill(id)
  await panel.getByRole('button', {name: '保存领域', exact:true}).click()
  await expect(panel.getByRole('alert')).toContainText('自身')
  const response = await page.request.get('/api/achievements?q=browser%20fixture%20paper')
  const work = (await response.json()).items[0]
  await panel.getByLabel('成果编号', { exact: true }).fill(work.id)
  await panel.getByText('读取成果').click()
  await panel.getByLabel('辅助领域编号').fill(id)
  await panel.getByText('保存辅助领域').click()
  await expect(status).toContainText('已保存辅助领域')
  await panel.getByText('学者消歧与历史决定').click()
  await expect(panel.getByText('当前页暂无署名记录')).toBeVisible()
  await panel.getByLabel('登记来源').selectOption({ label: '专利隔离样本 · https://patents.google.com/' })
  await panel.getByLabel('公开元数据 JSON').fill(JSON.stringify([{
    kind: 'patent', title: 'Method for node ranking in a linked database', external_id: 'US6285999B1',
    year: 2001, number: 'US 6285999 B1', venue: 'US', url: 'https://patents.google.com/patent/US6285999B1/en',
    contributors: [{ name: 'Lawrence Page' }],
  }]))
  await panel.getByText('导入并检查重复').click()
  await expect(panel.getByText(/US6285999B1 · 已发布/)).toBeVisible()
  await panel.getByText('导入并检查重复').click()
  await expect(panel.getByText(/US6285999B1 · 无变化/)).toBeVisible()
  await page.goto('/')
  await page.getByRole('link', { name: /跨领域检索/ }).click()
  await page.getByLabel('查询辅助领域').fill('跨学科')
  await page.getByText('查找分类').click()
  await page.getByLabel('主辅领域选项').selectOption(id)
  await page.getByText('应用条件').click()
  await expect(page).toHaveURL(/include_secondary=true/)
  await page.getByRole('link', {name: work.title}).click()
  await expect(page.locator('.metadata')).toContainText('交叉领域')
  await page.getByRole('link', { name: '返回成果发现' }).click()
  await expect(page.getByLabel('主辅领域选项')).toHaveValues([id])
})

test('跨领域翻页保留重复编号和筛选条件', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/api/fields?*', r => r.fulfill({json: []}))
  await page.route('**/api/achievements?*', r => r.fulfill({json: {items: [], total: 12}}))
  await page.goto('/?include_secondary=true&field_id=21&field_id=34&q=example')
  await expect(page.getByLabel('主辅领域选项')).toHaveValues(['21','34'])
  const next = page.waitForRequest(request => request.url().includes('/api/achievements?') && request.url().includes('page=2'))
  await page.getByRole('button', {name:'下一页'}).click()
  const params = new URL((await next).url()).searchParams
  expect(params.getAll('field_id')).toEqual(['21','34'])
  expect(params.get('q')).toBe('example')
  await page.getByRole('link', {name:'返回主领域检索'}).click()
  await expect(page).not.toHaveURL(/include_secondary/)
  await expect(page).toHaveURL(/field_id=21&field_id=34/)
})
