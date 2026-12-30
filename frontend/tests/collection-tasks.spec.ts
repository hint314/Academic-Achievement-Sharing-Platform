import { expect, test, type Page } from '@playwright/test'
import { join } from 'node:path'
import sample from '../../docs/examples/task.json' with { type: 'json' }
import type { CollectionTask, TaskAction, TaskStatus } from '../src/collectionTasks'

const fullList = { 'collection-sources': 200, 'collection-tasks': 200 }
const path = '/admin/collection-tasks'
const output = process.env.AASP_QA_OUTPUT
function task(id: string, status: TaskStatus, total: number | null = 10): CollectionTask {
  return {
    task_id: id, status, source_id: id === '42' ? '1' : '2', version: '2',
    processed: total === 0 || status === 'PENDING' ? 0 : 3, total, error_code: status === 'FAILED' ? 'TIMEOUT' : null,
    run_id: '69afdc80-79cd-42f7-bb63-e6c99b087211',
    progress: total === 0 || status === 'PENDING' ? undefined : { published: 1, unchanged: 1, review_required: 1, failed: 0 },
  }
}

// 只在当前测试页挂载路由。所有 API 请求在浏览器内拦截，不依赖开发库。
async function openTasks(page: Page, rows: CollectionTask[], role = 'ADMIN', failFirstList = false) {
  const calls = { reads: 0, commands: [] as string[], creates: [] as string[], conflict: false, reject: false, offline: false, failId: '' }
  await page.route('**/src/main.ts', route => route.fulfill({
    contentType: 'application/javascript',
    body: `
      import router from '/src/router/index.ts'
      import { collectionTasksApi } from '/src/collectionTasks.ts'
      router.addRoute({
        path: '${path}', component: () => import('/src/views/CollectionTasksView.vue'),
        meta: { requiresAuth: true, adminOnly: true }, props: { client: collectionTasksApi }
      })
      await import('/src/main.ts?collection-test')
    `,
  }))
  await page.route('**/api/**', async route => {
    const req = route.request()
    const url = new URL(req.url()).pathname.slice(4)
    if (url === '/auth/me') return route.fulfill({ json: {
      account: { id: '1', login_name: '演示管理员', active: true, role }, csrf_token: 'test-only',
    } })
    calls.reads++
    if (calls.reject) return route.fulfill({ status: 403 })
    if (url === '/admin/collection-sources') return route.fulfill({ json: { items: [
      { source_id: '1', name: 'OpenAlex' }, { source_id: '2', name: 'DBLP' },
    ] } })
    if (req.method() === 'POST') expect(req.headers()['x-csrf-token']).toBe('test-only')
    if (url === path) {
      if (req.method() === 'GET' && failFirstList) {
        failFirstList = false
        return route.fulfill({ status: 503 })
      }
      if (req.method() === 'GET') return route.fulfill({ json: { items: rows } })
      const input = req.postDataJSON()
      calls.creates.push(input.request_key)
      if (calls.offline) return route.abort()
      const created = { ...task(String(100 + rows.length), 'PENDING', input.parameters.limit),
        source_id: input.source_id, processed: 0, progress: undefined }
      rows.unshift(created)
      return route.fulfill({ status: 202, json: created })
    }
    const [, id, action] = url.slice(path.length).split('/')
    const row = rows.find(t => t.task_id === id)
    if (!row) return route.fulfill({ status: 404 })
    if (id === calls.failId) return route.fulfill({ status: 503 })
    if (action) {
      const input = req.postDataJSON()
      expect(input.expected_version).toBe(row.version)
      expect(input.command_key).toBeTruthy()
      calls.commands.push(action)
      if (calls.conflict) {
        row.status = 'SUCCEEDED'
        return route.fulfill({ status: 409 })
      }
      const next: Record<TaskAction, TaskStatus> = {
        pauses: 'PAUSED', resumptions: 'RUNNING', stops: 'STOPPED', retries: 'PENDING',
      }
      row.status = next[action as TaskAction]
      row.version = String(Number(row.version) + 1)
    }
    return route.fulfill({ json: row })
  })
  await page.goto(path)
  return calls
}

async function freezeClock(page: Page) {
  await page.clock.install({ time: new Date('2026-12-20T10:00:00') })
  await page.clock.pauseAt(new Date('2026-12-20T10:00:10'))
}

