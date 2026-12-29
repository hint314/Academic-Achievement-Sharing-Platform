import { test, expect } from '@playwright/test'

test('个人书房按账号隔离，收藏可移动，历史去重，关注可撤销', async ({page}) => {
  let user = '11'
  const item = {id:'7', title:'知识图谱研究', year:2025, achievement_type:'paper',
    authors:[{id:'8',name:'林研究员'}], type_details:{}, sources:[], updated_at:'2026-01-01'}
  await page.route('**/api/auth/me', r=>r.fulfill({json:{account:{id:user,login_name:'研究者',role:'USER'}}}))
  await page.route('**/api/me/portals', r=>r.fulfill({json:{items:[]}}))
  await page.route('**/api/achievements/7', r=>r.fulfill({json:item}))
  await page.route('**/api/scholars/8', r=>r.fulfill({json:{id:'8',name:'林研究员',items:[item],interests:[],claimed:true}}))
  await page.goto('/achievements/7')
  await page.getByRole('button',{name:'收藏 知识图谱研究'}).click()
  await page.reload()
  await page.getByRole('link',{name:'林研究员'}).click()
  await page.getByText('关注学者',{exact:true}).click()
  await page.getByText('我的书房').click()
  await expect(page.getByRole('button',{name:/浏览历史/})).toContainText('2')
  await page.getByText('＋ 新建收藏夹').click()
  await page.getByLabel('收藏夹名称').fill('研究计划')
  await page.getByText('确认',{exact:true}).click()
  await page.getByLabel('选择收藏夹').selectOption('')
  await page.getByLabel(/移动收藏/).selectOption('研究计划')
  await page.reload()
  await expect(page.getByLabel(/移动收藏/)).toHaveValue('研究计划')
  await page.getByLabel('选择收藏夹').selectOption('研究计划')
  await page.getByText('删除收藏夹').click()
  await page.getByText('确认',{exact:true}).click()
  await expect(page.getByLabel(/移动收藏/)).toHaveValue('默认收藏夹')
  await page.getByRole('button',{name:/关注的学者/}).click()
  await page.getByText('取消关注').click()
  await expect(page.getByText('还没有关注学者')).toBeVisible()
  user = '12'
  await page.goto('/account')
  await expect(page.getByText('收藏夹里还没有成果')).toBeVisible()
  await expect(page.getByRole('button',{name:/浏览历史/})).toContainText('0')
})
