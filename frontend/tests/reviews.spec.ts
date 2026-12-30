import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'
import type { ReviewDetail, ReviewKind, ReviewStatus } from '../src/reviews'

const path = '/admin/reviews'
const output = process.env.AASP_QA_OUTPUT

function review(
  id: string, kind: ReviewKind, status: ReviewStatus = 'REVIEW_REQUIRED',
  overrides: Partial<ReviewDetail> = {},
): ReviewDetail {
  return {
    id, status, version: '1', kind,
    issues: kind === 'CANDIDATE_DUPLICATE'
      ? ['CANDIDATE_DUPLICATE']
      : ['SOURCE_CHANGED_REVIEW_REQUIRED'],
    proposed: { title: kind === 'CANDIDATE_DUPLICATE' ? '另一来源的同一论文' : '来源更新后的题名', year: 2026 },
    current: {
      id: '42', title: '当前已发布题名', year: 2025, achievement_type: 'paper',
      publication_status: 'PUBLISHED', version: '1', updated_at: '2026-12-16T08:00:00+00:00',
    },
    source_id: '1', source_name: kind === 'CANDIDATE_DUPLICATE' ? 'DBLP' : 'OpenAlex',
    source_external_id: kind === 'CANDIDATE_DUPLICATE' ? 'https://dblp.org/rec/test/1' : 'https://openalex.org/W42',
    source_url: kind === 'CANDIDATE_DUPLICATE' ? 'https://dblp.org/rec/test/1' : 'https://openalex.org/W42',
    source_revision_id: '7', created_at: '2026-12-16T10:00:00+00:00',
    reviewed_by: null, reviewed_at: null, review_reason: null,
    approvable: true, blocking_reasons: [], protected_fields: [], ...overrides,
  }
}

