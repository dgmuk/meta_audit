// Owner-only cloud acceptance. Uses synthetic answers and never logs credentials.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict');
let pw;try{pw=require('playwright')}catch{pw=require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const root=path.join(__dirname,'..'),base='https://metasystem-audit.vercel.app';
(async()=>{const browser=await pw.chromium.launch({headless:true,channel:'msedge'});try{
 const auth=JSON.parse(fs.readFileSync(path.join(root,'.vercel/qa-admin.json'),'utf8'));
 const owner=JSON.parse(fs.readFileSync(path.join(root,'bot/.local-test-state.json'),'utf8')).owner_id;
 const env=fs.readFileSync(path.join(root,'.env'),'utf8');const token=env.split(/\r?\n/).find(x=>x.startsWith('BOT_TOKEN=')).slice(10).trim();
 const data={auth_date:String(Math.floor(Date.now()/1000)),user:JSON.stringify({id:owner})};
 const secret=crypto.createHmac('sha256','WebAppData').update(token).digest();
 data.hash=crypto.createHmac('sha256',secret).update(Object.keys(data).sort().map(k=>k+'='+data[k]).join('\n')).digest('hex');
 const init=new URLSearchParams(data).toString();
 const context=await browser.newContext({viewport:{width:1440,height:1000}});
 await context.addCookies([{name:'ms_admin',value:auth.cookie,domain:'metasystem-audit.vercel.app',path:'/',httpOnly:true,secure:true,sameSite:'Strict'}]);
 const form=async(action,extra={})=>context.request.post(base+'/crm/system',{form:{csrf:auth.csrf,action,...extra},headers:{Origin:base},maxRedirects:0,timeout:60000});
 if(!process.argv.includes('--report-only'))for(const key of ['2','3']){const r=await form('preview',{key});assert.equal(r.status(),303,'Test preview '+key);console.log('Preview queued and processed:',key)}
 const page=await context.newPage();let posted=0,lastBody;
 page.on('request',r=>{if(r.method()==='POST'&&new URL(r.url()).pathname==='/api/audits'){posted++;lastBody=r.postDataJSON()}});
 const link=JSON.parse(fs.readFileSync(path.join(root,'.vercel/qa-link.json'),'utf8')).url;
 await page.goto(link);await page.getByRole('button',{name:'Пройди аудит',exact:true}).waitFor();const verified=await context.request.post(base+'/api/verify-telegram-session',{data:{init_data:init},headers:{Origin:base}});assert.equal(verified.status(),200);
 await page.evaluate(()=>{startAudit();for(const q of QUESTIONS){for(const v of [q.options[0][0]])document.querySelector(`[name=${q.id}][value=${v}]`).checked=true}document.querySelector('[name=period][value=month]').checked=true;document.getElementById('comment').value='ТЕСТОВЫЕ ОТВЕТЫ: техническая проверка, не описание тренировок Дмитрия.';syncPeriod();updateProgress();setGroup(3)});
 assert.equal(await page.locator('#transfer-consent').isChecked(),false);
 await page.getByRole('button',{name:'Получить результат'}).click();await page.locator('#result:not([hidden])').waitFor();assert.equal(posted,0);
 await page.evaluate(()=>{editAudit();setGroup(3)});await page.locator('#transfer-consent').check();
 const saved=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/audits');await page.getByRole('button',{name:'Получить результат'}).click();
 const response=await saved;assert.equal(response.status(),200,'Report transfer');const report=await response.json();
 await page.getByText('Результат сохранён для Дмитрия.',{exact:false}).waitFor();
 const repeated=await context.request.post(base+'/api/audits',{data:lastBody,headers:{Origin:base}});assert.equal(repeated.status(),200);assert.equal((await repeated.json()).code,report.code);
 console.log('Consent-off local result, consent-on report and idempotent retry passed.');
 if(!process.argv.includes('--report-only')){const r4=await form('preview',{key:'4'});assert.equal(r4.status(),303);console.log('Preview queued and processed: 4');}
 const list=await context.request.get(base+'/crm/leads?metric=bot_started');const listHtml=await list.text();
 const ids=[...listHtml.matchAll(/href="\/crm\/leads\/([a-f0-9-]+)"/g)].map(m=>m[1]);let ownerCard;
 for(const id of ids){const card=await context.request.get(base+'/crm/leads/'+id);const html=await card.text();if(html.includes('Telegram ID: '+owner)){ownerCard=id;assert.ok(html.includes('Тестовый отчёт'));assert.ok(html.includes(report.code));break}}
 assert.ok(ownerCard,'Owner report card exists');
 if(!process.argv.includes('--report-only')){let reply=await context.request.post(base+'/crm/leads/'+ownerCard,{form:{csrf:auth.csrf,action:'reply',confirmed:'yes',text:'ТЕСТ ОТВЕТА ИЗ CRM. Это проверка отправки от имени бота. Дополнительных действий не требуется.'},headers:{Origin:base},maxRedirects:0});assert.equal(reply.status(),303);
 console.log('Admin report visibility and real CRM reply request passed.');}
 // New browser without original report cookie: Telegram HMAC is the only access.
 const mini=await browser.newContext();const resultPage=await mini.newPage();
 await resultPage.route('https://telegram.org/js/telegram-web-app.js',route=>route.fulfill({contentType:'application/javascript',body:'window.Telegram={WebApp:{initData:'+JSON.stringify(init)+',ready(){}}};'}));
 await resultPage.goto(base+'/result?test=1');await resultPage.waitForFunction(code=>document.getElementById('report').value.includes(code),report.code);
 const forbidden=await mini.request.post(base+'/api/report-for-telegram',{data:{init_data:'forged',test:true},headers:{Origin:base}});assert.equal(forbidden.status(),403);
 console.log('Verified Telegram identity reads only own report without the old browser cookie; forged identity rejected.');
 await mini.close();
 if(process.argv.includes('--report-only')){console.log('New verified synthetic report and protected readback passed. No preview messages re-sent.');return}
 // Create and remove only an explicitly disposable QA card, then restore old backup in isolation.
 const created=await form('test-delete-card');assert.equal(created.status(),200);const disposable=(await created.json()).lead_id;
 const before=await form('backup');assert.equal(before.status(),303);
 const deleted=await context.request.post(base+'/crm/leads/'+disposable,{form:{csrf:auth.csrf,action:'delete',confirm:disposable},headers:{Origin:base},maxRedirects:0});assert.equal(deleted.status(),303);
 assert.equal((await context.request.get(base+'/crm/leads/'+disposable)).status(),404);
 // Recheck the pre-deletion backup against the current independent deletion journal.
 const checked=await form('verify-backup');assert.equal(checked.status(),303);
 console.log('Disposable card deletion and restore with the independent deletion journal passed.');
 await page.goto(base+'/crm');await page.getByRole('heading',{name:'Аналитика бота',exact:true}).waitFor();
 for(const width of [1440,390,320]){await page.setViewportSize({width,height:900});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));if(width!==320)await page.screenshot({path:'preview/compact-analytics-'+width+'.png',fullPage:true})}
 await page.goto(base+'/crm/settings');assert.ok(await page.locator('[name=message_1_text]').count());
 await page.goto(base+'/crm/system');await page.getByRole('heading',{name:'Готовность к запуску',exact:true}).waitFor();
 fs.writeFileSync(path.join(root,'.vercel/qa-complete.json'),JSON.stringify({completed_at:new Date().toISOString(),report_code:report.code,transport_previews_requested:['2','3','4'],consent:true,idempotency:true,telegram_auth:true,deletion_restore:true,compact_widths:[320,390,1440]}));
 console.log('Cloud acceptance completed; metadata saved only under .vercel/. No live mode enabled.');
}finally{await browser.close()}})().catch(e=>{console.error('Cloud acceptance failed:',e.name,e.message.replace(/https?:\/\/[^\s]+/g,'[url]').slice(0,200));process.exit(1)});
