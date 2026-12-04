import hashlib
import hmac
import json
import re
import secrets
from datetime import timedelta, datetime
from urllib.parse import urlparse
from uuid import UUID
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, FileResponse
from fastapi.templating import Jinja2Templates
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from sqlalchemy import select, func, delete
from sqlalchemy.exc import IntegrityError
from aiogram.types import Update as TelegramUpdate
from . import config
from .db import Session, Lead, WebSession, Link, Event, AuditReport, Job, Enrollment, Conversation, Note, Setting, AdminSession, RateLimit, Deletion, EntryClick, now
from .service import settings, digest, event, pause, enqueue, handle_update, resume,source_for
from .audit_model import calculate

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
templates = Jinja2Templates(directory=str(config.ROOT/'bot/templates'))
EVENTS = {'page_opened','lesson_started','lesson_completed','audit_started','audit_completed','dm_clicked','channel_clicked'}

@app.exception_handler(HTTPException)
async def friendly_error(request,exc):
    if request.url.path.startswith('/crm'):
        return templates.TemplateResponse(request=request,name='error.html',context={'error':exc.detail,'login':exc.status_code==401},status_code=exc.status_code)
    return JSONResponse({'detail':exc.detail},status_code=exc.status_code)

def rate(db, key, maximum, minutes=1):
    key = digest(key)
    row = db.scalar(select(RateLimit).where(RateLimit.id==key).with_for_update())
    if not row:
        db.add(RateLimit(id=key,count=1,expires_at=now()+timedelta(minutes=minutes)))
    elif row.expires_at < now(): row.count=1; row.expires_at=now()+timedelta(minutes=minutes)
    elif row.count>=maximum: raise HTTPException(429,'Слишком много запросов. Попробуй позже.')
    else: row.count+=1

def origin(request):
    if request.headers.get('origin') != config.BASE_URL:
        raise HTTPException(403,'Недопустимый источник запроса')

def website_lead(db, request):
    token=request.cookies.get('ms_web','')
    row=db.get(WebSession,digest(token)) if token else None
    if not row or row.expires_at < now(): raise HTTPException(401,'Открой страницу заново')
    lead=db.scalar(select(Lead).where(Lead.id==row.lead_id).with_for_update())
    if not lead: raise HTTPException(401)
    return lead

def admin(db,request,csrf=None):
    row=db.get(AdminSession,digest(request.cookies.get('ms_admin','')))
    if not row or row.expires_at < now(): raise HTTPException(401,'Войди в CRM')
    if request.method=='POST':
        origin(request)
        if not csrf or not secrets.compare_digest(row.csrf,csrf): raise HTTPException(403,'Обнови страницу и повтори')
    return row

@app.middleware('http')
async def guard(request,call_next):
    if request.method=='POST':
        size=request.headers.get('content-length')
        if size and int(size)>65536: return JSONResponse({'detail':'Запрос слишком большой'},status_code=413)
        body=await request.body()
        if len(body)>65536: return JSONResponse({'detail':'Запрос слишком большой'},status_code=413)
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    # Chrome sends Origin: null for HTML form POSTs under no-referrer.
    # Preserve same-origin form authentication; never disclose a token-bearing
    # legacy /go URL as a referrer, including for redirects to our own domain.
    response.headers['Referrer-Policy']='no-referrer' if request.url.path.startswith('/go/') and request.url.path!='/go/' else 'same-origin'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    if request.url.path=='/result':
        del response.headers['X-Frame-Options']
        response.headers['Content-Security-Policy']="frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"
    return response

@app.get('/health')
def health():
    from .runtime import mode
    with Session() as db:return {'status':'ok','send_mode':mode(db)}

@app.post('/internal/queue-check')
async def queue_check(request:Request):
    # Free-preview scheduler invokes a bounded piece of actual queue work.
    # Never accept the secret in a URL or log the queue's contents.
    secret=request.headers.get('x-queue-secret','')
    if not config.QUEUE_CHECK_SECRET or not hmac.compare_digest(secret,config.QUEUE_CHECK_SECRET):
        raise HTTPException(403)
    if not config.BOT_TOKEN or config.SEND_MODE=='disabled': return {'checked':False}
    from aiogram import Bot
    from .worker import tick
    count=0
    async with Bot(config.BOT_TOKEN) as bot:
        for _ in range(5):
            if not await tick(bot): break
            count+=1
    return {'checked':True,'processed':count}

@app.post('/telegram/webhook')
async def webhook(request:Request):
    secret=request.headers.get('x-telegram-bot-api-secret-token','')
    if not config.WEBHOOK_SECRET or not hmac.compare_digest(secret,config.WEBHOOK_SECRET): raise HTTPException(403)
    payload=await request.json()
    try: TelegramUpdate.model_validate(payload)
    except ValueError: raise HTTPException(422,'Некорректное обновление Telegram')
    try:
        with Session.begin() as db: handle_update(db,payload)
    except IntegrityError:
        # A duplicate update is safe; other unique conflicts should be retried by Telegram.
        from .db import Update
        with Session() as db:
            if not db.get(Update,payload['update_id']): raise
    if config.SERVERLESS_MODE:
        sender=(payload.get('message',{}).get('from') or payload.get('callback_query',{}).get('from') or {})
        with Session() as db:
            lead=db.scalar(select(Lead).where(Lead.telegram_user_id==sender.get('id'))) if sender.get('id') else None
        if lead:
            from .worker import dispatch_immediate
            await dispatch_immediate(lead.id)
    return {'ok':True}

