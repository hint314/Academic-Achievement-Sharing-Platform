import { test, expect } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
})

test('切换登录与注册保留用户名和来源，不带入密码', async ({ page }) => {
  await page.setViewportSize({width: 320, height: 640})
  await page.goto('/login?next=%2Fclaims')
  await page.getByLabel('用户名', {exact:true}).fill('reader')
  const secret = page.getByLabel('密码', {exact:true})
  await secret.fill('test-password')
  await page.getByRole('button', {name:'显示密码'}).click()
  await expect(secret).toHaveAttribute('type','text')
  await page.getByRole('link', {name:'创建账号'}).click()
  await expect(page.getByLabel('确认密码', {exact:true})).toBeVisible()
  await expect(secret).toHaveValue('')
  await expect(secret).toHaveAttribute('type','password')
  await expect(page.getByLabel('用户名', {exact:true})).toHaveValue('reader')
  expect(new URL(page.url()).searchParams.get('next')).toBe('/claims')
  expect(await page.evaluate(() => document.body.scrollWidth <= innerWidth)).toBeTruthy()
})

test('注册逐项校验，重名后修改用户名即可再提交', async ({ page }) => {
  let requests = 0
  await page.route('**/api/auth/register', r => {
    requests++
    return r.fulfill({status:409, json:{detail:'用户名已被使用，请选择其他用户名'}})
  })
  await page.goto('/register')
  const name = page.getByLabel('用户名',{exact:true})
  const password = page.getByLabel('密码',{exact:true})
  const confirm = page.getByLabel('确认密码',{exact:true})
  const submit = page.getByRole('button',{name:'注册并登录'})
  await name.fill('123')
  await password.fill('short')
  await confirm.fill('different')
  await submit.click()
  await expect(name).toBeFocused()
  await expect(page.getByText('用户名需要以英文字母开头')).toBeVisible()
  await expect(page.getByText('密码至少需要 12 个字符')).toBeVisible()
  await expect(page.getByText('两次输入的密码不一致')).toBeVisible()
  expect(requests).toBe(0)
  await name.fill('reader')
  await password.fill('test-password')
  await confirm.fill('test-password')
  await submit.click()
  await expect(page.getByRole('alert')).toContainText('用户名已被使用')
  await expect(name).toBeFocused()
  await name.fill('reader2')
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(password).toHaveValue('test-password')
})
