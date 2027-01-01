import { chromium } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { settleFiniteAnimations } from '../../axe-settle.mjs'

const dist = path.resolve('dist')
const server = createServer(async (req, res) => {
  const relative = req.url === '/' ? 'index.html' : req.url.slice(1)
  if (!/^([a-z0-9._-]+\/)*[a-z0-9._-]+$/i.test(relative) || relative.includes('..')) {
    res.writeHead(404).end(); return
  }
  try {
    const file = await readFile(path.join(dist, relative))
    res.writeHead(200, {'Content-Type': relative.endsWith('.js')?'application/javascript':relative.endsWith('.css')?'text/css':'text/html; charset=utf-8'})
    res.end(file)
  } catch { res.writeHead(404).end() }
})
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
let browser
try {
  browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || undefined})
  for (const width of [320,390,1280]) {
    const context=await browser.newContext({viewport:{width,height:800}})
    const page=await context.newPage()
    await page.goto(`http://127.0.0.1:${server.address().port}/`)
    await page.getByRole('heading',{name:'Build fixture'}).waitFor()
    await page.keyboard.press('Tab')
    assert.equal(await page.evaluate(()=>document.activeElement?.textContent),'Select')
    await page.keyboard.press('Enter')
    assert.equal(await page.getByRole('status').textContent(),'1 selected')
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width)
    await settleFiniteAnimations(page,`build fixture ${width}px`)
    const result=await new AxeBuilder({page}).analyze()
    assert.deepEqual(result.violations.map(v=>v.id),[])
    console.log(`fixture ${width}px: keyboard, live status, no horizontal overflow, zero axe violations`)
    await context.close()
  }
} finally {
  await browser?.close()
  await new Promise(resolve=>server.close(resolve))
}
