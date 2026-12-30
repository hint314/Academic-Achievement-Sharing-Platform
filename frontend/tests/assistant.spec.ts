import { test, expect } from '@playwright/test'

test('访客使用独立助手须登录，保留返回路径', async ({page}) => {
  await page.route('**/api/auth/me', r=>r.fulfill({status:401}))
  await page.goto('/assistant')
  await expect(page).toHaveURL(/login\?next=(%2F|\/)assistant/)
})

for (const width of [320,390,768,1440]) test('学术助手引用、追问与账号隔离 ' + width, async ({page}) => {
  await page.setViewportSize({width,height:850})
  let owner='12'
  await page.route('**/api/auth/me', r=>r.fulfill({json:{
    account:{id:owner,role:'USER',login_name:'研究员'},csrf_token:'fixture'
  }}))
  const requests: {question:string; history:{question:string; tool:string; ids:string[]}[]}[] = []
  const title = '可验证的论文' + 'A'.repeat(95)
  const source = {id:'9007199254740993',title,authors:['李明'],year:2025,synthetic:true,
    excerpt:'<script>不执行</script>',note:'来自摘要的解读'}
  await page.route('**/api/me/ai/assistant', r=>{
    requests.push(r.request().postDataJSON())
    if (requests.length === 3) return r.fulfill({status:429,json:{detail:'额度不足'}})
    return r.fulfill({json:{tool:'find',message:'匹配 1 项',sources:[source],limited:false}})
  })
  await page.goto('/assistant')
  const field = page.locator('#question')
  const send = page.getByRole('button',{name:'发送问题'})
  await page.getByRole('button',{name:/查找题名含/}).click()
  await expect(field).toBeFocused()
  await send.click()
  await expect(page.getByRole('link',{name:/核对站内来源/})).toHaveAttribute('href','/achievements/'+source.id)
  await expect(page.locator('blockquote')).toContainText(source.excerpt)
  await expect(page.locator('blockquote script')).toHaveCount(0)
  await expect(page.getByText(/模拟数据 · 2025/)).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  await page.evaluate(()=>window.scrollTo(0,0))
  if (process.env.AASP_QA_OUTPUT) await page.screenshot({path:process.env.AASP_QA_OUTPUT+'/assistant-'+width+'.png',fullPage:true})
  await page.reload()
  await page.getByText('追问这篇').click()
  await field.press('Control+Enter')
  await expect(page.locator('.assistant article')).toHaveCount(2)
  expect(requests[1]!.history).toEqual([{question:requests[0]!.question,tool:'find',ids:[source.id]}])
  await field.fill('统计数据')
  await send.click()
  await expect(page.getByText('额度不足')).toBeVisible()
  await expect(field).toHaveValue('统计数据')
  await page.getByText('清空对话').click()
  await expect(page.locator('.assistant article')).toHaveCount(0)
  await field.fill('重新查询')
  await send.click()
  await expect(page.locator('.assistant article')).toHaveCount(1)
  expect(requests[3]!.history).toEqual([])
  owner='13'
  await page.reload()
  await expect(field).toBeVisible()
  await expect(page.locator('.assistant article')).toHaveCount(0)
})

for (const width of [320,1440]) test('选择论文对比与全文问答 '+width, async ({page})=>{
  await page.setViewportSize({width,height:840})
  await page.route('**/api/auth/me',r=>r.fulfill({json:{
    account:{id:'12',role:'USER',login_name:'研究员'},csrf_token:'fixture'
  }}))
  const sources=['1','2','3','4'].map(id=>({id,title:'文献'+id,authors:[],year:2025,
    paper:true,synthetic:false,excerpt:'rainfall measured',note:''}))
  await page.route('**/api/me/ai/assistant',r=>{
    const {mode,ids,pdf} = r.request().postDataJSON()
    if (mode==='compare') {
      expect(ids).toEqual(['2','1'])
      return r.fulfill({json:{tool:mode,message:'比较结果',sources:[sources[1],sources[0]]}})
    }
    if (mode==='fulltext') {
      expect(ids).toEqual(['2'])
      expect(pdf).toBe(true)
      return r.fulfill({json:{tool:mode,message:'正文依据',sources:[{...sources[1],pmcid:'PMC123',location:'PDF 第 3 页',
        passages:[{location:'PDF 第 8 页',note:'雨量增加',excerpt:'rainfall increased'}]}]}})
    }
    return r.fulfill({json:{tool:'find',message:'查询',sources}})
  })
  await page.goto('/assistant')
  await page.locator('#question').fill('查文献')
  await page.getByText('发送问题').click()
  await page.getByText('加入对比').nth(1).click()
  await page.getByText('加入对比').first().click()
  await page.getByText('加入对比').first().click()
  await expect(page.getByText('加入对比')).toBeDisabled()
  await page.getByText('移出对比').last().click()
  await page.getByText('填入对比问题').click()
  await page.getByText('对比论文',{exact:true}).click()
  await expect(page.getByText('比较结果')).toBeVisible()
  await page.getByText('全文问答',{exact:true}).first().click()
  await page.getByLabel('按 PDF 页码查证').check()
  await page.getByRole('button',{name:'移除',exact:true}).click()
  await expect(page.getByText(/摘要对比 · 已选/)).toHaveCount(0)
  await page.getByText('全文问答',{exact:true}).first().click()
  await expect(page.getByLabel('按 PDF 页码查证')).not.toBeChecked()
  await page.getByLabel('按 PDF 页码查证').check()
  await page.locator('#question').fill('降雨量是多少，趋势如何')
  await page.getByText('询问全文').click()
  await expect(page.getByText('PDF 第 3 页')).toBeVisible()
  await expect(page.getByText('PDF 第 8 页')).toBeVisible()
  await expect(page.getByText('rainfall increased')).toBeVisible()
  await expect(page.getByText(/核对开放正文/)).toHaveAttribute('href','https://pmc.ncbi.nlm.nih.gov/articles/PMC123/')
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
})