// 先订阅响应，再触发本轮请求。刷新按钮重新可用时，页面已处理完本轮结果。
async function syncRound(page: Page, trigger: () => Promise<void>, expected: Record<string, number>) {
  const responses = Object.entries(expected).map(async ([suffix, status]) => {
    const response = await page.waitForResponse(r => new URL(r.url()).pathname === '/api/admin/' + suffix)
    expect(response.status()).toBe(status)
    expect(await response.finished()).toBeNull()
  })
  await Promise.all([...responses, trigger()])
  await expect(page.getByRole('button', { name: '刷新' })).toBeEnabled()
}

async function pollAfter(page: Page, calls: { reads: number }, seconds: number, tasks: Record<string, number>) {
  const before = calls.reads
  await page.clock.fastForward(seconds * 1000 - 1)
  expect(calls.reads).toBe(before)
  const expected = Object.fromEntries(Object.entries(tasks).map(([id, status]) => ['collection-tasks/' + id, status]))
  await syncRound(page, () => page.clock.fastForward(1), expected)
  expect(calls.reads).toBe(before + Object.keys(tasks).length)
}

test('刷新保留两个筛选，重置后不再恢复，批次号不额外计数', async ({ page }) => {
  const rows = [sample as CollectionTask, task('43', 'SUCCEEDED', 0)]
  await openTasks(page, rows)
  const source = page.getByLabel('筛选来源'), status = page.getByLabel('筛选状态')
  await source.selectOption('1')
  await status.selectOption('PAUSED')
  await page.reload()
  await expect(source).toHaveValue('1')
  await expect(status).toHaveValue('PAUSED')
  await expect(page.getByRole('article')).toContainText('已处理 3 条')
  await page.getByText('重置').click()
  await page.reload()
  await expect(page.getByRole('article')).toHaveCount(2)
  await expect(page.getByText('空批次')).toBeVisible()
})