@app.get('/internal/scheduled-queue')
@app.post('/internal/scheduled-queue')
async def scheduled_queue(request:Request):
    expected='Bearer '+config.SCHEDULE_SECRET
    if not config.SCHEDULE_SECRET or not hmac.compare_digest(request.headers.get('authorization',''),expected):
        raise HTTPException(403)
    if not config.BOT_TOKEN or config.SEND_MODE=='disabled': return {'checked':False}
    import time
    from .worker import tick,telegram_bot
    count=0
    deadline=time.monotonic()+40
    async with telegram_bot() as bot:
        for _ in range(10):
            if time.monotonic()>=deadline: break
            if not await tick(bot): break
            count+=1
    return {'checked':True,'processed':count}

def new_web_session(db,lead,response,is_test=False,verified_user_id=None):
    token=secrets.token_urlsafe(32)
    db.add(WebSession(id=digest(token),lead_id=lead.id,expires_at=now()+timedelta(hours=6),is_test=is_test,verified_user_id=verified_user_id))
    response.set_cookie('ms_web',token,max_age=21600,httponly=True,secure=config.SECURE,samesite='lax',path='/')

@app.get('/go/',response_class=HTMLResponse)
def exchange_page():
    return HTMLResponse('''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>MetaSystem · открываем материал</title><p id="status" role="status">Открываем материал…</p><script>
    (async()=>{const token=location.hash.slice(1);history.replaceState(null,'','/go/');try{const r=await fetch('/api/link-exchange',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token})});if(!r.ok)throw Error();const data=await r.json();location.replace(data.url)}catch{document.getElementById('status').textContent='Ссылка недоступна. Получи новую через меню бота.'}})();
    </script></html>''')

@app.post('/api/link-exchange')
async def exchange_link(request:Request):
    origin(request); data=await request.json()
    token=data.get('token') if isinstance(data,dict) else None
    if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',token): raise HTTPException(404)
    redirect=go(token,request)
    result=JSONResponse({'url':redirect.headers['location']})
    result.raw_headers.extend((name,value) for name,value in redirect.raw_headers if name==b'set-cookie')
    return result

@app.get('/go/{token}')
def go(token:str,request:Request):
    with Session.begin() as db:
        row=db.get(Link,digest(token))
        if not row or row.expires_at<now(): raise HTTPException(404,'Ссылка устарела. Получи новую в боте.')
        lead=db.scalar(select(Lead).where(Lead.id==row.lead_id).with_for_update())
        if not lead: raise HTTPException(404)
        cfg=settings(db); target=row.target
        if target not in ('lesson','audit','dm','result','channel','resource'): raise HTTPException(404)
        attribution={'message_key':row.message_key or 'menu','target':target}
        prefix='test_' if (row.message_key or '').startswith('test:') else ''
        if target in ('lesson','audit'): event(db,lead,prefix+target+'_clicked',attribution)
        if target in ('dm','result'):
            event(db,lead,prefix+'dm_clicked',attribution)
            response=RedirectResponse('/result' if target=='result' else cfg['trainer_url'],status_code=303)
        elif target in ('channel','resource'):
            event(db,lead,prefix+'channel_clicked',attribution); response=RedirectResponse(cfg['resource_post_url'] if target=='resource' else cfg['channel_url'],status_code=303)
        else:
            event(db,lead,'link_attribution_unverified'); response=RedirectResponse('/audit/' if target=='audit' else '/',status_code=303)
        if target not in ('result','dm'):
            new_web_session(db,lead,response,is_test=bool(prefix))
        return response

@app.get('/b/{tag}')
def bot_entry(tag:str,request:Request,via:str=''):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',tag): raise HTTPException(404)
    if not config.BOT_USERNAME: raise HTTPException(503,'Ссылка бота пока не настроена')
    with Session.begin() as db:
        rate(db,'bot-entry:'+request.client.host,30)
        cfg=settings(db)
        cookie=request.cookies.get('ms_entry','')
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}',cookie):cookie=secrets.token_urlsafe(32)
        db.add(EntryClick(session_hash=digest(cookie),source=source_for(cfg,tag),stage='page_click' if via=='page' else 'direct'))
        response=RedirectResponse('https://t.me/'+config.BOT_USERNAME.lstrip('@')+'?start='+tag,303)
        response.set_cookie('ms_entry',cookie,max_age=21600,httponly=True,secure=config.SECURE,samesite='lax')
        return response

