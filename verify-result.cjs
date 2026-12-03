const fs = require('fs');
const path = require('path');
const assert = require('node:assert/strict');
let playwright;
try { playwright = require('playwright'); }
catch { playwright = require(path.join(process.env.USERPROFILE, '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')); }

(async () => {
 const browser = await playwright.chromium.launch({headless: true, channel: 'msedge'});
 try {
  const page = await browser.newPage({viewport: {width: 390, height: 844}, reducedMotion: 'reduce'});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('https://www.youtube-nocookie.com/**', route => route.abort());
  await page.goto('http://127.0.0.1:4173');
  await page.evaluate(() => document.fonts.ready);
  const profiles = {
   mixed: {goal:'fat',concern:['strength'],load:'rule',log:'full',food:'healthy',metrics:['weight'],period:'long',recovery:'mental',adjust:'fixed',comment:''},
   organized: {goal:'strength',concern:['strength'],load:'rule',log:'full',food:'tracked',metrics:['strength'],period:'long',recovery:'tracked',adjust:'data',comment:''},
   starting: {goal:'muscle',concern:['look','unstable'],load:'feel',log:'none',food:'none',metrics:['none'],period:undefined,recovery:'late',adjust:'react',comment:'Проверка <script> & + # 😀'}
  };
  for (const [name, profile] of Object.entries(profiles)) {
   await page.evaluate(a => {
    document.getElementById('audit-form').reset();
    QUESTIONS.forEach(q => document.querySelectorAll(`[name=${q.id}]`).forEach(el => el.checked=q.multi?a[q.id].includes(el.value):a[q.id]===el.value));
    document.querySelectorAll('[name=period]').forEach(el => el.checked=el.value===a.period);
    document.getElementById('comment').value=a.comment;
    syncPeriod();
    if (!showResult()) throw Error('Profile did not complete the audit');
   }, profile);
   assert(await page.locator('#result').isVisible());
   const expected = await page.evaluate(a => model(a), profile);
   assert.equal(await page.locator('#good-list>li').count(), Math.max(1, expected.good.length));
   assert.equal(await page.locator('#check-list>li').count(), Math.max(1, expected.check.length));
   if (expected.good.length) assert.deepEqual(await page.locator('#good-details-list li').allTextContents(), expected.good);
   if (expected.check.length) assert.deepEqual(await page.locator('#check-details-list li').allTextContents(), expected.check);
   assert.equal((await page.locator('#next-step').innerText()).replace(/\s+/g,' ').trim(), expected.next);
   const links = await page.locator('[data-telegram-result]').evaluateAll(els => els.map(el => el.href));
   assert.equal(links.length, 2);
   assert.equal(links[0], links[1]);
   assert.equal(new URL(links[0]).searchParams.get('text'), await page.locator('#message').inputValue());
   for (const width of [320, 360, 390, 430, 768, 1440]) {
    await page.setViewportSize({width, height:844});
    await page.locator('#result').scrollIntoViewIfNeeded();
    await page.evaluate(() => document.getElementById('result').scrollIntoView({block:'start',behavior:'instant'}));
    const bounds = await page.locator('#telegram-link-top').boundingBox();
    const header = await page.locator('header').boundingBox();
    assert(bounds.y >= header.y+header.height, `Top CTA hidden under header: ${name}/${width}`);
    assert(bounds.y+bounds.height < 844, `Top CTA below viewport: ${name}/${width}`);
    assert(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth), `Overflow: ${name}/${width}`);
    if (width===390 || width===1440) await page.screenshot({path:`preview/result-${name}-${width}.png`});
   }
   await page.setViewportSize({width:390,height:844});
   if (name==='mixed') await page.locator('.result-grid').screenshot({path:'preview/result-insights-mobile.png'});
   await page.locator('.handoff').scrollIntoViewIfNeeded();
   if (name==='mixed') await page.screenshot({path:'preview/result-handoff-mobile.png'});
   if (name==='starting') assert((await page.locator('#result-takeaway').textContent()).includes('Начни с обратной связи'));
  }
  const coverage = await page.evaluate(() => {
   let count=0;
   const unique = new Set();
   for(const goal of ['fat','muscle','recomp','strength'])for(const load of ['rule','coach','feel','repeat'])for(const log of ['full','basic','partial','none'])for(const food of ['tracked','plan','healthy','none'])for(const period of ['short','month','two','long','none'])for(const recovery of ['tracked','mental','late','none'])for(const adjust of ['data','calendar','react','fixed','coach']){
    const a={goal,load,log,food,period,recovery,adjust,metrics:['weight','measure','photo','strength'],concern:['unclear'],comment:''};
    const r=model(a);
    for(const text of [...r.good,...r.check]){if(!resultInsight(text))throw Error('Missing readable insight: '+text);unique.add(text);}
    presentResult(a,r);
    if(document.getElementById('next-step-title').textContent==='Выбери следующий шаг')throw Error('Missing action title');
    count++;
   }
   // Cover the branch with no relevant measurements for each goal as well.
   for(const goal of ['fat','muscle','recomp','strength']){
    const r=model({goal,load:'feel',log:'none',food:'none',period:undefined,recovery:'none',adjust:'fixed',metrics:['none']});
    for(const text of [...r.good,...r.check]){if(!resultInsight(text))throw Error('Missing insight: '+text);unique.add(text);}
   }
   return {profiles:count,distinctFindings:unique.size};
  });
  assert.equal(errors.length,0);
  console.log(JSON.stringify({checks:['Верхняя кнопка видна сразу на шести ширинах','Обе кнопки передают один полный результат','Исходные пояснения и следующий шаг сохранены','Проверены смешанный, организованный и начальный профили','Короткие формулировки покрывают все выводы модели'],coverage,errors},null,2));
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
