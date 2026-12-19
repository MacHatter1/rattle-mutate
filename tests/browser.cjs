// Optional browser smoke and accessibility checks. Runtime is Python only.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const {pathToFileURL} = require('node:url')
const {AxeBuilder} = require('@axe-core/playwright')
const engine = process.env.BROWSER || 'chromium'
const browserType = require('playwright')[engine]
const preview = Boolean(process.argv[2])
const url = pathToFileURL(path.resolve(process.argv[2] || 'demo.html')).href

async function main() {
  const browser = await browserType.launch(engine === 'chromium' && process.env.CHROMIUM_PATH
    ? {executablePath: process.env.CHROMIUM_PATH} : {})
  try {
    for (const width of [1280, 390, 320, 768, 988]) {
      const context = await browser.newContext({
        offline:true, viewport:{width,height:880},
        reducedMotion:'reduce', hasTouch:width < 600, isMobile:width < 600 && engine !== 'firefox'
      })
      const errors=[]
      const page=await context.newPage()
      page.setDefaultTimeout(6500)
      page.on('pageerror',e=>errors.push(e.message))
      page.on('request',r=>{if (/^https?:/.test(r.url())) errors.push(r.url())})
      await page.goto(url)
      const button=name=>page.getByRole('button',{name})
      const heading=name=>page.getByRole('heading',{name})
      await heading('ceiling').waitFor()
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width)
      if (process.env.SCREENSHOTS) await page.screenshot({
        path:path.join(process.env.SCREENSHOTS, engine+width+'.png'),fullPage:true,caret:'initial'
      })
      if (width===1280 || width===390) {
        const scan=await new AxeBuilder({page}).options({preload:false}).analyze()
        assert.deepEqual(scan.violations.map(v=>[v.id,v.nodes[0].failureSummary,v.nodes[0].target]),[])
      }
      if (!preview) {
        const slider=page.getByRole('slider',{name:'Input volume'})
        await slider.press('Home')
        assert.match(await slider.getAttribute('aria-valuetext'),/^0, original 0, edited 0$/)
        await button('First difference').click()
        assert.match(await slider.getAttribute('aria-valuetext'),/^97, original 96, edited 0$/)
        await button(/^Rejected/).click()
        await button('Next mutation').click()
        await heading('limiter').waitFor()
        await page.getByText(/Verifier output/).click()
        await page.getByRole('region',{name:'Selected mutation'}).getByText(/has goals that/).waitFor()
        const patch=page.waitForEvent('download')
        await button('Save patch').click()
        assert.match(fs.readFileSync(await (await patch).path(),'utf8'),/^--- a\/src\/lib.rt\n/)
        await button(/^Survived/).click()
        await button(/Baseline passed/).click()
        await heading('Verification controls').waitFor()
        await page.keyboard.press('Escape')
        await button(/All edits/).click()
        await page.getByRole('searchbox').fill('gate')
        await heading('gate').waitFor()
        await page.getByRole('searchbox').fill('unknown-name')
        await button('Reset filters').click()
        const json = page.waitForEvent('download')
        await button('Export JSON').click()
        const report = JSON.parse(fs.readFileSync(await (await json).path(),'utf8'))
        assert.equal(report.summary.total,11)
        assert.equal(report.summary.survived,4)
      }
      assert.deepEqual(errors,[])
      console.log(engine,browser.version(),width,'passed')
      await context.close()
    }
  } finally { await browser.close() }
}
main().catch(e=>{console.error(e);process.exitCode=1})
