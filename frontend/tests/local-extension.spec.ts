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
  const advanced = page.getByRole('button', { name: /年份、全文、机构与来源/ })
  await expect(advanced).toHaveAttribute('aria-expanded', 'false')
  await advanced.click()
  await page.getByLabel('数据来源', { exact: true }).fill('OpenAlex')
  await page.getByRole('button', {name:'应用机构与来源'}).click()
  await expect(page).toHaveURL(/source=OpenAlex/)
  await page.getByRole('link',{name:'找学者'}).click()
  await page.getByLabel('学者姓名').fill('Fixture Researcher')
  await page.getByText('检索学者').click()
  await page.locator('.finder a').first().click()
  await expect(page).toHaveURL(/scholars\/\d+.*source=OpenAlex/)
  await page.getByText('查看学者合作网络').click()
  await expect(page.getByText(/含 1 项模拟数据/)).toBeVisible()
  await expect(page.getByText(/暂无共同成果达到/)).toBeVisible()
  await expect(page.getByText('样本有限，合作次数仅供参考。')).toHaveCount(0)
  expect(await page.evaluate(() => document.body.scrollWidth <= innerWidth)).toBeTruthy()
})

test('学者提交补录线索后管理员独立受理', async ({ page, browser }) => {
  await login(page, process.env.AASP_E2E_SCHOLAR!)
  await page.getByText('编辑个人资料').first().click()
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
    await admin.route('**/api/me/portal-requests?*', route => route.abort(), { times: 1 })
    await admin.getByText('受理线索', { exact: true }).click()
    await expect(admin.locator('.requests [role="status"]')).toContainText('申请已处理')
    await expect(admin.locator('.requests [role="alert"]')).toContainText('刷新申请')
    await expect(admin.locator('.requests article')).toHaveCount(0)
    await admin.getByText('刷新申请', { exact: true }).click()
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
    await admin.route('**/api/admin/portal-requests/*/resolve', route =>
      route.fulfill({ status: 409, json: { detail: '成果版本已更新' } }), { times: 1 })
    await finish.click()
    await expect(admin.locator('.requests [role="alert"]')).toContainText('成果版本已更新')
    await expect(finish).toBeDisabled()
    await expect(admin.locator('.requests h3')).toHaveCount(0)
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
  await panel.getByText('成果辅助领域与来源撤销').click()
  await panel.getByLabel('成果编号', { exact: true }).fill(work.id)
  await panel.getByText('读取成果').click()
  await panel.getByLabel('辅助领域编号').fill(id)
  await panel.getByText('保存辅助领域').click()
  await expect(status).toContainText('已保存辅助领域')
  await panel.getByText('学者消歧与历史决定').click()
  await expect(panel.getByText('当前页暂无署名记录')).toBeVisible()
  await panel.getByText('按来源导入').click()
  await panel.getByLabel('公开元数据 JSON').fill('[{')
  await expect(panel.getByText(/JSON 格式有误/)).toBeVisible()
  await expect(panel.getByText('导入并检查重复')).toBeDisabled()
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
  await page.getByText(/全部领域/).click()
  await page.getByRole('button', {name:'包含交叉研究'}).click()
  await page.getByLabel('搜索领域').fill('跨学科')
  await page.getByRole('checkbox', {name:/交叉领域/}).check()
  await expect(page).toHaveURL(new RegExp('field_id=' + id))
  await expect(page).toHaveURL(/include_secondary=true/)
  await page.getByRole('link', {name: work.title}).click()
  await expect(page.locator('.metadata')).toContainText('交叉领域')
  await page.getByRole('link', { name: '返回成果发现' }).click()
  await expect(page.getByRole('button',{name:'包含交叉研究'})).toHaveAttribute('aria-pressed','true')
})

test('跨领域翻页保留重复编号和筛选条件', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/api/fields?*', r => r.fulfill({json: []}))
  await page.route('**/api/achievements?*', r => r.fulfill({json: {items: [], total: 12}}))
  await page.goto('/?include_secondary=true&field_id=21&field_id=34&q=example')
  await expect(page.getByRole('button',{name:/已选领域 · 2/})).toBeVisible()
  const next = page.waitForRequest(request => request.url().includes('/api/achievements?') && request.url().includes('page=2'))
  await page.getByRole('button', {name:'下一页'}).click()
  const params = new URL((await next).url()).searchParams
  expect(params.getAll('field_id')).toEqual(['21','34'])
  expect(params.get('q')).toBe('example')
  await page.getByRole('button', {name:'仅主要领域'}).click()
  await expect(page).not.toHaveURL(/include_secondary/)
  await expect(page).toHaveURL(/field_id=21&field_id=34/)
})

