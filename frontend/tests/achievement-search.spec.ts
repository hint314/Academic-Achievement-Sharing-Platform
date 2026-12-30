import { join } from 'node:path'
import { expect, test } from '@playwright/test'

const output = process.env.AASP_QA_OUTPUT

for (const width of [1366, 390]) {
  test(`领域筛选、翻页和空结果 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
    await page.route('**/api/statistics', route => route.fulfill({ json: {
      total: 13, by_type: { paper: 13 }, by_year: [{ year: 2025, count: 13 }],
      by_field: [
        { key: '12', label: '计算机科学', count: 11 },
        { key: '24', label: '数学', count: 1 },
        { key: '36', label: '跨学科领域'.repeat(16), count: 1 },
      ],
    } }))
    await page.route('**/api/achievements?*', route => {
      const params = new URL(route.request().url()).searchParams
      const number = Number(params.get('page'))
      const total = params.get('field_id') === '24' ? 0 : 11
      const items = total ? [{
        id: String(number), title: `图检索样本 ${number}`, achievement_type: 'paper', year: 2025,
        synthetic: true, version: '1', open_access_status: 'OPEN', updated_at: '2026-12-15T12:00:00Z',
      }] : []
      return route.fulfill({ json: { items, total, page: number, page_size: 10 } })
    })
    await page.goto('/?q=图检索&achievement_type=paper&year=2025&open_access=OPEN&sort=oldest&page=2')
    const select = page.getByRole('button', { name: /全部领域|已选领域/ })
    await expect(page.getByText('第 2 页')).toBeVisible()
    const combinedSearch = page.waitForRequest(request => {
      const url = new URL(request.url())
      return url.pathname === '/api/achievements' && url.searchParams.get('field_id') === '12'
    })
    await select.click()
    await page.getByRole('checkbox', { name: /计算机科学/ }).check()
    const params = new URL((await combinedSearch).url()).searchParams
    expect(Object.fromEntries(params)).toEqual({
      q: '图检索', page: '1', page_size: '10', sort: 'oldest',
      achievement_type: 'paper', field_id: '12', year: '2025', open_access: 'OPEN',
    })
    await expect(page.getByText('第 1 页')).toBeVisible()
    await page.getByRole('button', { name: '下一页' }).click()
    await expect(page.getByRole('link', { name: '图检索样本 2' })).toBeVisible()
    await expect(page.getByRole('link', { name: '图检索样本 2' })).toHaveAttribute('href', /field_id=12.*page=2/)
    await page.reload()
    await expect(page.getByRole('group', { name: '已选领域' })).toContainText('计算机科学 #12')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    if (output) await page.screenshot({ path: join(output, `search-${width}.png`), fullPage: true })

    await select.click()
    await page.getByRole('checkbox', { name: /计算机科学/ }).uncheck()
    await page.getByRole('checkbox', { name: /数学/ }).check()
    await expect(page.getByText(/暂无匹配成果/)).toBeVisible()
    await expect(page.getByText('第 1 页')).toBeVisible()
    await expect(page.getByRole('button', { name: '下一页' })).toBeDisabled()
    await page.getByText('清空领域').click()
    await expect(page.getByRole('link', { name: '图检索样本 1' })).toBeVisible()
    expect(new URL(page.url()).searchParams.has('field_id')).toBe(false)
  })
}

test('领域统计不可用时保留链接筛选，失败可重试并清空条件', async ({ page }) => {
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
  await page.route('**/api/statistics', route => route.fulfill({ status: 503 }))
  let fail = true
  await page.route('**/api/achievements?*', route => fail
    ? route.fulfill({ status: 503 })
    : route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 10 } }))
  await page.goto('/?q=测试&field_id=12&achievement_type=paper&year=2025&sort=oldest&open_access=OPEN&page=2')
  await expect(page.getByText('领域 #12 ×')).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('检索失败')
  await expect(page.getByRole('button', { name: '上一页' })).toBeDisabled()
  await expect(page.getByRole('button', { name: '下一页' })).toBeDisabled()
  fail = false
  await page.getByRole('button', { name: '重试', exact: true }).click()
  await expect(page.getByText('暂无匹配成果', { exact: false })).toBeVisible()
  const cleared = page.waitForRequest(request => {
    const url = new URL(request.url())
    return url.pathname === '/api/achievements' && url.searchParams.get('q') === ''
  })
  await page.getByRole('button', { name: '清空筛选' }).click()
  const params = new URL((await cleared).url()).searchParams
  expect(Object.fromEntries(params)).toEqual({ q: '', page: '1', page_size: '10', sort: 'newest' })
  await expect(page.getByText(/全部领域/)).toBeVisible()
  await expect(page.getByLabel('检索关键词')).toHaveValue('')
  await expect(page.getByLabel('开始年份')).toHaveValue('')
  await page.goBack()
  await expect(page.getByText('领域 #12 ×')).toBeVisible()
  await expect(page.getByLabel('检索关键词')).toHaveValue('测试')
})

test('多领域链接刷新和翻页保留并集，移除一项后只查剩余领域', async ({ page }) => {
  const queries: URLSearchParams[] = []
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
  await page.route('**/api/statistics', route => route.fulfill({ json: {
    total: 12, by_type: { paper: 12 }, by_year: [], by_field: [
      { key: '12', label: '计算机科学', count: 8 }, { key: '24', label: '数学', count: 4 },
    ],
  } }))
  await page.route('**/api/achievements?*', route => {
    queries.push(new URL(route.request().url()).searchParams)
    return route.fulfill({ json: { total: 12, items: [] } })
  })
  await page.goto('/?q=已提交&field_id=12&field_id=24')
  await expect(page.getByRole('heading', { name: '检索结果 12 项' })).toBeVisible()
  await expect(page.getByText('计算机科学 #12 ×')).toBeVisible()
  await expect(page.getByText('数学 #24 ×')).toBeVisible()
  await page.getByLabel('检索关键词').fill('尚未提交')
  await page.getByRole('button', { name: '下一页' }).click()
  await expect(page.getByText('第 2 页')).toBeVisible()
  await expect(page.getByRole('button', { name: '上一页' })).toBeEnabled()
  await page.reload()
  await expect(page.getByRole('button', { name: '上一页' })).toBeEnabled()
  expect(queries.map(q => q.get('page'))).toEqual(['1', '2', '2'])
  for (const params of queries) {
    expect(params.getAll('field_id')).toEqual(['12', '24'])
    expect(params.get('q')).toBe('已提交')
  }
  await page.getByText('计算机科学 #12 ×').click()
  await expect(page.getByText('第 1 页')).toBeVisible()
  await expect.poll(() => queries.at(-1)?.getAll('field_id')).toEqual(['24'])
})

test('慢请求返回时保留最新筛选的结果', async ({ page }) => {
  // 模拟传输层忽略取消信号，仍要保证迟到的旧结果不能覆盖新条件。
  await page.addInitScript(() => {
    const original = window.fetch
    window.fetch = (input, init) => {
      const url = new URL(String(input), location.origin)
      if (url.pathname === '/api/achievements' && url.searchParams.get('q') === '旧条件') {
        return original(input, { ...init, signal: undefined })
      }
      return original(input, init)
    }
  })
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
  await page.route('**/api/statistics', route => route.fulfill({ status: 503 }))
  let release!: () => void
  let started!: () => void
  const held = new Promise<void>(resolve => { release = resolve })
  const pending = new Promise<void>(resolve => { started = resolve })
  await page.route('**/api/achievements?*', async route => {
    const keyword = new URL(route.request().url()).searchParams.get('q')
    if (keyword === '旧条件') { started(); await held }
    await route.fulfill({ json: { items: [], total: keyword === '旧条件' ? 99 : 0 } })
  })
  await page.goto('/?q=旧条件')
  await pending
  await page.getByLabel('检索关键词').fill('新条件')
  // 筛选变更可以在原请求未结束时提交下一次检索。
  await page.getByLabel('开始年份').fill('2025')
  await page.getByLabel('开始年份').press('Enter')
  await expect(page.getByText('暂无匹配成果', { exact: false })).toBeVisible()
  const oldResponse = page.waitForResponse(response => new URL(response.url()).searchParams.get('q') === '旧条件')
  release()
  await oldResponse
  await expect(page.getByLabel('检索关键词')).toHaveValue('新条件')
  await expect(page.getByRole('heading', { name: '检索结果 0 项' })).toBeVisible()
})

for (const width of [390, 768, 1366]) {
  test(`4100 个领域按名称多选、键盘与详情返回 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    const fields = Array.from({ length: 4100 }, (_, i) => ({
      key: String(i + 1), count: 1,
      label: i >= 4098 ? '人工智能' : i === 4097 ? '人工智能与' + '跨学科研究'.repeat(16) : '研究方向 ' + (i + 1),
    }))
    const item = { id: '17', title: '图谱研究', achievement_type: 'paper', year: 2025,
      synthetic: true, version: '1', open_access_status: 'OPEN', updated_at: '2026-12-15T12:00:00Z' }
    await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
    await page.route('**/api/statistics', r => r.fulfill({ json: { total: 4100, by_type: { paper: 4100 }, by_field: fields } }))
    await page.route('**/api/achievements?*', r => r.fulfill({ json: { total: 1, items: [item] } }))
    await page.route('**/api/achievements/17', r => r.fulfill({ json: { ...item, authors: [], sources: [], type_details: {} } }))
    await page.goto('/')
    if (await page.getByRole('button',{name:/展开筛选/}).isVisible()) await page.getByRole('button',{name:/展开筛选/}).click()
    await page.getByText(/全部领域/).click()
    const choices = page.getByRole('checkbox')
    await expect(choices).toHaveCount(50)
    await page.getByText(/查看更多（已显示/).click()
    await expect(choices).toHaveCount(100)
    const input = page.getByLabel('搜索领域')
    await input.fill('人工智能')
    await expect(choices).toHaveCount(3)
    await input.dispatchEvent('keydown', { key: 'Enter', isComposing: true })
    await expect(page.getByRole('group', { name: '已选领域' })).toHaveCount(0)
    await input.dispatchEvent('keydown', { key: 'ArrowDown', isComposing: true })
    await expect(input).toBeFocused()
    await input.press('Enter')
    await expect(choices.first()).toBeChecked()
    await input.press('Enter')
    await expect(choices.first()).not.toBeChecked()
    await input.press('ArrowDown')
    await expect(choices.first()).toBeFocused()
    await page.keyboard.press('Tab')
    await page.keyboard.press('Space')
    await expect(page).toHaveURL(/field_id=4099$/)
    await choices.last().check()
    await expect(page).toHaveURL(/field_id=4099&field_id=4100$/)
    const selected = page.getByRole('group', { name: '已选领域' })
    await expect(selected).toContainText('人工智能 #4099')
    await expect(selected).toContainText('人工智能 #4100')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    if (output) await page.screenshot({ path: join(output, `fields-${width}.png`), fullPage: true })
    await input.fill('无此方向')
    await expect(page.getByText('暂无匹配领域')).toBeVisible()
    await expect(selected).toContainText('人工智能 #4099')
    await input.clear()
    await expect(choices).toHaveCount(50)
    await page.reload()
    await expect(selected).toContainText('人工智能 #4100')
    await page.getByRole('link', { name: item.title }).click()
    // 列表里同名的二级标题仍可能可见，等详情路由和一级标题都就绪再返回。
    await expect(page).toHaveURL(/\/achievements\/17\?/)
    await expect(page.getByRole('heading', { level: 1, name: item.title })).toBeVisible()
    await page.goBack()
    await expect(page).toHaveURL(/field_id=4099&field_id=4100$/)
    await expect(selected).toContainText('人工智能 #4099')
    await expect(selected).toContainText('人工智能 #4100')
    await page.getByText('清空筛选').click()
    await expect(page).toHaveURL(/\/$/)
    await expect(selected).toHaveCount(0)
  })
}

