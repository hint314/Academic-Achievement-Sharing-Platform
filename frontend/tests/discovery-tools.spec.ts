import { test, expect } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/me', r => r.fulfill({ status:401 }))
  await page.route('**/api/statistics', r => r.fulfill({ json:{ total:24, by_field:[], by_year:[] } }))
  await page.route('**/api/statistics/institutions', r => r.fulfill({ status:503 }))
  await page.route('**/api/achievements?*', r => r.fulfill({ json:{items:[],total:24} }))
})

test('来源与机构可以单独移除，交叉研究沿用已选领域与年份', async ({page}) => {
  await page.setViewportSize({width:390,height:844})
  await page.route('**/api/fields?*', r => r.fulfill({json:[{key:'34',label:'计算语言学'}]}))
  await page.goto('/?year=2024&field_id=21')
  await page.getByLabel('署名机构').fill('大学')
  await page.getByLabel('数据来源').fill('OpenAlex')
  await page.getByRole('button',{name:'应用机构与来源'}).click()
  await page.getByRole('button',{name:/机构 · 大学/}).click()
  await expect(page.getByLabel('署名机构')).toHaveValue('')
  await page.getByRole('button',{name:/已选领域 ·/}).click()
  await page.getByRole('button',{name:'包含交叉研究'}).click()
  await page.getByLabel('搜索领域').fill('语言')
  await page.getByRole('checkbox',{name:/计算语言学/}).check()
  await expect(page).toHaveURL(/field_id=34/)
  const next = page.waitForRequest(r => r.url().includes('/api/achievements?') && r.url().includes('page=2'))
  await page.getByRole('button',{name:'下一页'}).click()
  const params = new URL((await next).url()).searchParams
  expect(params.getAll('field_id')).toEqual(['21','34'])
  expect(params.get('include_secondary')).toBe('true')
  expect(params.get('source')).toBe('OpenAlex')
  expect(params.has('institution')).toBe(false)
  expect(params.get('year')).toBe('2024')
  await page.getByRole('button',{name:'仅主要领域'}).click()
  await expect(page).not.toHaveURL(/include_secondary/)
  await expect(page).toHaveURL(/field_id=21&field_id=34/)
  expect(await page.evaluate(()=>document.body.scrollWidth<=innerWidth)).toBeTruthy()
})

test('找学者沿用输入，门户返回保留页码，切换回成果恢复原条件',async ({page})=>{
  await page.route('**/api/scholars?*',r=>r.fulfill({json:{
    items:[{id:'1',name:'Yue Wang',count:8}],total:14,page:Number(new URL(r.request().url()).searchParams.get('page'))
  }}))
  await page.route('**/api/scholars/1',r=>r.fulfill({status:404}))
  await page.goto('/?source=OpenAlex&page=2')
  await page.getByLabel('检索关键词').fill('Wang')
  await page.getByRole('link',{name:'找学者'}).click()
  await expect(page.getByLabel('学者姓名')).toHaveValue('Wang')
  await page.getByRole('button',{name:'下一页'}).click()
  await expect(page.getByText('第 2 页')).toBeVisible()
  await page.getByRole('link',{name:/Yue Wang/}).click()
  await page.getByRole('link',{name:'返回成果发现'}).click()
  await expect(page.getByText('第 2 页')).toBeVisible()
  await page.getByRole('link',{name:'找成果'}).click()
  await expect(page.getByLabel('数据来源')).toHaveValue('OpenAlex')
  await expect(page.getByText('第 2 页')).toBeVisible()
})

for (const width of [390,1440]) {
  test('正式学者接口按机构与领域组合检索并保留条件 ' + width, async ({page}) => {
    await page.setViewportSize({width,height:900})
    await page.route('**/api/scholars?*', r => r.fulfill({json:{
      items:[{id:'1',name:'陈晨',count:5,institutions:['明远大学'],fields:['人工智能'],
        work:{id:'13',title:'学术图谱研究',year:2025,synthetic:false}}],total:1,page:1
    }}))
    await page.goto('/?finder=1')
    await page.getByLabel('署名机构').fill('明远')
    await page.getByLabel('研究领域').fill('人工智能')
    const req = page.waitForRequest(r=>r.url().includes('/api/scholars?'))
    await page.getByRole('button',{name:'应用筛选'}).click()
    const params = new URL((await req).url()).searchParams
    expect(params.get('institution')).toBe('明远')
    expect(params.get('field')).toBe('人工智能')
    await expect(page.locator('.identity')).toContainText('明远大学')
    await expect(page.getByRole('link',{name:'学术图谱研究'})).toHaveAttribute('href',/achievements\/13.*scholar_field=/)
    await page.reload()
    await expect(page.getByLabel('署名机构')).toHaveValue('明远')
    await page.getByRole('button',{name:'明远 ×'}).click()
    await expect(page).not.toHaveURL(/scholar_org=/)
    await expect(page.getByLabel('研究领域')).toHaveValue('人工智能')
    expect(await page.evaluate(()=>document.body.scrollWidth<=innerWidth)).toBeTruthy()
  })
}