@app.get('/entry/{tag}',response_class=HTMLResponse)
def entry_page(tag:str,request:Request):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',tag):raise HTTPException(404)
    cookie=request.cookies.get('ms_entry','')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}',cookie):cookie=secrets.token_urlsafe(32)
    response=templates.TemplateResponse(request=request,name='entry.html',context={'tag':tag,'button_url':'/b/'+tag+'?via=page'})
    response.set_cookie('ms_entry',cookie,max_age=21600,httponly=True,secure=config.SECURE,samesite='lax')
    return response

@app.post('/api/entry-view')
async def entry_view(request:Request):
    origin(request);data=await request.json();tag=data.get('tag') if isinstance(data,dict) else None
    if not isinstance(tag,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',tag):raise HTTPException(422)
    cookie=request.cookies.get('ms_entry','')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}',cookie):raise HTTPException(401)
    with Session.begin() as db:
        rate(db,'entry-view:'+request.client.host,60)
        db.add(EntryClick(session_hash=digest(cookie),source=source_for(settings(db),tag),stage='page_view'))
    return {'ok':True}

@app.post('/api/events')
async def events(request:Request):
    origin(request); data=await request.json()
    if set(data)!={'kind'} or data['kind'] not in EVENTS: raise HTTPException(422,'Неизвестное событие')
    with Session.begin() as db:
        lead=website_lead(db,request); rate(db,'events:'+lead.id,60)
        session=db.get(WebSession,digest(request.cookies['ms_web']))
        event(db,lead,('test_' if session.is_test else '')+data['kind'])
    return {'ok':True}

@app.post('/api/audits')
async def audits(request:Request):
    origin(request); data=await request.json()
    if not isinstance(data,dict) or set(data)!={'answers','submission_id','consent','contact'} or data['consent'] is not True:
        raise HTTPException(422,'Для передачи нужно согласие')
    try:
        submission=str(UUID(data['submission_id']))
        contact=data['contact']
        if not isinstance(contact,str) or contact and not re.fullmatch(r'@[A-Za-z][A-Za-z0-9_]{4,31}',contact): raise ValueError()
        computed=calculate(data['answers'])
    except (ValueError,TypeError,KeyError): raise HTTPException(422,'Проверь ответы и контакт')
    with Session.begin() as db:
        lead=website_lead(db,request); rate(db,'audits:'+lead.id,10)
        previous=db.scalar(select(AuditReport).where(AuditReport.submission_id==submission))
        if previous:
            if previous.lead_id!=lead.id or previous.session_hash!=digest(request.cookies['ms_web']): raise HTTPException(409,'Идентификатор уже использован')
            return {'code':previous.code,'message':previous.message}
        cfg=settings(db)
        if not cfg['privacy_url']: raise HTTPException(503,'Передача тренеру ещё не настроена. Результат доступен локально.')
        session=db.get(WebSession,digest(request.cookies['ms_web']))
        code=secrets.token_hex(4).upper()
        report=AuditReport(lead_id=lead.id,submission_id=submission,session_hash=digest(request.cookies['ms_web']),code=code,answers=data['answers'],result=computed['result'],model_version=computed['version'],message=computed['message']+'\n\nКод отчёта: '+code,contact=contact,consent_version=cfg['consent_version'])
        report.is_test=session.is_test
        report.verified_user_id=session.verified_user_id
        db.add(report); event(db,lead,('test_' if session.is_test else '')+'result_transferred')
        if config.ADMIN_CHAT_ID:
            from .audit_model import SCHEMA
            goal=next(x[1] for x in SCHEMA['questions'][0]['options'] if x[0]==data['answers']['goal'])
            enqueue(db,lead,'notify',{'text':('ТЕСТОВЫЙ ОТЧЁТ\n' if session.is_test else '')+f'{lead.name}\nИсточник: {lead.source}\nКод: {code}\nЦель: {goal}', 'buttons':[['Карточка CRM',config.BASE_URL+'/crm/leads/'+lead.id]],'image':''})
        response={'code':code,'message':report.message}
        lead_id=lead.id
    from .worker import dispatch_immediate
    await dispatch_immediate(lead_id)
    return response

@app.get('/result',response_class=HTMLResponse)
def result_page(request:Request):
    # Attribution links do not grant report access. Only the submitting browser session can read its own latest text.
    with Session.begin() as db:
        token=request.cookies.get('ms_web',''); session=db.get(WebSession,digest(token)) if token else None
        report=db.scalar(select(AuditReport).where(AuditReport.session_hash==digest(token)).order_by(AuditReport.created_at.desc()).limit(1)) if session and session.expires_at>now() else None
        return templates.TemplateResponse(request=request,name='result.html',context={'message':report.message if report else '', 'trainer':settings(db)['trainer_url']})

@app.get('/integration.js')
def integration(): return FileResponse(config.ROOT/'bot/static/integration.js',media_type='application/javascript')

@app.get('/privacy',response_class=HTMLResponse)
def privacy(request:Request):
    with Session.begin() as db:return templates.TemplateResponse(request=request,name='privacy.html',context={'trainer':settings(db)['trainer_url']})