test('领域加载失败后独立重试，保留当前结果与链接', async ({ page }) => {
  let requests = 0
  let resume!: () => void
  const pending = new Promise<void>(resolve => { resume = resolve })
  await page.route('**/api/auth/me', route => route.fulfill({ status: 401 }))
  await page.route('**/api/achievements?*', route => {
    requests++
    return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 10 } })
  })
  await page.route('**/api/statistics', async route => {
    await pending
    await route.fulfill({ json: { total: 1, by_type: { paper: 1 }, by_year: [],
      by_field: [{ key: '12', label: '计算机科学', count: 1 }] } })
  })
  await page.route('**/api/statistics', route => route.fulfill({ status: 503 }), { times: 1 })
  await page.goto('/?q=测试&field_id=12')
  const url = page.url()
  await expect(page.getByText('暂无匹配成果', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: /已选领域/ }).click()
  const retry = page.getByRole('button', { name: '重试加载领域' })
  await expect(retry).toBeVisible()
  await expect(page.getByText('暂无匹配领域')).toHaveCount(0)
  await retry.click()
  try {
    await expect(page.getByText('正在加载领域…')).toBeVisible()
  } finally {
    resume()
  }
  await expect(page.getByRole('checkbox', { name: /计算机科学/ })).toBeChecked()
  expect(page.url()).toBe(url)
  expect(requests).toBe(1)
})

