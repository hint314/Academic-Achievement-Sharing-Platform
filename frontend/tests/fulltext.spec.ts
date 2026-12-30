import { expect, test } from '@playwright/test'

// 自制两页 PDF，持续集成不访问出版商。
function fixture(blank = false) {
  const text = blank ? ' ' : 'BT /F1 16 Tf 40 420 Td (Academic reading sample) Tj ET'
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
    ...[1,2].map(()=> '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 350 500] /Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>'),
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    '<< /Length '+text.length+' >>\nstream\n'+text+'\nendstream',
  ]
  let body = '%PDF-1.4\n', xref = 'xref\n0 7\n0000000000 65535 f \n'
  objects.forEach((o,i)=>{
    xref += String(body.length).padStart(10,'0')+' 00000 n \n'
    body += (i+1)+' 0 obj\n'+o+'\nendobj\n'
  })
  return body+xref+'trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n'+body.length+'\n%%EOF'
}

test('旧论文的 PDF 翻页、搜索、下载、阅读进度和 HTML 正文',async({page})=>{
  await page.setViewportSize({width:390,height:844})
  await page.route('**/api/auth/me',r=>r.fulfill({status:401}))
  await page.route('**/api/achievements/873',r=>r.fulfill({json:{id:'873',title:'Reading sample',version:'1',achievement_type:'paper',
    open_access_status:'OPEN',authors:[],sources:[],type_details:{},updated_at:'2026-01-01'}}))
  await page.route('**/api/achievements/873/fulltext',r=>r.fulfill({json:{pdf:true,html:'https://europepmc.org/articles/PMC123'}}))
  await page.route('**/api/achievements/873/fulltext/pdf',r=>r.fulfill({contentType:'application/pdf',body:fixture()}))
  await page.route('**/api/achievements/873/fulltext/article',r=>r.fulfill({json:{sections:[['heading','Results'],['text','Full text sample.'],['text','正文段落。'.repeat(160)],['heading','Discussion'],['text','讨论内容。'.repeat(180)]]}}))
  await page.goto('/achievements/873')
  await page.getByText('阅读 PDF',{exact:true}).click()
  await expect(page.locator('.pdf-page canvas')).toBeVisible({timeout:15000})
  const expand = page.getByRole('button',{name:'全屏阅读'})
  await expand.evaluate(button => (button as HTMLButtonElement).click())
  await expect(page.getByRole('button',{name:'退出全屏'})).toBeFocused()
  await expect(page.locator('.site-header')).toHaveAttribute('inert','')
  await page.keyboard.press('Escape')
  await expect(expand).toBeFocused()
  await expect(page.locator('.site-header')).not.toHaveAttribute('inert','')
  const layer = page.getByRole('group',{name:'PDF 第 1 页正文'})
  await expect(layer).toContainText('Academic reading sample')
  expect(await layer.ariaSnapshot()).toContain('Academic reading sample')
  const line = layer.locator('span').first()
  const initial = (await line.boundingBox())!.width
  expect(initial).toBeGreaterThan(50)
  await page.getByLabel('放大',{exact:true}).click()
  await expect.poll(async()=> (await line.boundingBox())?.width ?? 0).toBeGreaterThan(initial * 1.15)
  await page.setViewportSize({width:1440,height:900})
  await expect.poll(async()=> (await line.boundingBox())?.width ?? 0).toBeGreaterThan(initial * 2)
  await line.selectText()
  expect(await page.evaluate(()=>window.getSelection()?.toString())).toContain('Academic reading sample')
  await page.getByText('下一页',{exact:true}).click()
  await expect(page.getByRole('group',{name:'PDF 第 2 页正文'})).toContainText('Academic reading sample')
  await expect.poll(()=>page.evaluate(()=>localStorage.getItem('aasp:pdf:873:1'))).toBe('2')
  await page.reload()
  await expect(page.getByLabel('页码')).toHaveValue('2')
  await page.getByLabel('在论文中查找').fill('Academic')
  await page.getByText('查找下一页').click()
  await expect(page.locator('small[role=status]').filter({hasText:/Academic reading sample/})).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByText('下载 PDF').click()
  expect((await download).suggestedFilename()).toBe('AASP-873.pdf')
  await page.getByText('HTML 全文').click()
  await expect(page.getByText('Full text sample.')).toBeVisible()
  await page.getByLabel('放大字号').click()
  await expect(page.getByText('Full text sample.')).toHaveCSS('font-size', '20px')
  await page.getByLabel('跳至章节').selectOption('0')
  await expect(page.locator('#chapter-0')).toBeFocused()
  await page.setViewportSize({width:320,height:600})
  const larger = page.getByLabel('放大字号')
  for (let i=0;i<3;i++) await larger.click()
  await expect(larger).toBeDisabled()
  await expect(page.getByText('Full text sample.')).toHaveCSS('font-size','26px')
  await page.getByLabel('跳至章节').selectOption('3')
  await expect(page.locator('#chapter-3')).toBeFocused()
  await expect(page.locator('#chapter-3')).toBeInViewport()
  await expect.poll(() => page.evaluate(() => document.querySelector('#chapter-3')!.getBoundingClientRect().top
    >= document.querySelector('.reading-tools')!.getBoundingClientRect().bottom)).toBe(true)
  expect(await page.evaluate(()=>document.body.scrollWidth<=innerWidth)).toBeTruthy()
})

test('扫描页显示文字缺失提示，保留画布及翻页',async({page})=>{
  await page.setViewportSize({width:320,height:640})
  await page.route('**/api/auth/me',r=>r.fulfill({status:401}))
  await page.route('**/api/achievements/873',r=>r.fulfill({json:{id:'873',title:'扫描件',version:'1',achievement_type:'paper',
    open_access_status:'OPEN',authors:[],sources:[],type_details:{},updated_at:'2026-01-01'}}))
  await page.route('**/api/achievements/873/fulltext',r=>r.fulfill({json:{pdf:true}}))
  await page.route('**/api/achievements/873/fulltext/pdf',r=>r.fulfill({contentType:'application/pdf',body:fixture(true)}))
  await page.goto('/achievements/873/read?format=pdf')
  await expect(page.getByText(/本页没有可提取文字/)).toBeVisible()
  await page.getByText('下一页',{exact:true}).click()
  await expect(page.getByRole('group',{name:'PDF 第 2 页正文'})).toBeAttached()
  await expect(page.locator('.pdf-page canvas')).toBeVisible()
})
