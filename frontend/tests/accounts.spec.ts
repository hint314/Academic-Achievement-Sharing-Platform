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
