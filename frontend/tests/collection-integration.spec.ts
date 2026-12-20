import { expect, test } from '@playwright/test'

test('管理员通过正式接口创建并停止待执行的采集任务', async ({ page }) => {
  test.skip(process.env.VITE_COLLECTION_TASKS !== 'true' || !process.env.AASP_QA_OUTPUT ||
    !process.env.AASP_E2E_ADMIN || !process.env.AASP_E2E_PASSWORD, '需要隔离浏览器测试库和管理入口')
  await page.goto('/login')
  await page.getByLabel('用户名', { exact: true }).fill(process.env.AASP_E2E_ADMIN!)
  await page.getByLabel('密码', { exact: true }).fill(process.env.AASP_E2E_PASSWORD!)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/account$/)
  await page.getByRole('link', { name: '采集任务', exact: true }).click()
  // browser_seed 已导入一个离线批次，在线任务列表应仍为空。
  await expect(page.getByText('暂无采集任务。')).toBeVisible()
  await page.getByText('＋ 新建采集任务').click()
  await page.getByLabel('论文关键词').fill('synthetic integration test')
  const created = page.waitForResponse(r => r.url().endsWith('/api/admin/collection-tasks') &&
    r.request().method() === 'POST')
  await page.getByRole('button', { name: '创建任务', exact: true }).click()
  const response = await created
  expect(response.status()).toBe(202)
  const task = await response.json()
  expect(task.status).toBe('PENDING')
  const row = page.getByRole('article', { name: '任务 ' + task.task_id, exact: true })
  await row.getByRole('button', { name: '停止', exact: true }).click()
  await row.getByRole('button', { name: '确认停止' }).click()
  await expect(row).toContainText('已停止')
  await page.getByLabel('筛选状态').selectOption('STOPPED')
  await page.reload()
  await expect(page.getByLabel('筛选状态')).toHaveValue('STOPPED')
  await expect(row).toContainText('已停止')
})
