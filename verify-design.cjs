const fs = require('fs');
const path = require('path');
const assert = require('node:assert/strict');
let playwright;
try { playwright = require('playwright'); }
catch { playwright = require(path.join(process.env.USERPROFILE, '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')); }

(async () => {
  const checks = [];
  const source = fs.readFileSync('index.html', 'utf8');
  const before = fs.readFileSync('preview/before.html', 'utf8');
  const slice = (text, start, end) => text.slice(text.indexOf(start), text.indexOf(end));
  assert.equal(slice(source, 'const QUESTIONS=', 'function model(a)'), slice(before, 'const QUESTIONS=', 'function model(a)'));
  assert.equal(slice(source, 'function model(a)', 'function escapeHTML'), slice(before, 'function model(a)', 'function escapeHTML'));
  assert.equal(slice(source, 'function messageFor(', 'function telegramDraftLink('), slice(before, 'function messageFor(', 'function listInto('));
  checks.push('Исходные вопросы, модель результата и текст для тренера сохранены дословно');
  const skill = fs.readFileSync('skills/landing-page-design/SKILL.md', 'utf8');
  assert.ok(fs.readFileSync('AGENTS.md', 'utf8').includes(skill));
  checks.push('Полный SKILL.md содержится в AGENTS.md без изменений');

  const browser = await playwright.chromium.launch({headless: true, channel: 'msedge'});
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
  const errors = [], requests = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => {if (r.frame() === page.mainFrame() && /^https?:/.test(r.url()) && !r.url().startsWith('http://127.0.0.1:4173')) requests.push(r.url());});
  await page.goto('http://127.0.0.1:4173');
  await page.evaluate(() => document.fonts.ready);
  assert.ok(await page.evaluate(() => document.fonts.check('16px Manrope')));
  checks.push('Встроенный Manrope загружен, сама страница не делает внешних запросов; видео загружается в отдельном фрейме YouTube');
  await page.keyboard.press('Tab');
  assert.equal(await page.evaluate(() => document.activeElement.className), 'skip-link');
  await page.keyboard.press('Enter');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'main');
  checks.push('Клавиатурная ссылка переводит фокус к основному содержимому');

  for (const width of [320, 360, 390, 600, 768, 800, 1024, 1280, 1440, 1920]) {
    await page.setViewportSize({width, height: 900});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `Overflow at ${width}`);
    const overlaps = await page.evaluate(() => {
      const brand = document.querySelector('.brand').getBoundingClientRect();
      const nav = document.querySelector('.header-nav').getBoundingClientRect();
      return brand.right > nav.left;
    });
    assert.ok(!overlaps, `Header overlap at ${width}`);
  }
  checks.push('10 ширин от 320 до 1920 px: нет горизонтальной прокрутки и наложения навигации');
  assert.ok(await page.evaluate(() => {
    const svg = document.querySelector('.system-map'), view = svg.viewBox.baseVal;
    return [...svg.querySelectorAll('text')].every(t => {const b=t.getBBox();return b.x >= view.x && b.x+b.width <= view.x+view.width;});
  }));
  checks.push('Подписи схемы полностью помещаются в SVG');

  await page.setViewportSize({width:1440,height:1000});
  for (const selector of ['.system-section','.faq','.outline']) {
    await page.locator(selector).scrollIntoViewIfNeeded();
    await page.waitForTimeout(800);
    assert.ok(await page.locator(selector).evaluate(e => !e.classList.contains('reveal-ready') || e.classList.contains('is-visible')));
  }
  const orbitChanges = await page.evaluate(() => {
    const orbit=document.querySelector('.map-orbit');
    const animation=orbit.getAnimations()[0];
    if (!animation) return false;
    animation.pause();
    animation.currentTime=0;
    const first=getComputedStyle(orbit).transform;
    animation.currentTime=5000;
    const next=getComputedStyle(orbit).transform;
    animation.play();
    return first !== next;
  });
  assert.ok(orbitChanges, 'Схема меняется во времени');
  await page.emulateMedia({reducedMotion:'reduce'});
  assert.equal(await page.locator('.map-orbit').evaluate(e=>getComputedStyle(e).animationName),'none');
  await page.emulateMedia({reducedMotion:'no-preference'});
  checks.push('Схема анимируется и отключает движение при системной настройке');
  await page.evaluate(() => {document.activeElement.blur();window.scrollTo({top:0,behavior:'instant'});});
  await page.waitForTimeout(600);
  await page.screenshot({path:'preview/desktop-viewport.png'});
  await page.screenshot({path:'preview/desktop-final.png',fullPage:true});
  checks.push('Анимация появления открывает все разделы при обычной настройке движения');

  await page.getByRole('button',{name:'Пройди аудит',exact:true}).click();
  for (const width of [320, 390, 768, 1024, 1440]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `Audit overflow at ${width}`);
  }
  await page.locator('input[name=goal][value=strength]').check();
  await page.locator('input[name=concern][value=strength]').check();
  assert.equal(await page.locator('[data-step="0"]').getAttribute('data-complete'),'true');
  await page.waitForTimeout(700);
  assert.equal(await page.locator('[data-nav=audit]').getAttribute('aria-current'),'location');
  await page.getByRole('button',{name:'Продолжить'}).click();
  assert.equal(await page.locator('[data-step="1"]').getAttribute('aria-current'),'step');
  await page.waitForTimeout(700);
  assert.ok(await page.evaluate(() => document.querySelector('#audit-title').getBoundingClientRect().top >= document.querySelector('header').getBoundingClientRect().bottom));
  await page.screenshot({path:'preview/audit-desktop-viewport.png'});
  checks.push('Анкета адаптивна, разделы отмечаются заполненными, текущий этап и пункт меню обозначены');

  await page.setViewportSize({width:390,height:844});
  await page.locator('[data-step="0"]').click();
  await page.waitForTimeout(700);
  await page.screenshot({path:'preview/audit-mobile-viewport.png'});
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.evaluate(() => document.fonts.ready);
  await page.evaluate(() => {document.activeElement.blur();window.scrollTo({top:0,behavior:'instant'});});
  await page.waitForTimeout(600);
  await page.screenshot({path:'preview/mobile-viewport.png'});
  assert.equal(requests.length,0);
  assert.equal(errors.length,0);
  checks.push('Ошибок JavaScript и внешних запросов основной страницы нет; плеер YouTube изолирован во фрейме');
  fs.writeFileSync('design-verification-results.json', JSON.stringify({checks,errors,externalRequests:requests},null,2));
  console.log(JSON.stringify({checks,errors,externalRequests:requests},null,2));
  await browser.close();
})().catch(e => {console.error(e);process.exit(1);});