test('真实来源复核：驳回题名修订、批准重复来源并核对公开详情与审计', async ({ page }) => {
  await login(page, process.env.AASP_E2E_ADMIN!)
  await page.goto('/admin/reviews')
  for (const step of [
    { title: 'AASP pending title correction', button: '驳回并保留原版', status: 'REJECTED',
      action: 'ETL_REVIEW_REJECT', reason: '隔离库核对后保留原始题名', sources: 1 },
    { title: 'AASP duplicate DOI', button: '批准并合并来源', status: 'PASSED',
      action: 'ETL_REVIEW_APPROVE', reason: '已核实两条记录的 DOI 相同', sources: 2 },
  ]) {
    const row = page.getByRole('article').filter({ hasText: step.title })
    await row.getByRole('button', { name: '查看详情' }).click()
    await row.getByLabel('复核说明').fill(step.reason)
    await row.getByRole('button', { name: step.button, exact: true }).click()
    const written = page.waitForResponse(r => r.request().method() === 'POST'
      && /\/api\/admin\/reviews\/\d+\/actions$/.test(r.url()))
    await row.getByRole('button', { name: '确认' + step.button, exact: true }).click()
    const response = await written
    expect(response.status()).toBe(200)
    const receipt = await response.json()
    expect(receipt.status).toBe(step.status)
    await expect(row.locator('.result')).toContainText(step.reason)
    await page.reload()
    await page.getByLabel('复核状态').selectOption(step.status)
    await row.getByRole('button', { name: '查看详情' }).click()
    await expect(row.locator('.result')).toContainText(step.reason)
    const detail = await (await page.request.get('/api/admin/reviews/' + receipt.id)).json()
    expect(detail).toMatchObject({ status: step.status, version: receipt.version, review_reason: step.reason })
    const work = await (await page.request.get('/api/achievements/' + detail.current.id)).json()
    expect(work.title).toBe('AASP browser fixture paper')
    expect(work.sources.map((source: { name: string }) => source.name).sort())
      .toEqual(step.sources === 1 ? ['OpenAlex'] : ['DBLP', 'OpenAlex'])
    const audit = await (await page.request.get('/api/admin/audit-logs?page_size=100')).json()
    expect(audit.items.filter((item: { entity_type: string; entity_id: string; action: string }) =>
      item.entity_type === 'etl_review' && item.entity_id === receipt.id && item.action === step.action)).toHaveLength(1)
    await page.getByLabel('复核状态').selectOption('REVIEW_REQUIRED')
  }
})

test('管理员登记手工来源并停用，指标和配置可重读', async ({ page }) => {
  await login(page, process.env.AASP_E2E_ADMIN!)
  await page.goto('/admin/reviews')
  await page.getByText('领域管理与成果导入').click()
  await page.getByText('手工来源与运行监控').click()
  await expect(page.getByText(/累计终态任务/)).toBeVisible()
  const site = '离线验收站' + test.info().repeatEachIndex
  await page.getByLabel('来源名称', { exact: true }).fill(site)
  await page.getByLabel('HTTPS 入口').fill(`https://fixture${test.info().repeatEachIndex}.example/`)
  await page.getByLabel('许可依据').fill('隔离库测试记录')
  await page.getByLabel('许可状态').selectOption('APPROVED')
  await page.getByLabel('启用登记').check()
  await page.getByRole('button', { name: '保存手工来源' }).click()
  const edit = page.getByRole('button', { name: '编辑 ' + site, exact: true })
  await edit.click()
  await expect(page.getByLabel('HTTPS 入口')).toHaveAttribute('readonly', '')
  await page.getByLabel('启用登记').uncheck()
  const saving = page.waitForResponse(r => r.url().endsWith('/manual-sources') && r.request().method() === 'POST', { timeout: 5000 })
  await page.getByRole('button', { name: '保存手工来源' }).click()
  const response = await saving
  expect(response.status(), await response.text()).toBe(200)
  expect(response.request().postDataJSON().enabled).toBe(false)
  await expect(page.locator('.catalog li').filter({ hasText: site })).toContainText('停用')
})