test('首次列表请求失败时不误报空列表，自动重试后显示任务', async ({ page }) => {
  await freezeClock(page)
  await openTasks(page, [sample as CollectionTask], 'ADMIN', true)
  await expect(page.getByRole('alert')).toContainText('请求失败')
  await expect(page.getByText('暂无采集任务。')).toHaveCount(0)
  await expect(page.locator('.collection .summary')).toContainText('6 秒后重试')
  await syncRound(page, () => page.clock.fastForward(6000), fullList)
  await expect(page.getByRole('article')).toContainText('总量未知')
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('连续失败逐步退避至一分钟，成功后恢复三秒且更新时间推进', async ({ page }) => {
  await freezeClock(page)
  const row = task('41', 'RUNNING')
  const calls = await openTasks(page, [row])
  const summary = page.locator('.collection .summary')
  await expect(summary).toContainText('上次同步 10:00:10')
  calls.failId = '41'
  let delay = 3
  for (const next of [6, 12, 24, 48, 60, 60]) {
    await pollAfter(page, calls, delay, { 41: 503 })
    await expect(summary).toContainText(next + ' 秒后重试')
    delay = next
  }
  await expect(summary).toContainText('上次同步 10:00:10')
  calls.failId = ''
  row.processed = 8
  await pollAfter(page, calls, 60, { 41: 200 })
  await expect(page.getByRole('article')).toContainText('80%')
  await expect(summary).toContainText('每 3 秒')
  await expect(summary).not.toContainText('10:00:10')
  row.status = 'SUCCEEDED'
  await pollAfter(page, calls, 3, { 41: 200 })
  await expect(page.getByRole('article')).toContainText('已完成')
})

test('离线与隐藏期间暂停，恢复可见时同步整个列表', async ({ page, context }) => {
  await freezeClock(page)
  const rows = [task('41', 'RUNNING')]
  const calls = await openTasks(page, rows)
  await expect(page.getByRole('article')).toContainText('运行中')
  const before = calls.reads
  await context.setOffline(true)
  await expect(page.getByText(/网络离线/)).toBeVisible()
  await page.clock.fastForward(120000)
  expect(calls.reads).toBe(before)
  rows[0]!.status = 'PAUSED'
  await syncRound(page, () => context.setOffline(false), fullList)
  expect(calls.reads).toBe(before + 2)
  await expect(page.getByRole('article')).toContainText('已暂停')
  const hide = (hidden: boolean) => page.evaluate(value => {
    Object.defineProperty(document, 'hidden', { configurable: true, value })
    document.dispatchEvent(new Event('visibilitychange'))
  }, hidden)
  rows[0]!.status = 'RUNNING'
  await hide(true)
  await syncRound(page, () => hide(false), fullList)
  await expect(page.getByRole('article')).toContainText('运行中')
  await hide(true)
  const hiddenReads = calls.reads
  await page.clock.fastForward(120000)
  expect(calls.reads).toBe(hiddenReads)
  rows.push(task('42', 'FAILED'))
  await syncRound(page, () => hide(false), fullList)
  await expect(page.getByRole('article')).toHaveCount(2)
  expect(calls.reads).toBe(hiddenReads + 2)
  await pollAfter(page, calls, 3, { 41: 200 })
})

test('离页后迟到的详情不覆盖新列表，也不再调度轮询', async ({ page }) => {
  await freezeClock(page)
  const row = task('41', 'RUNNING')
  const calls = await openTasks(page, [row])
  const article = page.getByRole('article')
  await expect(article).toContainText('30%')
  const detail = '**/api/admin/collection-tasks/41'
  const pending = page.waitForRequest(detail)
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  const stale = { ...row }
  await page.route(detail, async route => {
    await gate
    await route.fulfill({ json: stale })
  }, { times: 1 })
  await page.clock.fastForward(3000)
  await pending
  // 在同一文档内切换路由，保留旧组件正在等待的请求。
  const leave = async () => {
    await page.evaluate(() => {
      history.pushState({}, '', '/forbidden')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await expect(page.getByRole('heading', { name: '没有访问权限' })).toBeVisible()
  }
  await leave()
  row.processed = 9
  await page.goBack()
  await expect(article).toContainText('90%')
  const late = page.waitForResponse(detail)
  release()
  await (await late).finished()
  const resumed = calls.reads
  await page.clock.fastForward(2999)
  expect(calls.reads).toBe(resumed)
  await expect(article).toContainText('90%')
  await leave()
  const before = calls.reads
  await page.evaluate(() => window.dispatchEvent(new Event('online')))
  await page.clock.fastForward(120000)
  expect(calls.reads).toBe(before)
})

test('七种状态、未知总量、空批次、筛选和窄屏布局', async ({ page }) => {
  await openTasks(page, [
    task('41', 'RUNNING'), task('42', 'PAUSED', null), task('43', 'FAILED'), task('44', 'PENDING'),
    task('45', 'RETRYING'), task('46', 'SUCCEEDED', 0), task('47', 'STOPPED'),
  ])
  await expect(page.getByRole('article')).toHaveCount(7)
  const row = (id: string) => page.getByRole('article', { name: '任务 ' + id })
  await expect(row('41')).toContainText('30%')
  await expect(row('42')).toContainText('已处理 3 条')
  await expect(row('42').getByRole('progressbar')).toHaveCount(0)
  await expect(row('43')).toContainText('TIMEOUT')
  await expect(row('46')).toContainText('空批次')
  for (const id of ['43', '46', '47']) await expect(row(id).getByText('停止', { exact: true })).toHaveCount(0)
  await expect(page.getByText('暂停', { exact: true })).toHaveCount(2)
  await expect(page.getByText('恢复', { exact: true })).toHaveCount(1)
  await row('42').getByText('详情').click()
  await expect(row('42')).toContainText('待复核 1')
  if (process.env.AASP_TASK_DEMO === '1') await page.pause()
  if (output) await page.screenshot({ path: join(output, 'collection-desktop.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  if (output) await page.screenshot({ path: join(output, 'collection-mobile.png'), fullPage: true })
  await page.getByLabel('筛选来源').selectOption('1')
  await expect(page.getByRole('article')).toHaveCount(1)
  await page.getByLabel('筛选状态').selectOption('RUNNING')
  await expect(page.getByText('没有符合筛选条件的任务。')).toBeVisible()
  await page.getByText('重置').click()
  await expect(page.getByRole('article')).toHaveCount(7)
})

test('空列表、表单、断网重放和进度轮询', async ({ page }) => {
  await freezeClock(page)
  const rows: CollectionTask[] = []
  const calls = await openTasks(page, rows)
  await expect(page.getByText('暂无采集任务。')).toBeVisible()
  await page.getByText('＋ 新建采集任务').click()
  await page.getByLabel('论文关键词').fill('   ')
  const submit = page.getByText('创建任务', { exact: true })
  await expect(submit).toBeDisabled()
  await page.getByLabel('论文关键词').fill('software engineering')
  calls.offline = true
  await submit.click()
  await expect(page.getByRole('alert')).toContainText('请求失败')
  calls.offline = false
  await submit.click()
  await expect(page.getByRole('article')).toContainText('待执行')
  expect(calls.creates[0]).toBeTruthy()
  expect(calls.creates[1]).toBe(calls.creates[0])
  Object.assign(rows[0]!, { status: 'SUCCEEDED', processed: 10 })
  await pollAfter(page, calls, 3, { [rows[0]!.task_id]: 200 })
  await expect(page.getByRole('article')).toContainText('100%')
})

test('暂停、恢复、取消停止、确认停止与失败重试', async ({ page }) => {
  const calls = await openTasks(page, [task('42', 'RUNNING'), task('44', 'FAILED')])
  const row = page.getByRole('article', { name: '任务 42' })
  for (const label of ['暂停', '恢复', '停止', '取消', '停止', '确认停止']) {
    if (label === '取消') {
      await expect(row.getByText(label, { exact: true })).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(row.getByText('停止', { exact: true })).toBeFocused()
    } else await row.getByText(label, { exact: true }).click()
  }
  await expect(row).toContainText('已停止')
  await page.getByText('重试', { exact: true }).click()
  await expect(page.getByRole('article', { name: '任务 44' })).toContainText('待执行')
  expect(calls.commands).toEqual(['pauses', 'resumptions', 'stops', 'retries'])
})

test('等待重试时可暂停，已完成但含坏行时显示核对提示', async ({ page }) => {
  const partial = task('82', 'SUCCEEDED', 3)
  partial.error_code = 'RECORD_INVALID'
  partial.progress = { published: 2, unchanged: 0, review_required: 0, failed: 1 }
  const calls = await openTasks(page, [task('81', 'RETRYING'), partial])
  const row = page.getByRole('article', { name: '任务 81' })
  await row.getByRole('button', { name: '暂停' }).click()
  await expect(row).toContainText('已暂停')
  await expect(row.getByRole('button', { name: '恢复' })).toBeVisible()
  expect(calls.commands).toEqual(['pauses'])
  await expect(page.getByRole('article', { name: '任务 82' })).toContainText('部分记录导入失败')
})

test('提交前重查版本，409 后重新拉取详情', async ({ page }) => {
  const row = task('42', 'RUNNING')
  const calls = await openTasks(page, [row])
  await expect(page.getByRole('article')).toContainText('运行中')
  row.version = '7'
  calls.conflict = true
  await page.getByText('暂停', { exact: true }).click()
  await expect(page.getByRole('article')).toContainText('已完成')
  await expect(page.getByRole('status')).toContainText('已刷新')
  expect(calls.commands).toEqual(['pauses'])
})

test('普通账号被路由拒绝且不请求任务数据', async ({ page }) => {
  const calls = await openTasks(page, [], 'USER')
  await expect(page).toHaveURL(/\/forbidden$/)
  expect(calls.reads).toBe(0)
})

test('服务端返回 403 后隐藏数据和所有操作', async ({ page }) => {
  const calls = await openTasks(page, [task('42', 'RUNNING')])
  await expect(page.getByRole('article')).toBeVisible()
  calls.reject = true
  await page.getByText('暂停', { exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('仅管理员')
  await expect(page.getByRole('article')).toHaveCount(0)
  await expect(page.getByText('＋ 新建采集任务')).toHaveCount(0)
  expect(calls.commands).toHaveLength(0)
})

test('状态已变更时不发送过期操作', async ({ page }) => {
  const row = task('42', 'RUNNING')
  const calls = await openTasks(page, [row])
  await expect(page.getByRole('article')).toContainText('运行中')
  row.status = 'STOPPED'
  await page.getByText('暂停', { exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('状态已变更')
  await expect(page.getByRole('article')).toContainText('已停止')
  expect(calls.commands).toHaveLength(0)
})

test('单条刷新失败不阻塞其他任务，恢复后清除提示', async ({ page }) => {
  await freezeClock(page)
  const rows = [task('41', 'RUNNING'), task('42', 'RUNNING')]
  const calls = await openTasks(page, rows)
  await expect(page.getByRole('article')).toHaveCount(2)
  calls.failId = '41'
  rows[1]!.processed = 7
  await pollAfter(page, calls, 3, { 41: 503, 42: 200 })
  await expect(page.getByRole('alert')).toContainText('#41')
  await expect(page.getByRole('article', { name: '任务 42' })).toContainText('70%')
  calls.failId = ''
  rows[0]!.processed = 8
  await pollAfter(page, calls, 6, { 41: 200, 42: 200 })
  await expect(page.getByRole('article', { name: '任务 41' })).toContainText('80%')
  await expect(page.getByRole('alert')).toHaveCount(0)
})
