const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict');
let pw;try{pw=require('playwright')}catch{pw=require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const root=path.join(__dirname,'..'),base='https://result-chat.test',trainer='https://t.me/Dgmukhin';
const html=cp.execFileSync(path.join(__dirname,'.venv/Scripts/python.exe'),['-c',"from jinja2 import Environment,FileSystemLoader;from types import SimpleNamespace;e=Environment(loader=FileSystemLoader('bot/templates'),autoescape=True);print(e.get_template('result.html').render(request=SimpleNamespace(url=SimpleNamespace(path='/result')),message='',trainer='https://t.me/Dgmukhin'))"],{cwd:root,encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'}});
const report='Дмитрий, привет!\n'+('Полный русский отчёт 🏋️\n'.repeat(500));
(async()=>{const browser=await pw.chromium.launch({headless:true,channel:'msedge'});try{
 for(const scenario of ['miniapp','sdk-error','browser']){
  const context=await browser.newContext();const page=await context.newPage();let clicks=0;
  await page.addInitScript(text=>{if(location.origin==='https://result-chat.test')localStorage.setItem('ms_last_message',text)},report);
  await page.route(base+'/**',r=>{const p=new URL(r.request().url()).pathname;if(p==='/crm/style.css')return r.fulfill({contentType:'text/css',body:fs.readFileSync(path.join(__dirname,'static/crm.css'),'utf8')});if(p==='/api/report-for-telegram')return r.fulfill({contentType:'application/json',body:JSON.stringify({message:report,is_test:true})});if(p.startsWith('/api/')){clicks++;return r.fulfill({contentType:'application/json',body:'{"ok":true}'})}return r.fulfill({contentType:'text/html',body:html})});
  await page.route('https://telegram.org/js/telegram-web-app.js',r=>r.fulfill({contentType:'application/javascript',body:`window.opened=[];window.appClosed=false;window.Telegram={WebApp:{initData:${JSON.stringify(scenario==='browser'?'':'fixture')},ready(){},openTelegramLink(url){${scenario==='sdk-error'?"throw Error('fixture');":"window.opened.push(url);"}},close(){window.appClosed=true}}};`}));
  await page.route(trainer,r=>r.fulfill({contentType:'text/html',body:'Chat destination fixture'}));
  await page.goto(base+'/result');await page.waitForFunction(()=>!document.getElementById('copy').disabled);
  assert.equal(await page.locator('#report').inputValue(),report);
  if(scenario==='browser'){
   const href=await page.locator('#dm').getAttribute('href');assert.ok(href.startsWith('tg://resolve?domain=Dgmukhin&text='));assert.equal(decodeURIComponent(href.split('&text=')[1]),report);
   assert.equal(await page.locator('#short-dm').getAttribute('href'),trainer);
  }else if(scenario==='miniapp'){
   assert.equal(await page.locator('#dm').getAttribute('href'),trainer);
   await page.locator('#dm').click();await page.waitForFunction(()=>window.appClosed);
   assert.deepEqual(await page.evaluate(()=>window.opened),[trainer]);assert.equal(clicks,1);
   assert.equal(await page.locator('#report').inputValue(),report);
   await page.evaluate(()=>{window.appClosed=false});await page.locator('#short-dm').click();await page.waitForFunction(()=>window.appClosed);
   assert.deepEqual(await page.evaluate(()=>window.opened),[trainer,trainer]);
  }else{
   await Promise.all([page.waitForURL(trainer),page.locator('#dm').click()]);assert.equal(page.url(),trainer);
  }
  await context.close();
 }
 console.log('Result chat routing passed: Telegram SDK + close, HTTPS fallback, browser full draft, long report preserved and click tracking.');
}finally{await browser.close()}})().catch(e=>{console.error(e.message);process.exit(1)});