async function openReviews(page: Page, rows: ReviewDetail[], role = 'ADMIN') {
  const calls = {
    reads: 0, commands: [] as Record<string, unknown>[], conflict: false, rejectAll: false,
    offline: false, pendingConflict: false, failDetailAfterConflict: false,
  }
  await page.route('**/src/main.ts', route => route.fulfill({
    contentType: 'application/javascript',
    body: `
      import router from '/src/router/index.ts'
      import { reviewsApi } from '/src/reviews.ts'
      router.addRoute({
        path: '${path}', component: () => import('/src/views/ReviewQueueView.vue'),
        meta: { requiresAuth: true, adminOnly: true }, props: { client: reviewsApi }
      })
      await import('/src/main.ts?review-test')
    `,
  }))
  await page.route('**/api/**', async route => {
    const req = route.request()
    const url = new URL(req.url()).pathname.slice(4)
    if (url === '/auth/me') return route.fulfill({ json: {
      account: { id: '1', login_name: '复核管理员', active: true, role }, csrf_token: 'review-csrf',
    } })
    calls.reads++
    if (calls.rejectAll) return route.fulfill({ status: 403 })
    if (url.startsWith(path)) {
      if (req.method() === 'GET') {
        const detail = rows.find(row => url === path + '/' + row.id)
        if (detail) {
          if (calls.failDetailAfterConflict) {
            calls.failDetailAfterConflict = false
            return route.fulfill({ status: 503 })
          }
          return route.fulfill({ json: detail })
        }
        return route.fulfill({ json: { items: rows, total: rows.length, page: 1, page_size: 20 } })
      }
      expect(req.headers()['x-csrf-token']).toBe('review-csrf')
      const id = url.split('/')[3]!
      const row = rows.find(item => item.id === id)!
      const input = req.postDataJSON()
      calls.commands.push(input)
      if (calls.offline) return route.abort()
      expect(input.expected_version).toBe(row.version)
      expect(input.command_key).toBeTruthy()
      if (calls.conflict) {
        if (calls.pendingConflict) Object.assign(row, { version: '2' })
        else Object.assign(row, { status: 'PASSED', version: '2', reviewed_by: '另一管理员' })
        return route.fulfill({ status: 409 })
      }
      const status = input.action === 'approve' ? 'PASSED' : 'REJECTED'
      Object.assign(row, {
        status, version: '2', reviewed_by: '复核管理员', reviewed_at: '2026-12-16T11:00:00+00:00',
        review_reason: input.reason,
      })
      return route.fulfill({ json: { id, status, version: '2' } })
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto(path)
  return calls
}

test('管理员批准候选重复、驳回来源变更并适配窄屏', async ({ page }) => {
  const rows = [review('101', 'CANDIDATE_DUPLICATE'), review('102', 'SOURCE_CHANGE')]
  const calls = await openReviews(page, rows)
  await expect(page.getByRole('article')).toHaveCount(2)
  const first = page.getByRole('article', { name: '复核记录 101' })
  await first.getByRole('button', { name: '查看详情' }).click()
  await expect(first).toContainText('当前已发布题名')
  await expect(first).toContainText('另一来源的同一论文')
  await first.getByLabel('复核说明').fill('DOI 与规范标识一致，证据充分')
  await first.getByRole('button', { name: '批准并合并来源' }).click()
  await expect(first.getByRole('alertdialog')).toContainText('不修改当前规范字段')
  expect(calls.commands).toHaveLength(0)
  await first.getByRole('button', { name: '确认批准并合并来源' }).click()
  await expect(page.getByRole('status')).toContainText('复核已批准')
  expect(calls.commands[0]).toMatchObject({
    expected_version: '1', action: 'approve', reason: 'DOI 与规范标识一致，证据充分',
  })
  await expect(first).toContainText('已批准')
  await expect(first).toContainText('复核人：复核管理员')

  const second = page.getByRole('article', { name: '复核记录 102' })
  await second.getByRole('button', { name: '查看详情' }).click()
  await second.getByLabel('复核说明').fill('来源变化没有足够证据，保留当前版本')
  await second.getByRole('button', { name: '驳回并保留原版' }).click()
  await second.getByRole('button', { name: '确认驳回并保留原版' }).click()
  await expect(second).toContainText('已驳回')
  expect(calls.commands[1]).toMatchObject({ action: 'reject' })
  if (output) await page.screenshot({ path: join(output, 'reviews-desktop.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  if (output) await page.screenshot({ path: join(output, 'reviews-mobile.png'), fullPage: true })
})

test('存在旧修订阻断时禁止批准但仍可驳回', async ({ page }) => {
  const rows = [review('201', 'SOURCE_CHANGE', 'REVIEW_REQUIRED', {
    approvable: false, blocking_reasons: ['REVIEW_STALE'],
  })]
  await openReviews(page, rows)
  await page.getByRole('button', { name: '查看详情' }).click()
  await expect(page.getByText('已有更新的来源修订，这条旧记录不能批准。', { exact: true })).toBeVisible()
  await page.getByLabel('复核说明').fill('该来源修订已经被后续版本取代')
  await expect(page.getByRole('button', { name: '批准并发布变更' })).toBeDisabled()
  await expect(page.getByRole('button', { name: '驳回并保留原版' })).toBeEnabled()
})

test('提交遇到 409 后重查详情，不自动重复写入', async ({ page }) => {
  const rows = [review('301', 'SOURCE_CHANGE')]
  const calls = await openReviews(page, rows)
  await page.getByRole('button', { name: '查看详情' }).click()
  await page.getByLabel('复核说明').fill('核对后驳回')
  calls.conflict = true
  await page.getByRole('button', { name: '驳回并保留原版' }).click()
  await page.getByRole('button', { name: '确认驳回并保留原版' }).click()
  await expect(page.getByRole('status')).toContainText('页面已刷新')
  await expect(page.getByRole('article').locator('.badge')).toHaveText('已批准')
  await expect(page.getByRole('button', { name: '驳回并保留原版' })).toHaveCount(0)
  expect(calls.commands).toHaveLength(1)
})

test('409 后详情刷新失败时锁定操作，手动刷新后必须重新确认', async ({ page }) => {
  const rows = [review('302', 'SOURCE_CHANGE')]
  const calls = await openReviews(page, rows)
  await page.getByRole('button', { name: '查看详情' }).click()
  await page.getByLabel('复核说明').fill('核对最新版本后保留原成果')
  calls.conflict = calls.pendingConflict = calls.failDetailAfterConflict = true
  await page.getByRole('button', { name: '驳回并保留原版' }).click()
  await page.getByRole('button', { name: '确认驳回并保留原版' }).click()

  await expect(page.getByRole('alert')).toContainText('最新详情未能加载')
  await expect(page.getByRole('alertdialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '批准并发布变更' })).toBeDisabled()
  await expect(page.getByRole('button', { name: '驳回并保留原版' })).toBeDisabled()
  expect(calls.commands).toHaveLength(1)

  calls.conflict = calls.pendingConflict = false
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByRole('button', { name: '驳回并保留原版' })).toBeEnabled()
  await page.getByRole('button', { name: '驳回并保留原版' }).click()
  await expect(page.getByRole('alertdialog')).toContainText('预期版本 2')
  await page.getByRole('button', { name: '确认驳回并保留原版' }).click()

  await expect(page.getByRole('status')).toContainText('复核已驳回')
  expect(calls.commands).toHaveLength(2)
  expect(calls.commands[1]).toMatchObject({ expected_version: '2', action: 'reject' })
  expect(calls.commands[1]!.command_key).not.toBe(calls.commands[0]!.command_key)
})

test('逐字段标出变化与保护字段，仅看变化项不隐藏保护提示', async ({ page }) => {
  const rows = [review('601', 'SOURCE_CHANGE', 'REVIEW_REQUIRED', {
    proposed: { title: '来源更新后的题名', year: 2025 },
    protected_fields: ['title', 'year'],
  })]
  const calls = await openReviews(page, rows)
  await page.getByRole('button', { name: '查看详情' }).click()
  const title = page.locator('[aria-label="字段差异 题名"]')
  const year = page.locator('[aria-label="字段差异 年份"]')
  await expect(title).toContainText('当前已发布题名')
  await expect(title).toContainText('来源更新后的题名')
  await expect(title).toContainText('受保护 · 不应用')
  await expect(title).toHaveClass(/changed/)
  await expect(year.locator('.before')).toHaveText('2025')
  await expect(year.locator('.after')).toHaveText('2025')
  await page.setViewportSize({width:320,height:740})
  await page.getByText('跳至复核说明',{exact:false}).click()
  await expect(page.getByLabel('复核说明')).toBeFocused()
  const changes = page.locator('.changes-only')
  expect((await changes.boundingBox())?.height).toBeGreaterThanOrEqual(44)
  await changes.click()
  await expect(page.getByRole('checkbox', { name: '仅看变化项' })).toBeChecked()
  await expect(title).toBeVisible()
  await expect(year).toHaveCount(0)

  await page.getByLabel('复核说明').fill('题名受人工保护，本次仅确认来源修订')
  await page.getByRole('button', { name: '批准并发布变更' }).click()
  const confirm = page.getByRole('alertdialog')
  await expect(confirm).toContainText('没有会应用的字段变化')
  await expect(confirm).toContainText('受人工保护，批准后不会覆盖')
  await expect(confirm).toContainText('题名：当前已发布题名 → 来源更新后的题名')
  if (output) await page.screenshot({ path: join(output, 'reviews-diff-confirm-desktop.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  if (output) await page.screenshot({ path: join(output, 'reviews-diff-confirm-mobile.png'), fullPage: true })
  await confirm.getByRole('button', { name: '取消' }).click()
  expect(calls.commands).toHaveLength(0)
})

test('取消不发请求，网络失败后同一确认使用原命令键重放', async ({ page }) => {
  const rows = [review('602', 'SOURCE_CHANGE')]
  const calls = await openReviews(page, rows)
  await page.getByRole('button', { name: '查看详情' }).click()
  await page.getByLabel('复核说明').fill('证据不足，保留当前成果版本')
  await page.getByRole('button', { name: '驳回并保留原版' }).click()
  await expect(page.getByRole('alertdialog').getByRole('button', { name: '取消' })).toBeFocused()
  await expect(page.locator('dialog:modal')).toBeVisible()
  await page.keyboard.press('Shift+Tab')
  await expect(page.getByRole('alertdialog').getByRole('button', {name:'确认驳回并保留原版'})).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('button', { name: '驳回并保留原版' })).toBeFocused()
  expect(calls.commands).toHaveLength(0)

  calls.offline = true
  await page.getByRole('button', { name: '驳回并保留原版' }).click()
  await page.getByRole('button', { name: '确认驳回并保留原版' }).click()
  await expect(page.getByRole('alert')).toContainText('请求失败')
  expect(calls.commands).toHaveLength(1)
  calls.offline = false
  await page.getByRole('button', { name: '确认驳回并保留原版' }).click()
  await expect(page.getByRole('status')).toContainText('复核已驳回')
  expect(calls.commands).toHaveLength(2)
  expect(calls.commands[1]!.command_key).toBe(calls.commands[0]!.command_key)
})

test('普通账号不能读取复核记录', async ({ page }) => {
  const calls = await openReviews(page, [review('401', 'CANDIDATE_DUPLICATE')], 'USER')
  await expect(page).toHaveURL(/\/forbidden$/)
  expect(calls.reads).toBe(0)
})

test('服务端返回 403 后隐藏数据与全部操作', async ({ page }) => {
  const calls = await openReviews(page, [review('501', 'CANDIDATE_DUPLICATE')])
  await expect(page.getByRole('article')).toBeVisible()
  calls.rejectAll = true
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('仅管理员')
  await expect(page.getByRole('article')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '刷新', exact: true })).toHaveCount(0)
})

test('复核列表等待响应时锁定筛选，完成后按新状态请求', async ({ page }) => {
  await openReviews(page, [])
  const status = page.getByLabel('复核状态')
  const kind = page.getByLabel('复核类型')
  await expect(status).toBeEnabled()
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/admin/reviews?*', async route => {
    await gate
    await route.fallback()
  })
  await page.getByRole('button', { name:'刷新', exact:true }).click()
  try {
    await expect(status).toBeDisabled()
    await expect(kind).toBeDisabled()
  } finally {
    release()
  }
  await expect(kind).toBeEnabled()
  const next = page.waitForRequest(req => new URL(req.url()).searchParams.get('status') === 'PASSED')
  await status.selectOption('PASSED')
  expect(new URL((await next).url()).pathname).toBe('/api/admin/reviews')
  await expect(status).toBeEnabled()
  await page.getByText('返回待复核').click()
  await expect(status).toHaveValue('REVIEW_REQUIRED')
})
