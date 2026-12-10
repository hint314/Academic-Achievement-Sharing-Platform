import { test, expect } from '@playwright/test'

test('public search, provenance, scholar portal and statistics', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveTitle('AASP · 学术成果分享平台')
  await expect(page.locator('.result-card').first()).toBeVisible()
  await page.locator('.result-card h2 a').first().click()
  await expect(page).toHaveURL(/\/achievements\/\d+/)
  await expect(page.getByRole('heading', { name: '来源与追溯' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'OpenAlex', exact: true })).toBeVisible()
  await page.locator('.author-list a').first().click()
  await expect(page).toHaveURL(/\/scholars\/\d+/)
  await expect(page.locator('.result-card')).toHaveCount(1)
  await page.getByRole('link', { name: '数据概览', exact: true }).click()
  await expect(page.getByRole('heading', { name: '年度成果分布' })).toBeVisible()
})

test('empty results, filters and small-screen layout', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await expect(page.locator('.result-card').first()).toBeVisible()
  await page.getByRole('textbox', { name: '检索关键词' }).fill('AASP-nonexistent-4c9e0')
  await page.getByRole('button', { name: '检索成果', exact: true }).click()
  await expect(page.locator('.empty')).toBeVisible()
  await expect(page.getByRole('button', { name: '下一页' })).toBeDisabled()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
})
