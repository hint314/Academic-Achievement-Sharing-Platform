import { test, expect, type Page } from '@playwright/test'
import { join } from 'node:path'

const password = process.env.AASP_E2E_PASSWORD ?? ''
const user = process.env.AASP_E2E_USER ?? ''
const admin = process.env.AASP_E2E_ADMIN ?? ''
const scholar = process.env.AASP_E2E_CLAIM_SCHOLAR ?? ''
const withdrawalScholar = process.env.AASP_E2E_WITHDRAW_SCHOLAR ?? ''
const output = process.env.AASP_QA_OUTPUT

async function login(page: Page, username: string) {
  await page.goto('/login')
  await page.getByLabel('用户名', { exact: true }).fill(username)
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/account$/)
}

async function submit(page: Page, id: string) {
  await page.goto('/scholars/' + id)
  await page.getByRole('link', { name: '认领此门户', exact: true }).click()
  await page.getByLabel('所属机构', { exact: true }).fill('QA University')
  await page.getByLabel('联系邮箱', { exact: true }).fill('private-browser@university.example')
  await page.getByLabel('认领说明', { exact: true }).fill('我在此机构从事相关研究，以下机构页面可用于核验身份与成果关联。')
  const links = page.locator('#claim-links')
  await links.fill('不合法的地址')
  await page.getByRole('button', { name: '提交认领申请', exact: true }).click()
  await expect(links).toHaveAttribute('aria-invalid','true')
  await expect(page.locator('#claim-links-validation')).toBeVisible()
  await page.getByLabel('证明链接', { exact: true }).fill('https://university.example/staff/fixture')
  await page.getByRole('button', { name: '提交认领申请', exact: true }).click()
  await expect(page.getByTestId('claim-state')).toHaveText('待验证')
}

async function decide(page: Page, action: string, reason: string) {
  await page.getByRole('button', { name: action, exact: true }).click()
  await page.getByLabel(action === '要求补件' ? '补件要求' : '处理意见', { exact: true }).fill(reason)
  await page.getByLabel('内部备注（仅管理员可见）', { exact: true }).fill('PRIVATE-BROWSER-REVIEW')
  await page.getByRole('button', { name: '确认' + action, exact: true }).click()
}

test.describe('claim workflow on isolated data', () => {
  test.skip(!password || !scholar || !withdrawalScholar, 'Use scripts/test-browser.py for isolated claim fixtures.')

  test('claim, supplement, verify, approve and maintain a portal', async ({ page, browser, baseURL }) => {
    const ownerContext = await browser.newContext({ baseURL })
    const owner = await ownerContext.newPage()
    try {
      await login(owner, user)
      await submit(owner, scholar)
      const claimId = new URL(owner.url()).pathname.split('/').at(-1)
      await login(page, admin)
      await page.getByRole('link', { name: '认领审核', exact: true }).click()
      await page.getByLabel('申请状态').selectOption('PENDING_VERIFICATION')
      await page.getByRole('link', { name: '查看申请', exact: true }).click()
      await expect(page).toHaveURL(new RegExp('/admin/claims/' + claimId + '$'))
      await decide(page, '要求补件', '请补充机构主页与成果署名的关联说明')
      await expect(page.getByText('待补充材料', { exact: true })).toBeVisible()
      await expect(page.getByRole('button', { name: '验证通过', exact: true })).toBeDisabled()
      await owner.getByRole('button', { name: '刷新申请', exact: true }).click()
      await expect(owner.getByText('待补充材料', { exact: true })).toBeVisible()
      await owner.getByLabel('补充说明', { exact: true }).fill('补充机构人员主页，并说明论文署名与该身份之间的对应关系。')
      await owner.locator('#supplement-links').fill('http://example.org')
      await owner.getByRole('button', { name: '提交补充材料', exact: true }).click()
      await expect(owner.locator('#supplement-links-validation')).toContainText('HTTPS')
      await owner.getByLabel('补充证明链接', { exact: true }).fill('https://university.example/verified-profile')
      await owner.getByRole('button', { name: '提交补充材料', exact: true }).click()
      await expect(owner.getByRole('heading', { name: '材料版本 2', exact: true })).toBeVisible()
      await page.getByRole('button', { name: '刷新申请', exact: true }).click()
      await decide(page, '验证通过', '已人工核对机构主页、身份与成果署名')
      await expect(page.getByTestId('claim-state')).toHaveText('待审核')
      await decide(page, '审核通过', '证据一致，批准门户维护权限')
      await expect(page.getByTestId('claim-state')).toHaveText('已通过')
      if (output) await page.screenshot({ path: join(output, 'claim-approved-desktop.png'), fullPage: true })
      await owner.getByRole('button', { name: '刷新申请', exact: true }).click()
      await expect(owner.getByTestId('claim-state')).toHaveText('已通过')
      await expect(owner.getByText('PRIVATE-BROWSER-REVIEW', { exact: false })).toHaveCount(0)
      await owner.getByRole('link', { name: '维护获授权的门户', exact: true }).click()
      await owner.getByLabel('公开简介', { exact: true }).fill('审批通过后维护的公开学者简介。')
      await owner.getByLabel('研究兴趣', { exact: true }).fill('软件设计、数据治理')
      await owner.getByLabel('个人主页', { exact: true }).fill('https://university.example/home')
      await owner.getByRole('button', { name: '保存门户信息', exact: true }).click()
      await expect(owner.getByRole('status')).toHaveText('门户信息已保存')
      await owner.setViewportSize({ width: 390, height: 844 })
      expect(await owner.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
      if (output) await owner.screenshot({ path: join(output, 'portal-edit-mobile.png'), fullPage: true })
      await owner.getByRole('link', { name: '查看公开门户', exact: true }).click()
      await expect(owner.getByText('审批通过后维护的公开学者简介。', { exact: true })).toBeVisible()
      await expect(owner.getByText('已认领', { exact: true })).toBeVisible()
      await expect(owner.getByText('private-browser@university.example', { exact: false })).toHaveCount(0)
      const publicData = await (await owner.request.get('/api/scholars/' + scholar)).text()
      expect(publicData).not.toContain('PRIVATE-BROWSER-REVIEW')
      expect(publicData).not.toContain('private-browser@university.example')
    } finally { await ownerContext.close() }
  })

  test('applicant can withdraw an unfinished application', async ({ page }) => {
    await login(page, user)
    await submit(page, withdrawalScholar)
    const withdraw = page.getByRole('button', { name: '撤回申请', exact: true })
    await withdraw.click()
    await expect(page.locator('dialog:modal')).toBeVisible()
    await expect(page.getByRole('button', { name: '取消', exact: true })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(withdraw).toBeFocused()
    await withdraw.click()
    await page.getByRole('button', { name: '确认撤回申请', exact: true }).click()
    await expect(page.getByTestId('claim-state')).toHaveText('已撤回')
    await expect(page.getByRole('heading', { name: '补充材料', exact: true })).toHaveCount(0)
    await page.goto('/scholars/' + withdrawalScholar)
    await expect(page.getByRole('link', { name: '认领此门户', exact: true })).toBeVisible()
  })
})
