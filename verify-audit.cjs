const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
let playwright;
try { playwright = require('playwright'); }
catch { playwright = require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')); }

(async () => {
 const source = fs.readFileSync('index.html','utf8');
 const audit = fs.readFileSync('audit/index.html','utf8');
 const prefix = text => text.slice(text.indexOf("'use strict';"), text.indexOf("if('IntersectionObserver' in window){") < 0 ? text.indexOf("setActiveNav('audit');\n</script>") : text.indexOf("if('IntersectionObserver' in window){"));
 assert.equal(prefix(audit),prefix(source),'Audit questions, result model, presentation, Telegram and draft behavior must match the full page');
 const browser = await playwright.chromium.launch({headless:true,channel:'msedge'});
 try {
  const page = await browser.newPage({viewport:{width:390,height:844},reducedMotion:'reduce'});
  const errors = [], externalRequests = [];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(/^https?:/.test(r.url())&&!r.url().startsWith('http://127.0.0.1:4173'))externalRequests.push(r.url());});
  await page.goto('http://127.0.0.1:4173/audit/');
  await page.evaluate(()=>document.fonts.ready);
  assert.equal(await page.locator('iframe,video,.system-section,.faq,.outline,.steps,.hero-video').count(),0);
  assert.equal(await page.getByText('Закрытый урок',{exact:true}).count(),0);
  assert.equal(await page.locator('#channel-link').getAttribute('href'),'https://t.me/BodyBal');
  for (const width of [320,360,390,430,768,1440]) {
   await page.setViewportSize({width,height:844});
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   const button = await page.locator('#start-btn').boundingBox();
   assert(button.y+button.height<844,`Audit entry below viewport at ${width}`);
   const channel = await page.locator('#channel-link').boundingBox();
   assert(channel.y>button.y+button.height && channel.y+channel.height<844,`Channel CTA is not secondary and visible at ${width}`);
   if(width===390||width===1440)await page.screenshot({path:`preview/audit-only-entry-${width}.png`});
  }
  await page.setViewportSize({width:390,height:844});
  await page.locator('#start-btn').click();
  assert(await page.locator('#channel-link').isHidden(),'Channel promotion should not interrupt the questionnaire');
  await page.locator('#next-btn').click();
  assert.equal(await page.locator('.invalid').count(),2);
  const pick=async(name,value)=>page.locator(`input[name="${name}"][value="${value}"]`).check();
  await pick('goal','strength');await pick('concern','strength');await page.locator('#next-btn').click();
  await pick('load','rule');await pick('log','full');await page.locator('#next-btn').click();
  await pick('food','tracked');await pick('metrics','strength');await pick('period','long');await page.locator('#next-btn').click();
  await pick('recovery','tracked');await pick('adjust','data');await page.locator('#result-btn').click();
  assert(await page.locator('#result').isVisible());
  const links=await page.locator('[data-telegram-result]').evaluateAll(els=>els.map(el=>el.href));
  assert.equal(links.length,2);assert.equal(links[0],links[1]);
  const target=new URL(links[0]);
  assert.equal(target.protocol,'tg:');assert.equal(target.searchParams.get('domain'),'Dgmukhin');
  assert.equal(target.searchParams.get('text'),await page.locator('#message').inputValue());
  await page.screenshot({path:'preview/audit-only-result-mobile.png'});
  await page.reload();
  assert.equal(await page.locator('#start-btn').textContent(),'Продолжить аудит');
  assert.equal(externalRequests.length,0,'The audit-only page must make no external requests');
  await page.route('https://www.youtube-nocookie.com/**',route=>route.abort());
  await page.goto('http://127.0.0.1:4173');
  assert.equal(await page.locator('iframe').count(),1);
  assert.equal(await page.locator('#channel-link').count(),0,'The full version must remain unchanged');
  assert.equal(await page.locator('#start-btn').textContent(),'Продолжить аудит');
  assert.equal(errors.length,0);
  console.log(JSON.stringify({checks:['Отдельная короткая страница без урока и дополнительных разделов','Кнопка аудита видна сразу на шести ширинах','Вопросы, модель, результат и Telegram совпадают с полной версией','Мобильный сценарий от начала до двух кнопок Telegram работает','Черновик доступен в обеих версиях','Полная страница по прежнему адресу содержит урок'],errors},null,2));
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
