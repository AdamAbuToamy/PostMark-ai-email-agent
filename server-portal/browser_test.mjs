// Real-browser HTTP/path-prefix regression; synthetic fixture only.
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
const require=createRequire(import.meta.url)
const {chromium}=require('../browser/node_modules/playwright')
const base=process.env.PORTAL_TEST_ORIGIN??'http://portaltest:19090'
const browser=await chromium.launch({headless:true,chromiumSandbox:true,args:[
  '--host-resolver-rules=MAP portaltest 127.0.0.1,MAP adamserver.portal-test 127.0.0.1','--no-proxy-server']})
try {
 const page=await browser.newPage({viewport:{width:390,height:844}})
 const errors=[],requests=[]
 page.on('pageerror',error=>errors.push(error.message))
 page.on('request',request=>requests.push(new URL(request.url()).pathname))
 await page.goto(base+'/')
 assert.equal(new URL(page.url()).pathname,'/login/')
 await page.getByLabel('المستخدم',{exact:true}).fill('adam')
 await page.getByLabel('كلمة المرور',{exact:true}).fill('twelve-chars')
 await page.getByRole('button',{name:'تسجيل الدخول',exact:true}).click()
 await page.waitForURL(base+'/')
 await page.getByRole('link',{name:'فتح التطبيق'}).waitFor()
 assert.equal(await page.getByText('Email Agent',{exact:true}).count(),1)
 if(process.env.PORTAL_SCREENSHOT)await page.screenshot({path:process.env.PORTAL_SCREENSHOT,fullPage:true})
 await page.getByRole('link',{name:'فتح التطبيق'}).click()
 await page.waitForURL(base+'/apps/email-agent/')
 await page.locator('.v5-topbar').waitFor()
 assert.equal(await page.evaluate(()=>window.isSecureContext),false)
 const browserRequest=path=>page.evaluate(async url=>{
  const response=await fetch(url,{cache:'no-store',redirect:'manual'})
  return {status:response.status,challenge:response.headers.get('www-authenticate')}
 },base+path)
 const account=await browserRequest('/apps/email-agent/api/accounts')
 assert.equal(account.status,200)
 assert.equal(account.challenge,null)
 await page.waitForTimeout(1000)
 assert.equal(requests.some(path=>path.startsWith('/api/')),false,'API requests must retain the application prefix')
 assert.equal(errors.length,0,errors.join('\n'))
 await page.goto(base+'/apps/email-agent/categories?account=university')
 await page.locator('.v5-topbar').waitFor()
 assert.equal(new URL(page.url()).pathname,'/apps/email-agent/categories')
 const session=(await page.context().cookies()).find(cookie=>cookie.name==='server_portal_session')
 await page.goto(base+'/')
 await page.getByRole('button',{name:'تسجيل الخروج'}).click()
 await page.waitForURL(base+'/login/')
 const blocked=await page.goto(base+'/apps/email-agent/api/accounts')
 assert.equal(blocked.status(),401)
 await page.context().addCookies([session])
 const replayed=await page.reload()
 assert.equal(replayed.status(),401,'Revoked cookies must not replay')
 await page.goto(base+'/apps/email-agent/')
 assert.equal(new URL(page.url()).pathname,'/login/')
 console.log('PASS: mobile viewport, real HTTP login, live app card, prefixed UI/assets/API, no second password, logout and replay denial')
} finally {await browser.close()}