test('相关性排序保留链接，摘要高亮仅渲染文本', async ({ page }) => {
  await page.route('**/api/achievements?*', route => route.fulfill({ json: { total: 1, items: [{
    id: '5', title: 'Graph', year: 2020, achievement_type: 'paper', excerpt: '<img src=x> GRAPH',
    open_access_status: 'UNKNOWN', updated_at: '2026-12-15T12:00:00Z',
  }] } }))
  await page.goto('/?q=graph')
  const lookup = page.waitForRequest(r => r.url().includes('/api/achievements?') && r.url().includes('sort=relevance'))
  await page.getByLabel('排序', { exact: true }).selectOption('relevance')
  await lookup
  await expect(page).toHaveURL(/sort=relevance/)
  await expect(page.locator('.excerpt mark')).toHaveText('GRAPH')
  await expect(page.locator('.excerpt img')).toHaveCount(0)
})

test('年份区间跨年补页、倒序校验与免费全文筛选', async ({ page }) => {
  await page.route('**/api/auth/me', r => r.fulfill({ status: 401 }))
  await page.route('**/api/statistics', r => r.fulfill({ json: { total: 120, by_field: [] } }))
  const rows = [2025, 2024, 2023, 2022].flatMap(year =>
    Array.from({length: year === 2024 ? 7 : 40}, (_, i) => ({
      year, title: '文献 ' + year + '-' + i, id: String(year * 100 + i),
      achievement_type: 'paper', open_access_status: 'OPEN',
    })))
  await page.route('**/api/achievements?*', r => {
    const p = new URL(r.request().url()).searchParams
    const hits = rows.filter(row => !p.has('year') || row.year === Number(p.get('year')))
    const size = Number(p.get('page_size')), start = (Number(p.get('page')) - 1) * size
    return r.fulfill({ json: { items: hits.slice(start, start + size), total: hits.length } })
  })
  await page.goto('/')
  await page.getByLabel('开始年份').fill('2024')
  await page.getByLabel('结束年份').fill('2023')
  await page.getByRole('button', {name:'应用', exact:true}).click()
  await expect(page.getByRole('alert')).toContainText('不能晚于')
  await page.getByLabel('开始年份').fill('2023')
  await page.getByLabel('结束年份').fill('2024')
  await page.getByRole('button', {name:'应用', exact:true}).click()
  await expect(page.getByText('文献 2023-2', {exact:true})).toBeVisible()
  await expect(page.locator('.result-card')).toHaveCount(10)
  await page.getByText('下一页').click()
  await expect(page.locator('.result-card').first()).toContainText('2023-3')
  await expect(page.locator('.result-card').last()).toContainText('2023-12')
  await page.getByLabel('全文获取').selectOption('OPEN')
  await expect(page).toHaveURL(/year_from=2023&year_to=2024&open_access=OPEN/)
})

test('学科方向逐层筛选后只提交具体主题编号', async ({ page }) => {
  await page.route('**/api/auth/me', r => r.fulfill({status:401}))
  await page.route('**/api/statistics', r => r.fulfill({json:{total:2,by_field:[
    {label:'Advanced Neural Network Applications',key:'449',count:1},
    {label:'Remote-Sensing Image Classification',key:'99',count:1},
  ]}}))
  await page.route('**/api/achievements?*', r => r.fulfill({json:{items:[],total:0}}))
  await page.goto('/')
  if (await page.getByRole('button',{name:/展开筛选/}).isVisible()) await page.getByRole('button',{name:/展开筛选/}).click()
  await page.getByText(/全部领域/).click()
  await page.getByText(/理工科学/).click()
  await page.getByText(/计算机科学/).click()
  await page.getByLabel('细分方向').selectOption('计算机视觉与模式识别')
  await page.getByRole('checkbox').first().check()
  await expect(page).toHaveURL(/field_id=449/)
  await page.getByRole('button', {name:/全选此方向/}).click()
  await expect(page).toHaveURL(/field_id=449&field_id=99/)
  await page.getByRole('button', {name:/取消全选/}).click()
  await expect(page).toHaveURL(/\/$/)
})
