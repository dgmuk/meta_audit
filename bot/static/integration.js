/* Only the backend injects this file. No network calls on the original static pages. */
'use strict';
(()=>{
const cfg=window.MS_SERVER;
if(!cfg)return;
CONFIG.telegram=cfg.trainer;
document.querySelectorAll('a[href="https://t.me/Dgmukhin"]').forEach(a=>a.href=cfg.trainer);
document.querySelectorAll('a[href="https://t.me/BodyBal"]').forEach(a=>a.href=cfg.channel);
const privacy=document.querySelector('#privacy p');
if(privacy)privacy.textContent='Черновик ответов сохраняется в этом браузере. Передача ответов тренеру включается отдельно перед результатом. Не указывай медицинские данные. Сервер фиксирует технические события открытия, прохождения и переходов без содержимого ответов.';
document.querySelectorAll('.faq article').forEach(el=>{if(el.querySelector('h3')?.textContent==='Кто увидит мои ответы?')el.querySelector('p').textContent='Без отдельного согласия ответы остаются в этом браузере. Перед завершением можно добровольно передать ответы и результат Дмитрию для разбора.'});
const style=document.createElement('style');style.textContent='.crm-consent{display:grid;gap:12px;padding:24px;margin-top:24px;background:#1f1f1f;border:1px solid #313131;border-radius:16px}.crm-consent[hidden]{display:none}.crm-consent p{margin:0}.crm-consent label:first-child{display:flex;align-items:flex-start;gap:12px;font-size:16px;line-height:24px}.crm-consent input[type=checkbox]{width:24px;height:24px;flex-shrink:0;accent-color:#c6e66b}.crm-consent input:not([type=checkbox]){width:100%;min-height:48px;padding:12px;background:#272727;color:inherit;font:inherit;border:1px solid #555;border-radius:8px}.crm-consent input:focus-visible{outline:2px solid #c6e66b;outline-offset:4px}';document.head.append(style);
const box=document.createElement('div');box.className='crm-consent';box.hidden=true;
box.innerHTML='<label><input id="transfer-consent" type="checkbox"> Передать мои ответы и результат Дмитрию для разбора.</label><p class="fine">При включении ответы и результат будут сохранены на сервере и доступны тренеру. Без включения результат останется в этом браузере.</p><a id="processing" target="_blank" rel="noopener noreferrer">Описание обработки данных ↗</a><label class="fine" for="contact-username">Твой @username для обратной связи (необязательно, не подтверждён)</label><input id="contact-username" class="comment" maxlength="33" placeholder="@username" autocomplete="off">';
document.querySelector('#audit-form .form-actions').before(box);
const consent=box.querySelector('#transfer-consent'),contact=box.querySelector('#contact-username');
if(cfg.privacy){box.querySelector('a').href=cfg.privacy}else{consent.disabled=true;box.querySelector('a').textContent='Передача тренеру пока не настроена.';contact.disabled=true}
const oldGroup=setGroup;setGroup=function(i){oldGroup(i);box.hidden=currentGroup!==GROUPS.length-1};
const state=document.createElement('p');state.role='status';state.className='fine';document.querySelector('#result .result-header').after(state);
const retry=document.createElement('button');retry.className='btn secondary';retry.type='button';retry.textContent='Повторить передачу';retry.hidden=true;state.after(retry);
async function request(path,data){const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),10000);try{const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},credentials:'same-origin',body:JSON.stringify(data),signal:controller.signal});if(!r.ok)throw Error('API '+r.status);return await r.json()}finally{clearTimeout(timer)}}
function event(kind){return request('/api/events',{kind}).catch(()=>{});}
let submission=null, sequence=0;
function updateMessage(text){document.getElementById('message').value=text;document.querySelectorAll('[data-telegram-result]').forEach(a=>a.href=telegramDraftLink(text));try{localStorage.setItem('ms_last_message',text)}catch{}}
async function transfer(item){
const seq=sequence;retry.hidden=true;state.textContent='Передаём результат Дмитрию…';
try{const result=await request('/api/audits',item);if(seq!==sequence)return;updateMessage(result.message);state.textContent='Результат сохранён для Дмитрия. Чтобы начать личную переписку, нажми кнопку ниже и отправь подготовленное сообщение.'}
catch{if(seq!==sequence)return;state.textContent='Передача тренеру не выполнена. Результат доступен здесь. Повтори передачу или отправь сообщение в Telegram вручную.';retry.hidden=false;}
}
retry.onclick=()=>{if(submission)transfer(submission)};
const oldShow=showResult;showResult=function(){const valid=oldShow();if(!valid)return valid;sequence++;event('audit_completed');retry.hidden=true;state.textContent='';updateMessage(document.getElementById('message').value);
if(consent.checked){if(contact.value&&!/^@[A-Za-z][A-Za-z0-9_]{4,31}$/.test(contact.value)){state.textContent='Контакт не передан: укажи @username или оставь поле пустым.';return valid}
const a=answers();const same=submission&&JSON.stringify(submission.answers)===JSON.stringify(a)&&submission.contact===contact.value;
if(!same)submission={answers:a,submission_id:crypto.randomUUID(),consent:true,contact:contact.value};transfer(submission)}return valid};
const oldReset=resetAudit;resetAudit=function(){const confirmed=resetArmed;oldReset();if(confirmed){sequence++;submission=null;consent.checked=false;contact.value='';retry.hidden=true;state.textContent='';document.getElementById('message').value='';try{localStorage.removeItem('ms_last_message')}catch{}}};
const oldStart=startAudit;startAudit=function(){oldStart();event('audit_started')};
document.querySelectorAll('[data-telegram-result],#telegram-browser-link').forEach(a=>a.addEventListener('click',()=>event('dm_clicked')));
document.querySelectorAll('a').forEach(a=>{if(a.href===cfg.channel)a.addEventListener('click',()=>event('channel_clicked'))});
event('page_opened');
// Genuine player events only. Missing API/player events remain "Нет данных" in CRM.
const iframe=document.querySelector('#video-slot iframe');
if(iframe){iframe.id='ms-player';const u=new URL(iframe.src);u.searchParams.set('enablejsapi','1');u.searchParams.set('origin',location.origin);iframe.src=u.href;let started=false,ended=false;window.onYouTubeIframeAPIReady=()=>new YT.Player('ms-player',{events:{onStateChange:e=>{if(e.data===1&&!started){started=true;event('lesson_started')}if(e.data===0&&!ended){ended=true;event('lesson_completed')}}}});const api=document.createElement('script');api.src='https://www.youtube.com/iframe_api';document.head.append(api)}
})();