@app.post('/api/report-for-telegram')
async def telegram_report(request:Request):
    origin(request)
    from .telegram_auth import user_from_init_data
    try:
        data=await request.json()
        if not isinstance(data,dict):raise ValueError()
        user_id=user_from_init_data(data.get('init_data'),config.BOT_TOKEN)
    except (ValueError,TypeError,KeyError):raise HTTPException(403,'Открой результат из Telegram заново')
    with Session.begin() as db:
        rate(db,'telegram-report:'+str(user_id),10)
        report=db.scalar(select(AuditReport).where(AuditReport.verified_user_id==user_id,AuditReport.is_test.is_(data.get('test') is True)).order_by(AuditReport.created_at.desc()).limit(1))
        if not report:raise HTTPException(404,'Нет переданного результата')
        lead=db.scalar(select(Lead).where(Lead.id==report.lead_id).with_for_update())
        from urllib.parse import parse_qs
        native_session=bool(parse_qs(data['init_data']).get('query_id'))
        event(db,lead,('test_' if report.is_test else '')+'result_opened',{'message_key':'4','identity':'telegram_verified','telegram_session':native_session})
        response=JSONResponse({'message':report.message,'code':report.code,'is_test':report.is_test})
        new_web_session(db,lead,response,is_test=report.is_test,verified_user_id=user_id)
        return response

@app.post('/api/verify-telegram-session')
async def verify_telegram_session(request:Request):
    origin(request)
    from .telegram_auth import user_from_init_data
    try:
        data=await request.json()
        if not isinstance(data,dict):raise ValueError()
        user_id=user_from_init_data(data.get('init_data'),config.BOT_TOKEN)
    except (ValueError,TypeError,KeyError):raise HTTPException(403)
    with Session.begin() as db:
        lead=website_lead(db,request);rate(db,'verify-session:'+lead.id,10)
        if lead.telegram_user_id and lead.telegram_user_id!=user_id:raise HTTPException(403,'Пересланная ссылка не подтверждает личность')
        session=db.get(WebSession,digest(request.cookies['ms_web']));session.verified_user_id=user_id
    return {'verified':True}

@app.post('/api/telegram-event')
async def telegram_event(request:Request):
    origin(request)
    from .telegram_auth import user_from_init_data
    try:
        data=await request.json()
        if not isinstance(data,dict) or data.get('kind')!='dm_clicked':raise ValueError()
        user_id=user_from_init_data(data.get('init_data'),config.BOT_TOKEN)
    except (ValueError,TypeError,KeyError):raise HTTPException(403)
    with Session.begin() as db:
        rate(db,'telegram-events:'+str(user_id),20)
        lead=db.scalar(select(Lead).where(Lead.telegram_user_id==user_id).with_for_update())
        if not lead:raise HTTPException(404)
        event(db,lead,('test_' if data.get('test') is True else '')+'dm_clicked',{'message_key':'4','identity':'telegram_verified'})
    return {'ok':True}

@app.post('/internal/maintenance')
def maintenance(request:Request):
    if not config.SCHEDULE_SECRET or not hmac.compare_digest(request.headers.get('authorization',''),'Bearer '+config.SCHEDULE_SECRET):raise HTTPException(403)
    from .safety import create_backup
    create_backup()
    from .manage import main
    with Session.begin() as db:
        for cls in (WebSession,Link,AdminSession,RateLimit):db.execute(delete(cls).where(cls.expires_at<now()))
    return {'backup_created':True}

@app.get('/crm/style.css')
def style():
    source=(config.ROOT/'index.html').read_text(encoding='utf-8')
    font=re.search(r'@font-face\s*\{[^}]+\}',source).group()
    return HTMLResponse(font+'\n'+(config.ROOT/'bot/static/crm.css').read_text(encoding='utf-8'),media_type='text/css')

@app.get('/',response_class=HTMLResponse)
@app.get('/audit/',response_class=HTMLResponse)
def page(request:Request):
    with Session.begin() as db:
        token=request.cookies.get('ms_web',''); session=db.get(WebSession,digest(token)) if token else None
        lead=db.get(Lead,session.lead_id) if session and session.expires_at>now() else None
        cfg=settings(db)
        source=(config.ROOT/('audit/index.html' if request.url.path=='/audit/' else 'index.html')).read_text(encoding='utf-8')
        # Server-only enhancement. GitHub Pages/file:// keeps the original offline behavior.
        source=source.replace('</body>', '<script src="/integration.js" defer></script></body>')
        trainer=json.dumps(cfg['trainer_url']).replace('<','\\u003c')
        privacy=json.dumps(cfg['privacy_url']).replace('<','\\u003c')
        channel=json.dumps(cfg['channel_url']).replace('<','\\u003c')
        source=source.replace('</body>',f'<script>window.MS_SERVER={{trainer:{trainer},privacy:{privacy},channel:{channel}}};</script></body>')
        response=HTMLResponse(source)
        if not lead:
            rate(db,'session:'+request.client.host,30)
            lead=Lead(); db.add(lead); db.flush(); new_web_session(db,lead,response)
        return response

