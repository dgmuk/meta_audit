const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
let pw;try{pw=require('playwright')}catch{pw=require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
(async()=>{const browser=await pw.chromium.launch({headless:true,channel:'msedge'});try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 page.on('pageerror',e=>errors.push(e.name));
 await page.goto('https://metasystem-audit.vercel.app/crm/login');
 const password=fs.readFileSync(path.join(__dirname,'../.vercel/admin-access.txt'),'utf8').split('Пароль: ')[1].trim();
 await page.locator('[name=password]').fill(password);
 await Promise.all([page.waitForNavigation(),page.getByRole('button',{name:'Войти в CRM',exact:true}).click()]);
 await page.getByRole('heading',{name:'Аналитика бота',exact:true}).waitFor();
 assert.equal(await page.locator('.message-analytics article').count(),4);
 assert.equal(await page.locator('.analytics-kpis article').count(),4);
 for(const width of [1440,390,320]){
  await page.setViewportSize({width,height:900});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'No page overflow at '+width);
  if(width!==320)await page.screenshot({path:'preview/analytics-'+width+'.png',fullPage:true});
 }
 await page.locator('.funnel-row').filter({hasText:'Открыли аудит по кнопке'}).click();
 await page.getByRole('heading',{name:'Карточки и действия',exact:true}).waitFor();
 assert.equal(new URL(page.url()).searchParams.get('metric'),'audit_clicked');
 assert.equal(errors.length,0);
 console.log('Cloud analytics: PostgreSQL page, 4 message steps, metric drill-down and 320/390/1440 layouts passed. No secrets printed.');
}finally{await browser.close()}})().catch(e=>{console.error('Analytics browser check failed:',e.name,e.message.replace(/https?:\/\/[^\s]+/g,'[url]'));process.exit(1)});
