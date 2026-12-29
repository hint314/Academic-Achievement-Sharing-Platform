import { expect, test } from '@playwright/test'

test('手机端修改本人密码并重新登录', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  let loggedIn = true
  let attempts = 0
  await page.route('**/api/auth/me', r => loggedIn
    ? r.fulfill({ json: { account: { id: '12', login_name: 'reader', role: 'USER' }, csrf_token: 'csrf-test' } })
    : r.fulfill({ status: 401 }))
  await page.route('**/api/me/portals', r => r.fulfill({ json: { items: [] } }))
  await page.route('**/api/auth/password', async r => {
    expect(r.request().headers()['x-csrf-token']).toBe('csrf-test')
    attempts++
    if (attempts === 1) return r.fulfill({ status: 422, json: { detail: '当前密码不正确' } })
    expect(r.request().postDataJSON()).toEqual({ current_password: 'previous-test', new_password: 'different-test' })
    loggedIn = false
    await r.fulfill({ json: { message: '已修改' } })
  })
  await page.goto('/account')
  await page.getByRole('button', { name: '修改密码' }).click()
  const dialog = page.getByRole('dialog')
  const confirm = dialog.getByRole('button', { name: '确认修改' })
  await dialog.getByLabel('当前密码').fill('incorrect-test')
  await dialog.getByLabel('新密码', { exact: true }).fill('different-test')
  await dialog.getByLabel('确认新密码').fill('other')
  await confirm.click()
  await expect(dialog.getByRole('alert')).toContainText('不一致')
  expect(attempts).toBe(0)
  await dialog.getByLabel('确认新密码').fill('different-test')
  await confirm.click()
  await expect(dialog.getByRole('alert')).toHaveText('当前密码不正确')
  await dialog.getByLabel('当前密码').fill('previous-test')
  await confirm.click()
  await expect(page).toHaveURL(/\/login\?next=/)
  await expect(page.getByRole('status')).toContainText('密码已修改')
})
