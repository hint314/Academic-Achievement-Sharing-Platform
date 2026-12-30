import { test, expect, type Page, type Locator } from '@playwright/test'
import { existsSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const { accounts, ids } = JSON.parse(process.env.REVIEW_FIXTURE!)
const output = process.env.AASP_QA_OUTPUT!
const sync = process.env.REVIEW_SYNC!
const path = '/admin/reviews'
const row = (page: Page, id: number) => page.getByRole('article', { name: '复核记录 ' + id, exact: true })
const button = (el: Locator, name: string) => el.getByRole('button', { name, exact: true })
const approve = '批准并合并来源', reject = '驳回并保留原版'

async function prepare(el: Locator, action: string, reason: string) {
  await button(el, '查看详情').click()
  await el.getByLabel('复核说明').fill(reason)
  await button(el, action).click()
  await expect(button(el, '确认' + action)).toBeVisible()
}

async function submit(page: Page, id: number, action: string, version: string, status: number) {
  const response = page.waitForResponse(r => r.url().endsWith(path + '/' + id + '/actions') && r.request().method() === 'POST')
  await button(row(page, id), '确认' + action).click()
  const r = await response
  expect(r.status()).toBe(status)
  expect(r.request().postDataJSON().expected_version).toBe(version)
  if (status === 409) await expect(page.getByText(/记录已经变化，页面已刷新/)).toBeVisible()
}

async function capture(page: Page, filename: string) {
  await page.screenshot({ path: join(output, filename + '.png'), fullPage: true,
    maskColor: '#586760',
    mask: [page.locator('.account-link, .detail a'), page.locator('.detail span').filter({ hasText: /来源标识|复核人|https/ })] })
}

test('真实成果复核、并发冲突和刷新持久化', async ({ browser, baseURL }) => {
  const requests: string[] = []
  const deniedRequests: string[] = []
  async function session(index: number) {
    const page = await browser.newPage({ baseURL })
    const { login_name, password } = accounts[index]
    const headers = { 'X-AASP-Client': 'web' }
    const login = await page.request.post('/api/auth/login', { headers, data: { login_name, password } })
    expect(login.status()).toBe(200)
    page.on('response', r => {
      if (r.url().endsWith('/actions')) requests.push(r.request().postDataJSON().action + ' ' + r.status())
    })
    await page.goto(path)
    if (index === 2) {
      await expect(page).toHaveURL(/forbidden/)
      const read = await page.request.get('/api' + path)
      expect(read.status()).toBe(403)
      const denied = await page.request.post('/api' + path + '/' + ids[0] + '/actions', {
        headers: { ...headers, 'X-CSRF-Token': (await login.json()).csrf_token },
        data: { command_key: 'denied-review-action', expected_version: '1', action: 'approve', reason: '普通用户不应获准' },
      })
      expect(denied.status()).toBe(403)
      deniedRequests.push('GET ' + read.status(), 'POST ' + denied.status())
      await capture(page, '01-denied')
    }
    return page
  }
  const user = await session(2)
  const a = await session(0), b = await session(1)
  const [one, two] = ids
  await prepare(row(a, one), approve, '核对标识一致')
  await prepare(row(b, one), reject, '旧版本拒绝请求')
  await submit(a, one, approve, '1', 200)
  await submit(b, one, reject, '1', 409)
  await expect(row(b, one).locator('.badge')).toHaveText('已批准')
  await expect(row(b, one).getByLabel('复核说明')).toHaveCount(0)
  await capture(b, '02-conflict')
  const second = row(b, two)
  await prepare(second, reject, '保留原始题名')
  writeFileSync(join(sync, 'advance'), '')
  await expect.poll(() => existsSync(join(sync, 'ready'))).toBe(true)
  await submit(b, two, reject, '1', 409)
  await expect(button(second, '确认' + reject)).toHaveCount(0)
  await capture(b, '03-pending-conflict')
  await second.getByLabel('复核说明').fill('核对新版后保留原题名')
  await button(second, reject).click()
  await expect(second).toContainText('预期版本 2')
  await capture(b, '03-reconfirm')
  await submit(b, two, reject, '2', 200)
  await expect(second.locator('.badge')).toHaveText('已驳回')
  await a.reload()
  await expect(a.getByRole('button', { name:'复核队列', pressed:true })).toBeVisible()
  await expect(a.getByText('当前筛选下没有复核记录。', { exact:true })).toBeVisible()
  await a.getByLabel('复核状态').selectOption('')
  for (const [id, status, reason] of [[one, '已批准', '核对标识一致'], [two, '已驳回', '核对新版后保留原题名']]) {
    const item = row(a, id)
    await expect(item.locator('.badge')).toHaveText(status)
    await button(item, '查看详情').click()
    await expect(item).toContainText(reason)
    await capture(a, status)
  }
  expect(requests).toEqual(['approve 200', 'reject 409', 'reject 409', 'reject 200'])
  writeFileSync(join(output, 'requests.json'), JSON.stringify({ user: deniedRequests, admin: requests }, null, 2))
  await Promise.all([user.close(), a.close(), b.close()])
})
