import { test, expect } from '@playwright/test'

test('模拟数据联调：检索条件、解读和缓存', async ({ page }) => {
  const live = !!process.env.AASP_AI_FIXTURE
  test.skip(!live && !process.env.AASP_E2E_PASSWORD, '仅在隔离库中运行')
  const topic = live ? '图神经网络' : 'AASP browser fixture'
  if (!live) {
    await page.route('**/api/me/ai/search', route => route.fulfill({
      json:{ q:topic, year_from:2025, year_to:2025, achievement_type:'paper', sort:'newest' },
    }))
    let calls = 0
    await page.route('**/api/me/ai/papers/*', route => route.fulfill({
      contentType:'text/event-stream',
      body:'data: ' + JSON.stringify({ text:'图检索', cached:++calls > 1 }) + '\n\ndata: {"done":true}\n\n',
    }))
  }
  test.setTimeout(90000)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/login')
  await page.getByLabel('用户名', { exact:true }).fill(live ? 'ai_fixture' : process.env.AASP_E2E_USER!)
  await page.getByLabel('密码', { exact:true }).fill(process.env.AASP_AI_FIXTURE || process.env.AASP_E2E_PASSWORD!)
  await page.getByRole('button',{ name:'登录', exact:true }).click()
  await page.waitForURL('**/account')
  await page.goto('/')
  await page.getByRole('button',{ name:/AI 搜索/ }).click()
  await page.getByLabel('AI 检索需求').fill('找2025年题名包含' + topic + '的论文')
  await page.getByRole('button',{ name:'解析条件' }).click()
  await expect(page.locator('.preview')).toContainText(topic,{timeout:20000})
  expect(await page.evaluate(() => document.body.scrollWidth <= innerWidth)).toBeTruthy()
  await page.getByRole('button',{ name:'应用条件并检索' }).click()
  await page.locator('.result-card h2 a').first().click({ timeout:10000 })
  await page.getByRole('button',{ name:'开始解读' }).click()
  await expect(page.getByRole('button',{ name:'收起解读' })).toBeVisible({timeout:40000})
  await expect(page.locator('.output')).toContainText('图')
  await page.reload()
  await page.getByRole('button',{ name:'开始解读' }).click()
  await expect(page.getByText(/已复用本版解读/)).toBeVisible()
})
