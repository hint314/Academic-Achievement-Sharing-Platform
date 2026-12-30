import { expect, test } from '@playwright/test'
import { collaboration, paperGraph } from '../src/relations'

const work={id:'7',title:'Graph embedding models',year:2025}
const match={id:'9',title:'Embedding for language',year:2023}
test('题名匹配优先，重复记录不形成自环',()=>{
  const data=paperGraph(work,[work,{...work,id:'8',title:'Architecture'},match,match],'Learning')
  expect(data.nodes.map(n=>n.id)).toEqual(['7','9','8'])
  expect(data.nodes[1]?.evidence).toContain('embedding')
  expect(data.edges).toHaveLength(2)
})
test('只计算与起点重合的不同论文',()=>{
  const data=collaboration([{id:'a',name:'A',works:[work,work]},{id:'b',name:'B',works:[work,work,match]},{id:'c',name:'C',works:[match]}],'')
  expect(data.edges).toEqual([{a:'a',b:'b',weight:1}])
})
for(const width of [1360,390,320]){
  test('起点检索、选点、缩放、切换与筛选 '+width,async({page})=>{
    await page.setViewportSize({width,height:900})
    await page.route('**/api/**',route=>{
      const path=new URL(route.request().url()).pathname
      if(path.endsWith('/me'))return route.fulfill({status:401})
      const json=path.endsWith('/achievements')?{items:[work,match]}:
        path.includes('/achievements/')?{...path.endsWith('/9')?match:work,achievement_type:'paper',authors:[{id:'509548',name:'A',role:'AUTHOR'},{id:'31',name:'B',role:'AUTHOR'}]}:
        path.includes('/scholars/')?{name:'A',items:[{...work,achievement_type:'paper'}]}:
        {groups:[{id:'64',name:'North',works:[work]},{id:'21',name:'South',works:[work]}],scope:'机构署名'}
      return route.fulfill({json})
    })
    await page.goto('/graph?mode=paper&q=embedding')
    await page.getByRole('button',{name:/Graph embedding/}).click()
    await page.locator('svg [role=button]').nth(1).click()
    await expect(page.locator('aside h3')).toHaveText(match.title)
    await page.getByLabel('放大图谱').click()
    await expect(page.getByLabel('重置图谱')).toHaveText('150%')
    const nodes = page.locator('svg [role=button]')
    await nodes.first().press('ArrowRight')
    await expect(nodes.nth(1)).toBeFocused()
    await expect(nodes.nth(1)).toBeInViewport()
    await nodes.nth(1).press('Enter')
    await page.getByText('仅看列表').click()
    await expect(page.locator('.stage')).toBeHidden()
    await page.getByText('定位选中项',{exact:false}).click()
    await expect(page.locator('aside h3')).toBeFocused()
    await page.getByText('显示图谱').click()
    await page.getByText('以此为起点').click()
    await expect(page.locator('h2')).toHaveText(match.title)
    await page.getByText('学者合作',{exact:true}).click()
    await page.locator('svg [role=button]').nth(1).press('Enter')
    await expect(page.locator('aside h3')).toHaveText('B')
    await page.getByText('返回起点').click()
    await page.locator('.indexes button').first().press('Space')
    await expect(page.locator('aside h3')).toHaveText('B')
    await page.getByText('机构合作',{exact:true}).click()
    await expect(page.locator('.stage line')).toHaveCount(1)
    await page.getByLabel('筛选共同论文').fill('missing')
    await page.getByText('清空条件').click()
    await expect(page.locator('.stage line')).toHaveCount(1)
    expect(await page.evaluate(()=>document.body.scrollWidth)).toBeLessThanOrEqual(width)
  })
}
