const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),cp=require('node:child_process');
let pw;try{pw=require('playwright')}catch{pw=require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const root=path.join(__dirname,'..');
const html=cp.execFileSync(path.join(__dirname,'.venv/Scripts/python.exe'),['-c',"from jinja2 import Environment,FileSystemLoader;from types import SimpleNamespace;e=Environment(loader=FileSystemLoader('bot/templates'),autoescape=True);print(e.get_template('result.html').render(request=SimpleNamespace(url=SimpleNamespace(path='/result')),message='',trainer='https://t.me/Dgmukhin'))"],{cwd:root,encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'}});
const source=fs.readFileSync(path.join(root,'index.html'),'utf8'),font=source.match(/@font-face\s*\{[^}]+\}/)[0];
const css=font+'\n'+fs.readFileSync(path.join(__dirname,'static/crm.css'),'utf8');
const report='Дмитрий, привет! Прошёл мини-аудит MetaSystem.\n\n'+Array.from({length:35},(_,i)=>'Пункт '+(i+1)+': пример строки полного тестового отчёта.').join('\n')+'\n\nКод отчёта: TEST1234';
(async()=>{const browser=await pw.chromium.launch({headless:true,channel:'msedge'});try{
 const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.name));
 await page.route('https://result-layout.test/**',r=>{const p=new URL(r.request().url()).pathname;if(p==='/crm/style.css')return r.fulfill({contentType:'text/css',body:css});if(p==='/api/report-for-telegram')return r.fulfill({contentType:'application/json',body:JSON.stringify({message:report,is_test:true})});return r.fulfill({contentType:'text/html',body:html})});
 await page.route('https://telegram.org/js/telegram-web-app.js',r=>r.fulfill({contentType:'application/javascript',body:"window.Telegram={WebApp:{initData:'fixture',ready(){}}};"}));
 for(const width of [320,360,378,390,430,768]){
  await page.setViewportSize({width,height:590});await page.goto('https://result-layout.test/result');
  await page.waitForFunction(()=>!document.getElementById('copy').disabled);await page.evaluate(()=>document.fonts.ready);
  const bounds=await page.evaluate(()=>{const box=id=>{const r=document.getElementById(id).getBoundingClientRect();return{x:r.x,y:r.y,w:r.width,h:r.height,b:r.bottom}};return{copy:box('copy'),dm:box('dm'),report:box('report'),overflow:document.documentElement.scrollWidth>innerWidth,scroll:document.getElementById('report').scrollTop,nav:document.querySelectorAll('nav').length}});
  assert.ok(!bounds.overflow,'No horizontal overflow '+width);assert.ok(bounds.dm.y-bounds.copy.b>=12,'Buttons separated '+width);
  assert.ok(bounds.copy.h>=48&&bounds.dm.h>=48,'Touch targets '+width);assert.ok(bounds.report.h>=160,'Readable report '+width);
  assert.equal(bounds.scroll,0,'Report opens at start '+width);assert.equal(bounds.nav,0,'No duplicate navigation in Mini App');
  assert.equal(await page.locator('#report').inputValue(),report);
  if([378,390,768].includes(width))await page.screenshot({path:path.join(root,'preview/result-layout-'+width+'.png'),fullPage:true});
 }
 assert.equal(errors.length,0);console.log('Result layout: 6 widths passed; separate 48px buttons, report starts at top, full text preserved, no horizontal overflow.');
}finally{await browser.close()}})().catch(e=>{console.error(e.message);process.exit(1)});
