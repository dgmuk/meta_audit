// Real browser form submission; never log password, cookies or form contents.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
let pw;try{pw=require('playwright')}catch{pw=require(path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'))}
const base='https://metasystem-audit.vercel.app';
(async()=>{
 const browser=await pw.chromium.launch({headless:true,channel:'msedge'});
 try{
  const page=await browser.newPage();let postedOrigin;
  page.on('request',r=>{if(r.method()==='POST'&&r.url()===base+'/crm/login')postedOrigin=r.headers()['origin']});
  const response=await page.goto(base+'/crm/login');
  assert.equal(response.headers()['referrer-policy'],'same-origin');
  const password=fs.readFileSync(path.join(__dirname,'../.vercel/admin-access.txt'),'utf8').split('Пароль: ')[1].trim();
  await page.locator('[name=password]').fill(password);
  await Promise.all([page.waitForNavigation(),page.getByRole('button',{name:'Войти в CRM',exact:true}).click()]);
  assert.equal(postedOrigin,base);
  assert.equal(new URL(page.url()).pathname,'/crm');
  await page.getByRole('heading',{name:'Карточки и действия',exact:true}).waitFor();
  // Session survives another authenticated route; valid admin CSRF also works.
  await page.goto(base+'/crm/settings');
  await page.getByRole('heading',{name:'Сообщения и настройки',exact:true}).waitFor();
  await Promise.all([page.waitForNavigation(),page.getByRole('button',{name:'Выйти',exact:true}).click()]);
  assert.equal(new URL(page.url()).pathname,'/crm/login');
  console.log('Browser CRM login, authenticated settings and logout passed. No credentials printed.');
 }finally{await browser.close()}
})().catch(error=>{console.error('Browser CRM check failed:',error.name);process.exit(1)});