@app.get('/crm/login',response_class=HTMLResponse)
def login_page(request:Request):
    token=secrets.token_urlsafe(32)
    response=templates.TemplateResponse(request=request,name='login.html',context={'csrf':token,'error':''})
    response.set_cookie('ms_login',token,httponly=True,secure=config.SECURE,samesite='strict',max_age=600)
    return response

@app.post('/crm/login')
async def login(request:Request):
    origin(request); form=await request.form()
    if not secrets.compare_digest(str(form.get('csrf','')),request.cookies.get('ms_login','')) or not form.get('csrf'): raise HTTPException(403)
    with Session.begin() as db: rate(db,'login:'+request.client.host,5,15)
    try:
        if not config.ADMIN_PASSWORD_HASH: raise VerificationError()
        PasswordHasher().verify(config.ADMIN_PASSWORD_HASH,str(form.get('password','')))
    except (VerificationError,InvalidHashError):
        return templates.TemplateResponse(request=request,name='login.html',context={'csrf':form.get('csrf'),'error':'Не удалось войти. Проверь пароль.'},status_code=401)
    token=secrets.token_urlsafe(32)
    with Session.begin() as db: db.add(AdminSession(id=digest(token),csrf=secrets.token_urlsafe(32),expires_at=now()+timedelta(hours=8)))
    response=RedirectResponse('/crm',303); response.set_cookie('ms_admin',token,httponly=True,secure=config.SECURE,samesite='strict',max_age=28800)
    return response

@app.get('/crm',response_class=HTMLResponse)
def analytics_page(request:Request,source:str='',since:str='',until:str=''):
    from .analytics import report
    with Session.begin() as db:
        auth=admin(db,request)
        try:data=report(db,source,since,until)
        except ValueError:raise HTTPException(422,'Проверь даты периода')
        cfg=settings(db)
        from .runtime import mode
        return templates.TemplateResponse(request=request,name='analytics.html',context={'data':data,'source':source,'since':since,'until':until,'csrf':auth.csrf,'mode':mode(db),'welcome_only':config.TEST_WELCOME_ONLY,'entry_url':config.BASE_URL+'/b/ig_bio','invitation_url':config.BASE_URL+'/entry/ig_bio_page','messages':cfg['messages']})

@app.get('/crm/leads',response_class=HTMLResponse)
def crm(request:Request,q:str='',source:str='',status:str='',completed:str='',contact:str='',since:str='',until:str='',metric:str='',step:str=''):
    with Session.begin() as db:
        auth=admin(db,request); query=select(Lead)
        if metric:
            from .analytics import cohort,metric_query
            try:query=query.where(Lead.id.in_(cohort(source,since,until)),Lead.id.in_(metric_query(metric,step or None)))
            except ValueError:raise HTTPException(422,'Некорректный фильтр аналитики')
        if q:
            report_ids=select(AuditReport.lead_id).where(AuditReport.code.ilike('%'+q[:100]+'%'))
            query=query.where(Lead.name.ilike('%'+q[:100]+'%')|Lead.username.ilike('%'+q[:100]+'%')|Lead.id.in_(report_ids))
        if source: query=query.where(Lead.source==source)
        if status: query=query.where(Lead.status==status)
        if completed: query=query.where(Lead.audit_completed==(completed=='yes'))
        if contact: query=query.where((Lead.username.is_not(None)|Lead.id.in_(select(AuditReport.lead_id).where(AuditReport.contact!=''))) if contact=='yes' else (Lead.username.is_(None)&~Lead.id.in_(select(AuditReport.lead_id).where(AuditReport.contact!=''))))
        if since and not metric:
            try: query=query.where(Lead.created_at>=datetime.fromisoformat(since))
            except ValueError: raise HTTPException(422)
        leads=list(db.scalars(query.order_by(Lead.last_at.desc()).limit(200)))
        stages={};last_actions={}
        funnel=[('bot_started','Бот запущен'),('page_opened','Страница открыта'),('audit_started','Аудит начат'),('audit_completed','Аудит завершён'),('result_transferred','Результат передан'),('dm_clicked','Переход в личку')]
        for lead in leads:
            history=list(db.scalars(select(Event).where(Event.lead_id==lead.id).order_by(Event.created_at.desc())))
            facts={e.kind for e in history}
            stages[lead.id]=next((label for kind,label in reversed(funnel) if kind in facts),'Нет событий')
            last_actions[lead.id]=history[0].kind if history else 'Нет событий'
        summary={}
        for path in ('bot','youtube'):
            ids=select(Lead.id).where(Lead.path==path)
            summary[path]={k:db.scalar(select(func.count(func.distinct(Event.lead_id))).where(Event.lead_id.in_(ids),Event.kind==k)) for k in ['bot_started','page_opened','audit_completed','result_transferred','dm_clicked']}
            summary[path]['web_sessions']=db.scalar(select(func.count()).select_from(WebSession).where(WebSession.lead_id.in_(ids)))
            summary[path]['telegram_users']=db.scalar(select(func.count()).select_from(Lead).where(Lead.path==path,Lead.telegram_user_id.is_not(None)))
            for k in ('переписка началась','клиент'): summary[path][k]=db.scalar(select(func.count()).select_from(Lead).where(Lead.path==path,Lead.status==k))
        return templates.TemplateResponse(request=request,name='list.html',context={'leads':leads,'stages':stages,'last_actions':last_actions,'summary':summary,'csrf':auth.csrf,'statuses':config.STATUSES,'q':q})

