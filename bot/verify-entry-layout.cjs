const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict');
let pw;try{pw=require('playwright')}catch{pw=require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const root=path.join(__dirname,'..'),base=process.argv.includes('--cloud')?'https://metasystem-audit.vercel.app':'https://entry-layout.test';
const html=cp.execFileSync(path.join(__dirname,'.venv/Scripts/python.exe'),['-c',"from jinja2 import Environment,FileSystemLoader;from types import SimpleNamespace;e=Environment(loader=FileSystemLoader('bot/templates'),autoescape=True);print(e.get_template('entry.html').render(request=SimpleNamespace(url=SimpleNamespace(path='/entry/ig_bio_page')),tag='ig_bio_page',button_url='/b/ig_bio_page?via=page'))"],{cwd:root,encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'}});
const font=fs.readFileSync(path.join(root,'index.html'),'utf8').match(/@font-face\s*\{[^}]+\}/)[0],css=font+'\n'+fs.readFileSync(path.join(__dirname,'static/crm.css'),'utf8');
(async()=>{const browser=await pw.chromium.launch({headless:true,channel:'msedge'});try{
 const page=await browser.newPage();let views=0;
 await page.route(base+'/api/entry-view',r=>{views++;return r.fulfill({contentType:'application/json',body:'{"ok":true}'})});
 await page.route(base+'/b/**',r=>r.fulfill({contentType:'text/html',body:'Telegram redirect fixture'}));
 if(!process.argv.includes('--cloud')){await page.route(base+'/crm/style.css',r=>r.fulfill({contentType:'text/css',body:css}));await page.route(base+'/entry/**',r=>r.fulfill({contentType:'text/html',body:html}))}
 for(const width of [320,390,1440]){
  await page.setViewportSize({width,height:700});await page.goto(base+'/entry/ig_bio_page');await page.evaluate(()=>document.fonts.ready);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));assert.equal(await page.locator('input,textarea,form').count(),0);
  const cta=page.getByRole('link',{name:'Получить урок в Telegram',exact:true});assert.equal(await cta.getAttribute('href'),'/b/ig_bio_page?via=page');
  assert.ok((await cta.boundingBox()).y+(await cta.boundingBox()).height<=700,'CTA visible in first screen '+width);
  if([390,1440].includes(width))await page.screenshot({path:'preview/entry-'+width+'.png',fullPage:true});
  assert.equal(new URL(page.url()).pathname,'/entry/ig_bio_page');
 }
 assert.ok(views>=3);await Promise.all([page.waitForURL(base+'/b/ig_bio_page?via=page'),page.getByRole('link',{name:'Получить урок в Telegram',exact:true}).click()]);
 console.log('Invitation page passed: 320/390/1440, CTA on first screen, no auto redirect/forms, tracked destination. Live analytics not polluted.');
}finally{await browser.close()}})().catch(e=>{console.error(e.message);process.exit(1)});
