import { test, expect, type Page } from '@playwright/test'
import { join } from 'node:path'

const password = process.env.AASP_E2E_PASSWORD ?? ''
const admin = process.env.AASP_E2E_ADMIN ?? ''
const user = process.env.AASP_E2E_USER ?? ''
const scholar = process.env.AASP_E2E_SCHOLAR ?? ''
const output = process.env.AASP_QA_OUTPUT

async function login(page: Page, name: string) {
  await page.goto('/login')
  await page.getByLabel('用户名', { exact: true }).fill(name)
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/account$/)
}

test.describe('accounts and permissions on isolated fixtures', () => {
  test.skip(!password || !admin || !user || !scholar, 'Run scripts/test-browser.py to provide an isolated database and fixtures.')

  test('registration, reload, protected routes and logout on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/account')
    await expect(page).toHaveURL(/\/login\?next=/)
    if (output) await page.screenshot({ path: join(output, 'login-mobile.png'), fullPage: true })
    await page.getByRole('link', { name: '创建账号', exact: true }).click()
    await expect(page.getByRole('heading', { name: '创建账号', exact: true })).toBeVisible()
    await page.getByLabel('用户名', { exact: true }).fill('browser_registered')
    await page.getByLabel('密码', { exact: true }).fill(password)
    await page.getByLabel('确认密码', { exact: true }).fill(password + 'wrong')
    await page.getByRole('button', { name: '注册并登录' }).click()
    await expect(page.getByRole('alert')).toHaveText('两次输入的密码不一致')
    await page.getByLabel('确认密码', { exact: true }).fill(password)
    await page.getByRole('button', { name: '注册并登录' }).click()
    await expect(page).toHaveURL(/\/account$/)
    await expect(page.getByText('普通用户', { exact: true })).toBeVisible()
    await page.reload()
    await expect(page.getByRole('heading', { name: '我的账号' })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
    expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([])
    await page.goto('/admin/accounts')
    await expect(page.getByRole('heading', { name: '没有访问权限' })).toBeVisible()
    expect((await page.request.get('/api/admin/accounts')).status()).toBe(403)
    await page.getByRole('button', { name: '退出登录', exact: true }).click()
    await expect(page.getByRole('link', { name: '登录', exact: true })).toBeVisible()
    expect((await page.request.get('/api/auth/me')).status()).toBe(401)
    await page.goto('/account')
    await expect(page).toHaveURL(/\/login\?next=/)
  })

  test('wrong password and external redirect are handled safely', async ({ page }) => {
    await page.goto('/login?next=https://attacker.example')
    await page.getByLabel('用户名', { exact: true }).fill(user)
    await page.getByLabel('密码', { exact: true }).fill('incorrect-password')
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('用户名或密码错误')
    await page.getByLabel('密码', { exact: true }).fill(password)
    await page.getByRole('button', { name: '登录', exact: true }).click()
    await expect(page).toHaveURL(/\/account$/)
  })

  test('administrator disables sessions and re-enables a user', async ({ page, browser, baseURL }) => {
    const userContext = await browser.newContext({ baseURL })
    const userPage = await userContext.newPage()
    try {
      await login(userPage, user)
      await login(page, admin)
      await page.getByRole('link', { name: '账号管理', exact: true }).click()
      const row = page.getByRole('article', { name: user, exact: true })
      await row.getByRole('button', { name: '停用', exact: true }).click()
      await page.getByLabel('操作原因').fill('浏览器测试验证停用')
      await page.getByRole('button', { name: '确认停用', exact: true }).click()
      await expect(row.getByText('已停用', { exact: true })).toBeVisible()
      await userPage.reload()
      await expect(userPage).toHaveURL(/\/login\?next=/)
      expect((await userPage.request.get('/api/auth/me')).status()).toBe(401)
      await row.getByRole('button', { name: '启用', exact: true }).click()
      await page.getByLabel('操作原因').fill('浏览器测试恢复账号')
      await page.getByRole('button', { name: '确认启用', exact: true }).click()
      await expect(row.getByText('正常', { exact: true })).toBeVisible()
      expect((await userPage.request.get('/api/auth/me')).status()).toBe(401)
      await login(userPage, user)
      if (output) await page.screenshot({ path: join(output, 'admin-desktop.png'), fullPage: true })
      await page.setViewportSize({ width: 390, height: 844 })
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
      if (output) await page.screenshot({ path: join(output, 'admin-mobile.png'), fullPage: true })
    } finally { await userContext.close() }
  })

  test('scholar sees their grant and cannot open another private portal', async ({ page }) => {
    await login(page, scholar)
    await expect(page.getByText('学者', { exact: true })).toBeVisible()
    await page.getByRole('link', { name: '编辑个人资料', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Fixture Researcher', exact: true })).toBeVisible()
    await page.goto('/account/portals/' + process.env.AASP_E2E_OTHER_PORTAL)
    await expect(page.getByRole('alert')).toHaveText('你没有此门户的维护授权')
    await expect(page.getByText('Other Fixture Scholar')).toHaveCount(0)
  })
})

test.describe('管理员目录弱网回归', () => {
  test.skip(!admin || !user || !password)
  // 四个只读用例复用一次隔离库登录，仅在内存中传递，避免消耗重复登录配额。
  let session: Awaited<ReturnType<import('@playwright/test').BrowserContext['storageState']>>
  test.beforeAll(async ({browser,baseURL}) => {
    const page = await browser.newPage({baseURL})
    try {
      await login(page, admin)
      session = await page.context().storageState()
    } finally { await page.close() }
  })
  test.beforeEach(async ({context}) => { await context.addCookies(session.cookies) })

  for (const width of [320, 1440]) {
    test('账号检索、启停筛选和断网恢复 ' + width, async ({page}) => {
      await page.setViewportSize({width,height:844})
      await page.goto('/admin/accounts')
      const input = page.getByRole('searchbox', {name:'登录账号'})
      await input.fill(user)
      await page.route('**/api/admin/accounts?*', r=>r.abort('internetdisconnected'), {times:1})
      await input.press('Enter')
      await expect(page.getByRole('alert')).toContainText('网络连接中断')
      await expect(input).toHaveValue(user)
      await page.getByRole('button',{name:'重新加载'}).click()
      const row = page.getByRole('article',{name:user,exact:true})
      await expect(row).toBeVisible()
      await expect(page.getByRole('article')).toHaveCount(1)
      await row.getByRole('button',{name:'停用'}).click()
      await expect(page.getByLabel('操作原因')).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(row.getByRole('button',{name:'停用'})).toBeFocused()
      await page.getByLabel('账号状态').selectOption('false')
      await expect(page.getByText(/没有匹配的账号/)).toBeVisible()
      await page.getByText('重置',{exact:true}).click()
      await expect(row).toBeVisible()
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width)
    })

    test('认领审核延迟、失败重试与无障碍名称 ' + width, async ({page}) => {
      await page.setViewportSize({width,height:844})
      await page.goto('/admin/claims')
      const input = page.getByRole('searchbox',{name:'检索认领申请'})
      await input.fill('Fixture Researcher')
      await page.route('**/api/admin/claims?*', async route=>{
        await new Promise(resolve=>setTimeout(resolve,800))
        await route.fulfill({status:503,json:{detail:'服务暂不可用'}})
      },{times:1})
      await input.press('Enter')
      await expect(page.getByText('正在读取申请…')).toBeVisible()
      await expect(page.getByRole('button',{name:'查询'})).toBeDisabled()
      await expect(page.getByRole('alert')).toHaveText('服务暂不可用')
      const request = page.waitForRequest(r=>new URL(r.url()).searchParams.get('q')==='Fixture Researcher')
      await page.getByText('刷新列表').click()
      await request
      await expect(page.getByText('Fixture Researcher',{exact:true}).first()).toBeVisible()
      const snapshot = await page.locator('main').ariaSnapshot()
      expect(snapshot).toContain('检索认领申请')
      expect(snapshot).toContain('申请状态')
      await input.fill('%')
      await input.press('Enter')
      await expect(page.getByText(/暂无符合条件/)).toBeVisible()
      await page.getByText('重置',{exact:true}).click()
      await expect(input).toHaveValue('')
      expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(width)
    })
  }
})