@app.get('/crm/leads/{lead_id}',response_class=HTMLResponse)
def card(lead_id:str,request:Request):
    with Session.begin() as db:
        auth=admin(db,request); lead=db.get(Lead,lead_id)
        if not lead: raise HTTPException(404)
        rows={name:list(db.scalars(select(cls).where(cls.lead_id==lead_id).order_by(cls.created_at.desc()))) for name,cls in [('events',Event),('reports',AuditReport),('conversations',Conversation),('notes',Note)]}
        jobs=list(db.scalars(select(Job).where(Job.lead_id==lead_id).order_by(Job.due_at)))
        return templates.TemplateResponse(request=request,name='card.html',context={'lead':lead,'csrf':auth.csrf,'statuses':config.STATUSES,'jobs':jobs,**rows})

@app.post('/crm/leads/{lead_id}')
async def edit_card(lead_id:str,request:Request):
    form=await request.form()
    with Session.begin() as db:
        admin(db,request,str(form.get('csrf','')))
        lead=db.scalar(select(Lead).where(Lead.id==lead_id).with_for_update())
        if not lead: raise HTTPException(404)
        action=form.get('action')
        if action=='status':
            status=form.get('status')
            if status not in config.STATUSES: raise HTTPException(422)
            lead.status=status; event(db,lead,'admin_status:'+status)
            if status in config.STOP_STATUSES: pause(db,lead,'status')
        elif action=='pause': pause(db,lead,'admin'); event(db,lead,'admin_pause')
        elif action=='resume-chain':
            if lead.stopped or lead.blocked or lead.status in config.STOP_STATUSES:raise HTTPException(409,'Сначала проверь согласие на сообщения, блокировку и статус карточки')
            lead.pause_reason=None
            from sqlalchemy import update
            db.execute(update(Job).where(Job.lead_id==lead.id,Job.message_key.in_(['1','2','3','4']),Job.state=='skipped',Job.error.in_(['admin','status','blocked','dm_clicked','user_message','stopped'])).values(state='pending',due_at=now(),error=None))
            event(db,lead,'admin_resume')
        elif action=='note':
            text=str(form.get('text','')).strip()[:4000]
            if not text: raise HTTPException(422,'Напиши заметку')
            db.add(Note(lead_id=lead.id,text=text)); lead.next_contact=str(form.get('next_contact',''))[:32]
        elif action=='reply':
            if not lead.chat_id or lead.stopped or lead.blocked: raise HTTPException(409,'Ответ через бота недоступен')
            text=str(form.get('text','')).strip()
            if not 1<=len(text)<=4000 or form.get('confirmed')!='yes': raise HTTPException(422,'Подтверди отправку текста')
            conversation=Conversation(lead_id=lead.id,direction='out_queued',text=text);db.add(conversation);db.flush()
            enqueue(db,lead,'reply',{'text':text,'buttons':[],'image':'','conversation_id':conversation.id});event(db,lead,'admin_reply_queued')
        elif action=='link_report':
            code=str(form.get('code','')).upper().strip()
            report=db.scalar(select(AuditReport).where(AuditReport.code==code).with_for_update())
            if not report or not lead.telegram_user_id: raise HTTPException(422,'Не найден отчёт или Telegram профиль')
            original=db.get(Lead,report.lead_id)
            if original.telegram_user_id: raise HTTPException(409,'Отчёт уже связан с Telegram профилем')
            report.lead_id=lead.id; event(db,lead,'admin_report_linked:'+code); event(db,original,'admin_report_moved:'+code)
        elif action=='delete':
            if form.get('confirm')!=lead.id: raise HTTPException(422,'Подтверди удаление')
            from .manage import record_deletion
            try:record_deletion(lead.id)
            except Exception:raise HTTPException(503,'Удаление не выполнено: недоступен защищённый журнал. Попробуй позже.')
            db.add(Deletion(id=lead.id))
            for cls in (Job,Link,WebSession,Event,AuditReport,Conversation,Note,Enrollment): db.execute(delete(cls).where(cls.lead_id==lead.id))
            db.delete(lead)
            return RedirectResponse('/crm',303)
        else: raise HTTPException(422)
    from .worker import dispatch_immediate
    await dispatch_immediate(lead_id)
    return RedirectResponse('/crm/leads/'+lead_id,303)

