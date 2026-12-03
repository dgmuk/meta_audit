const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
let pw;try{pw=require('playwright')}catch{pw=require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const server=require('./model.cjs');
(async()=>{
const browser=await pw.chromium.launch({headless:true,channel:'msedge'});
const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
page.on('pageerror',e=>errors.push(e.message));
await page.goto('http://127.0.0.1:8000/audit/');
await page.waitForSelector('#transfer-consent',{state:'attached'});
assert.equal(await page.locator('#transfer-consent').isChecked(),false);
assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
// Same 25,600 combinations as the existing regression suite, compare server and browser.
const profiles=[];
for(const goal of ['fat','muscle','recomp','strength'])for(const load of ['rule','coach','feel','repeat'])for(const log of ['full','basic','partial','none'])for(const food of ['tracked','plan','healthy','none'])for(const period of ['short','month','two','long','none'])for(const recovery of ['tracked','mental','late','none'])for(const adjust of ['data','calendar','react','fixed','coach'])profiles.push({goal,load,log,food,metrics:['weight','measure','photo','strength'],period,recovery,adjust,concern:['unclear'],comment:'Проверка\nрусского текста'});
assert.equal(profiles.length,25600);
const client=await page.evaluate(profiles=>profiles.map(a=>({result:model(a),message:messageFor(a,model(a))})),profiles);
for(let i=0;i<profiles.length;i++)assert.equal(JSON.stringify(server.run(profiles[i])),JSON.stringify(client[i]));
await page.getByRole('button',{name:'Пройди аудит',exact:true}).click();
await page.evaluate(()=>{for(const q of QUESTIONS){const values=q.multi?[q.options[0][0]]:[q.options[0][0]];for(const value of values)document.querySelector(`[name=${q.id}][value=${value}]`).checked=true}document.querySelector('[name=period][value=month]').checked=true;syncPeriod();updateProgress();setGroup(3)});
await page.screenshot({path:'preview/bot-consent-mobile.png',fullPage:true});
// Without consent: only technical event, never answer payload.
const requests=[];page.on('request',r=>{if(r.url().includes('/api/audits'))requests.push(r)});
await page.getByRole('button',{name:'Получить результат'}).click();
await page.waitForSelector('#result:not([hidden])');assert.equal(requests.length,0);
await page.screenshot({path:'preview/bot-result-mobile.png',fullPage:true});
// Test an opted-in submission with a mocked API response; real endpoint is exercised by pytest.
await page.route('**/api/audits',async route=>{
 const body=route.request().postDataJSON();assert.equal(body.consent,true);assert.ok(body.submission_id);assert.equal(body.answers.goal,'fat');
 await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({code:'TEST42',message:server.run(body.answers).message+'\n\nКод отчёта: TEST42'})});
});
await page.evaluate(()=>{editAudit();setGroup(3);const c=document.getElementById('transfer-consent');c.disabled=false;c.checked=true;showResult()});
await page.getByText('Результат сохранён для Дмитрия.',{exact:false}).waitFor();
assert.ok((await page.locator('#message').inputValue()).endsWith('TEST42'));
await page.goto('http://127.0.0.1:8000/crm/login');
assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
await page.screenshot({path:'preview/bot-crm-login-mobile.png',fullPage:true});
assert.equal(errors.length,0,errors.join('\n'));
await browser.close();
const report={profiles:profiles.length,checks:['Сервер и клиент: model() и messageFor() совпадают','Согласие изначально выключено','Без согласия нет POST ответов','Передача с согласием обновляет текст и код','Мобильная ширина без переполнения'],errors};
fs.writeFileSync('bot/integration-results.json',JSON.stringify(report,null,2));console.log(JSON.stringify(report,null,2));
})().catch(e=>{console.error(e);process.exit(1)});
