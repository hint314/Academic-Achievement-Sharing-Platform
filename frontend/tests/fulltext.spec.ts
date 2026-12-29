import { expect, test } from '@playwright/test'

// 自制两页 PDF，持续集成不访问出版商。
function fixture() {
  const text = 'BT /F1 16 Tf 40 420 Td (Academic reading sample) Tj ET'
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
  await page.route('**/api/achievements/873/fulltext/article',r=>r.fulfill({json:{sections:[['heading','Results'],['text','Full text sample.']]}}))
  await page.goto('/achievements/873')
  await page.getByText('阅读 PDF',{exact:true}).click()
  await expect(page.locator('canvas')).toBeVisible({timeout:15000})
  await page.getByText('下一页',{exact:true}).click()
  await expect.poll(()=>page.evaluate(()=>localStorage.getItem('aasp:pdf:873:1'))).toBe('2')
  await page.reload()
  await expect(page.getByLabel('页码')).toHaveValue('2')
  await page.getByLabel('在论文中查找').fill('Academic')
  await page.getByText('查找下一页').click()
  await expect(page.getByText(/Academic reading sample/)).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByText('下载 PDF').click()
  expect((await download).suggestedFilename()).toBe('AASP-873.pdf')
  await page.getByText('HTML 全文').click()
  await expect(page.getByText('Full text sample.')).toBeVisible()
  expect(await page.evaluate(()=>document.body.scrollWidth<=innerWidth)).toBeTruthy()
})