def validate_settings(cfg):
    from .seed_messages import defaults
    expected=defaults()
    if set(cfg)!=set(expected): raise ValueError('Набор настроек не совпадает')
    for name in ('channel_url','trainer_url'):
        url=urlparse(cfg[name])
        if url.scheme!='https' or url.hostname!='t.me' or not url.path.strip('/'): raise ValueError('Нужна ссылка Telegram: '+name)
    for name in ('privacy_url','resource_post_url'):
        if cfg[name] and (urlparse(cfg[name]).scheme!='https' or not urlparse(cfg[name]).hostname): raise ValueError('Нужна HTTPS ссылка: '+name)
    for name in ('enabled','resource_post_enabled','test_accounts_verified'):
        if type(cfg[name]) is not bool: raise ValueError('Нужен флаг: '+name)
    if cfg['resource_post_enabled'] and not cfg['resource_post_url']: raise ValueError('Сначала проверь ссылку на таблицу')
    if cfg['enabled'] and (not cfg['privacy_url'] or not config.BOT_TOKEN or not config.BOT_USERNAME or not config.WEBHOOK_SECRET or not config.ADMIN_CHAT_ID or not config.SECURE): raise ValueError('Не заполнены обязательные настройки или HTTPS')
    if cfg['enabled'] and config.SEND_MODE=='live' and not cfg['test_accounts_verified']: raise ValueError('Сначала проверь тестовые аккаунты')
    if not all(type(cfg[x]) is int for x in ('window_start','window_end','gap_hours')) or not (0<=cfg['window_start']<cfg['window_end']<=24 and cfg['gap_hours']>=8): raise ValueError('Неверное окно или интервал меньше 8 часов')
    if set(cfg['messages'])!={'1','2','3','4'}: raise ValueError('Нужно четыре шага')
    for key,step in cfg['messages'].items():
        if set(step)!=set(expected['messages'][key]): raise ValueError('Неверные поля шага')
        if type(step['enabled']) is not bool or type(step['delay_hours']) not in (int,float) or not 0<=step['delay_hours']<=8760: raise ValueError('Неверная задержка')
        if not isinstance(step['text'],str) or not 1<=len(step['text'])<=1024: raise ValueError('Текст: от 1 до 1024 символов')
        if not isinstance(step['button'],str) or not 1<=len(step['button'])<=64: raise ValueError('Неверная подпись кнопки')
        if step['image'] and not re.fullmatch(r'[A-Za-z0-9_]+\.png',step['image']): raise ValueError('Укажи PNG из bot/spec/assets')
        if step['image'] and not (config.ROOT/'bot/spec/assets'/step['image']).is_file(): raise ValueError('Картинка не найдена')
        if 'alternative' in step and (not isinstance(step['alternative'],str) or not 1<=len(step['alternative'])<=1024): raise ValueError('Неверный альтернативный текст')
    if cfg['messages']['1']['delay_hours']!=0: raise ValueError('Первое сообщение выдаётся сразу')
    if not isinstance(cfg['sources'],dict) or any(not re.fullmatch('[A-Za-z0-9_-]{1,64}',k) or not isinstance(v,str) or len(v)>64 for k,v in cfg['sources'].items()): raise ValueError('Неверные метки источников')

@app.get('/crm/settings',response_class=HTMLResponse)
def settings_page(request:Request):
    with Session.begin() as db:
        auth=admin(db,request)
        cfg=settings(db)
        return templates.TemplateResponse(request=request,name='settings.html',context={'csrf':auth.csrf,'cfg':cfg,'sources_text':'\n'.join(k+'='+v for k,v in cfg['sources'].items()),'value':json.dumps(cfg,ensure_ascii=False,indent=2),'mode':config.SEND_MODE})

@app.get('/crm/system',response_class=HTMLResponse)
def system_page(request:Request):
    from .operations import launch_checks
    with Session.begin() as db:
        auth=admin(db,request)
        try:checks,flags,backup=launch_checks(db)
        except Exception:checks=[('Хранилище резервных копий недоступно',False)];flags={};backup=None
        from .runtime import mode
        return templates.TemplateResponse(request=request,name='system.html',context={'csrf':auth.csrf,'checks':checks,'flags':flags,'backup':backup,'mode':mode(db),'ready':all(ok for name,ok in checks)})

@app.post('/crm/system')
async def system_action(request:Request):
    form=await request.form();lead_id=None
    with Session.begin() as db:
        admin(db,request,str(form.get('csrf','')))
        action=form.get('action')
        if action=='preview':
            from .operations import preview
            try:lead_id=preview(db,str(form.get('key','')))
            except ValueError as exc:raise HTTPException(422,str(exc))
        elif action=='test-link':
            if config.SEND_MODE!='test':raise HTTPException(409,'Тестовый режим выключен')
            lead=db.scalar(select(Lead).where(Lead.telegram_user_id.in_(config.TEST_CHAT_IDS),Lead.chat_id==config.ADMIN_CHAT_ID))
            if not lead:raise HTTPException(404)
            from .service import link
            return JSONResponse({'url':link(db,lead,'audit','test:audit')})
        elif action=='test-delete-card':
            if config.SEND_MODE!='test':raise HTTPException(409)
            disposable=Lead(name='Тест удаления — техническая проверка',path='test',source='system_test')
            db.add(disposable);db.flush()
            return JSONResponse({'lead_id':disposable.id})
        elif action=='approve':
            row=db.get(Setting,'launch_review')
            if not row:row=Setting(id='launch_review',value={});db.add(row)
            row.value={**row.value,'privacy_approved':form.get('privacy_approved')=='on','channel_approved':form.get('channel_approved')=='on','approved_at':now().isoformat()}
        elif action=='activate':
            from .operations import launch_checks
            checks,flags,backup=launch_checks(db)
            if config.SEND_MODE=='disabled' or not all(ok for label,ok in checks):raise HTTPException(409,'Сначала заверши проверки и подтверждения на странице запуска')
            if form.get('confirmed')!='yes':raise HTTPException(422,'Подтверди включение публичного режима')
            cfg=dict(settings(db));cfg['test_accounts_verified']=True;cfg['enabled']=True
            db.get(Setting,'campaign').value=cfg
            row=db.get(Setting,'runtime')
            if not row:row=Setting(id='runtime',value={});db.add(row)
            row.value={'live_enabled':True,'enabled_at':now().isoformat()}
        elif action=='disable-live':
            row=db.get(Setting,'runtime')
            if row:row.value={'live_enabled':False,'disabled_at':now().isoformat()}
        elif action=='backup':
            from .safety import create_backup,verify_restore
            try:create_backup();verify_restore()
            except Exception:raise HTTPException(503,'Не удалось проверить резервную копию. Подробности подключения скрыты.')
            row=db.get(Setting,'launch_review')
            if not row:row=Setting(id='launch_review',value={});db.add(row)
            row.value={**row.value,'restore_verified':True,'restore_verified_at':now().isoformat()}
        elif action=='verify-backup':
            from .safety import verify_restore
            try:verify_restore()
            except Exception:raise HTTPException(503,'Изолированное восстановление не прошло')
        elif action=='queue-test':
            if config.SEND_MODE!='test':raise HTTPException(409)
            from .pg_checks import run
            try:result=run()
            except Exception:raise HTTPException(503,'Проверка очереди не завершена. Рабочие данные не менялись.')
            row=db.get(Setting,'launch_review')
            if not row:row=Setting(id='launch_review',value={});db.add(row)
            row.value={**row.value,'queue_verified':all(result.values()),'queue_verified_at':now().isoformat()}
        else:raise HTTPException(422)
    if lead_id:
        from .worker import dispatch_immediate
        await dispatch_immediate(lead_id)
    return RedirectResponse('/crm/system',303)

@app.post('/crm/settings')
async def save_settings(request:Request):
    form=await request.form()
    with Session.begin() as db:
        admin(db,request,str(form.get('csrf','')))
        try:
            if 'value' in form:cfg=json.loads(str(form['value']))
            else:
                cfg=json.loads(json.dumps(settings(db)))
                for key in ('channel_url','trainer_url','resource_post_url','privacy_url'):cfg[key]=str(form.get(key,'')).strip()
                for key in ('enabled','resource_post_enabled'):cfg[key]=form.get(key)=='on'
                for key in ('window_start','window_end','gap_hours'):cfg[key]=int(form.get(key,''))
                cfg['sources']={}
                for line in str(form.get('sources','')).splitlines():
                    if not line.strip():continue
                    tag,label=line.split('=',1);cfg['sources'][tag.strip()]=label.strip()
                for key,step in cfg['messages'].items():
                    for field in ('text','button','image'):step[field]=str(form.get('message_'+key+'_'+field,'')).strip()
                    step['enabled']=form.get('message_'+key+'_enabled')=='on'
                    step['delay_hours']=float(form.get('message_'+key+'_delay',''))
                    if 'alternative' in step:step['alternative']=str(form.get('message_'+key+'_alternative','')).strip()
            validate_settings(cfg)
        except (ValueError,TypeError,KeyError) as exc: raise HTTPException(422,str(exc))
        settings(db); db.get(Setting,'campaign').value=cfg
        # Recalculate only pending campaign deadlines relative to first start.
        for job in db.scalars(select(Job).where(Job.state=='pending',Job.enrollment_id.is_not(None))):
            enrollment=db.get(Enrollment,job.enrollment_id)
            deadline=enrollment.created_at+timedelta(hours=cfg['messages'][job.message_key]['delay_hours'])
            job.due_at=max(job.due_at,deadline) if job.error=='429' else deadline
            job.snapshot=None
    return RedirectResponse('/crm/settings',303)

@app.post('/crm/logout')
async def logout(request:Request):
    form=await request.form()
    with Session.begin() as db:
        auth=admin(db,request,str(form.get('csrf',''))); db.delete(auth)
    response=RedirectResponse('/crm/login',303); response.delete_cookie('ms_admin'); return response
