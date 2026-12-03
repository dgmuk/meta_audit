import os
os.environ['DATABASE_URL']='sqlite:///./bot/test.db'
import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter, TelegramForbiddenError
from aiogram.methods import SendMessage
from bot import config
from bot.db import Base, engine, Session, Lead, Job, Enrollment, Event, AuditReport, Conversation, Setting, now
from bot.app import app
from bot.audit_model import SCHEMA, calculate, validate_answers
from bot.service import handle_update, settings, slot, link, event, pause
from bot.worker import tick

@pytest.fixture(autouse=True)
def database(monkeypatch):
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    monkeypatch.setattr(config,'WEBHOOK_SECRET','test-secret')
    monkeypatch.setattr(config,'can_send',lambda chat: bool(chat))
    monkeypatch.setattr(config,'ADMIN_CHAT_ID',99)
    monkeypatch.setattr(config,'TEST_CHAT_IDS',{42,99})
    with Session.begin() as db:
        cfg=dict(settings(db));cfg['enabled']=True;cfg['privacy_url']='https://example.com/privacy'; db.get(Setting,'campaign').value=cfg
    yield

def update(text='/start ig_bio',n=1,user=42):
    return {'update_id':n,'message':{'message_id':n,'date':0,'chat':{'id':user,'type':'private'},'from':{'id':user,'is_bot':False,'first_name':'Тест','username':'tester'},'text':text}}

def start():
    with Session.begin() as db: handle_update(db,update())

def answers():
    a={q['id']:([q['options'][0][0]] if q.get('multi') else q['options'][0][0]) for q in SCHEMA['questions']}
    return {**a,'period':'month','comment':'Русский текст\nс переносом'}

class FakeBot:
    def __init__(self,error=None): self.sent=[];self.error=error
    async def send_message(self,chat,text,**kw):
        self.sent.append((chat,text,kw))
        if self.error: raise self.error
        return SimpleNamespace(message_id=len(self.sent))
    async def send_photo(self,chat,**kw):
        self.sent.append((chat,kw['caption'],kw))
        if self.error: raise self.error
        return SimpleNamespace(message_id=len(self.sent),photo=[SimpleNamespace(file_id='test-file')])

def run(bot): return asyncio.run(tick(bot))

def test_start_idempotency():
    start()
    with Session.begin() as db:
        handle_update(db,update());handle_update(db,update(n=2))
        assert db.scalar(select(func.count()).select_from(Lead))==1
        assert db.scalar(select(func.count()).select_from(Enrollment))==1
        assert db.scalar(select(func.count()).select_from(Job).where(Job.enrollment_id.is_not(None)))==4
    bot=FakeBot();run(bot);assert 'Привет! Я Дмитрий.' in bot.sent[0][1]

def test_stop_start_and_explicit_resume():
    start()
    with Session.begin() as db:
        handle_update(db,update('/stop',2)); handle_update(db,update('/start',3))
        lead=db.scalar(select(Lead));assert lead.stopped
        assert all(j.state=='skipped' for j in db.scalars(select(Job).where(Job.enrollment_id.is_not(None))))
        handle_update(db,update('/resume',4));assert not lead.stopped
        assert all(j.state=='pending' for j in db.scalars(select(Job).where(Job.enrollment_id.is_not(None))))

def test_message_pauses_and_ack_once():
    start()
    with Session.begin() as db:
        handle_update(db,update('Привет',2));handle_update(db,update('Второй вопрос',3))
        assert db.scalar(select(Lead)).pause_reason=='user_message'
        assert db.scalar(select(func.count()).select_from(Conversation))==2
        assert db.scalar(select(func.count()).select_from(Job).where(Job.message_key=='direct'))==1

def test_commands_do_not_pause():
    start()
    with Session.begin() as db:
        for n,c in enumerate(['/lesson','/audit','/channel'],2): handle_update(db,update(c,n))
        assert not db.scalar(select(Lead)).pause_reason

def test_quiet_hours_and_gap():
    cfg={'window_start':9,'window_end':21,'gap_hours':8}
    assert slot(datetime(2026,12,3,19),None,cfg)==datetime(2026,12,4,6)
    assert slot(datetime(2026,12,3,5),None,cfg)==datetime(2026,12,3,6)
    assert slot(datetime(2026,12,3,10),datetime(2026,12,3,9),cfg)==datetime(2026,12,3,17)

def test_audit_skips_third_not_channel(monkeypatch):
    start();bot=FakeBot();run(bot)
    fixed=datetime(2026,12,3,12)
    monkeypatch.setattr('bot.worker.now',lambda:fixed)
    with Session.begin() as db:
        lead=db.scalar(select(Lead));event(db,lead,'audit_completed')
        for j in db.scalars(select(Job).where(Job.message_key.in_(['2','3','4']))):j.due_at=fixed-timedelta(hours=1)
    run(bot);run(bot);run(bot)
    with Session() as db:
        assert db.scalar(select(Job).where(Job.message_key=='2')).state=='sent'
        assert db.scalar(select(Job).where(Job.message_key=='3')).state=='skipped'
        assert db.scalar(select(Job).where(Job.message_key=='4')).state=='pending'
    assert len(bot.sent)==2  # no catch-up burst

@pytest.mark.parametrize('error,state',[('timeout','uncertain'),('429','pending'),('blocked','failed')])
def test_delivery_errors(error,state):
    start();method=SendMessage(chat_id=42,text='x')
    exc={'timeout':TelegramNetworkError(method=method,message='timeout'),'429':TelegramRetryAfter(method=method,message='slow',retry_after=30),'blocked':TelegramForbiddenError(method=method,message='blocked')}[error]
    run(FakeBot(exc))
    with Session() as db:
        assert db.scalar(select(Job).where(Job.message_key=='1')).state==state
        if error=='blocked':assert db.scalar(select(Lead)).blocked

def test_crash_recovery_no_resend():
    start()
    with Session.begin() as db:
        j=db.scalar(select(Job).where(Job.message_key=='1'));j.state='sending';j.locked_at=now()-timedelta(minutes=10)
    bot=FakeBot();run(bot)
    with Session() as db:assert db.scalar(select(Job).where(Job.message_key=='1')).state=='uncertain'
    assert not bot.sent

def test_anonymous_consent_and_report_ownership():
    with TestClient(app) as c:
        r=c.get('/audit/');assert r.status_code==200 and 'integration.js' in r.text
        hdr={'origin':config.BASE_URL}
        assert c.get('/crm').status_code==401
        assert c.post('/api/events',json={'kind':'audit_completed'},headers=hdr).status_code==200
        with Session() as db:assert db.scalar(select(func.count()).select_from(AuditReport))==0
        payload={'answers':answers(),'submission_id':str(uuid4()),'consent':True,'contact':''}
        r=c.post('/api/audits',json=payload,headers=hdr);assert r.status_code==200,r.text
        assert 'Код отчёта:' in r.json()['message']
        assert c.post('/api/audits',json=payload,headers=hdr).json()['code']==r.json()['code']
        payload['consent']=False;assert c.post('/api/audits',json=payload,headers=hdr).status_code==422
        payload['consent']=True
        c.cookies.clear();c.get('/audit/')
        assert c.post('/api/audits',json=payload,headers=hdr).status_code==409
        c.cookies.set('ms_web','forged');assert c.post('/api/audits',json=payload,headers=hdr).status_code==401
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(AuditReport))==1
        assert all(not x.telegram_user_id for x in db.scalars(select(Lead)))

def test_go_strips_token_and_dm_pauses_without_status():
    start()
    with Session.begin() as db:
        lead=db.scalar(select(Lead));url=link(db,lead,'lesson');dm=link(db,lead,'dm')
    with TestClient(app) as c:
        r=c.get(url,follow_redirects=False);assert r.status_code==303 and r.headers['location']=='/'
        assert 'ms_web=' in r.headers['set-cookie']
        c.get(dm,follow_redirects=False)
        assert c.get('/api/audits/123').status_code==404
        assert c.get('/result').status_code==200
    with Session() as db:
        lead=db.scalar(select(Lead));assert lead.pause_reason=='dm_clicked' and lead.status=='новый'

def test_resume_get_never_enables():
    start()
    with Session.begin() as db:
        handle_update(db,update('/stop',2));lead=db.scalar(select(Lead));url=link(db,lead,'resume')
    with TestClient(app) as c:assert c.get(url).status_code==404
    with Session() as db:assert db.scalar(select(Lead)).stopped

def test_validation_and_model():
    a=answers();r=calculate(a);assert set(r['result'])=={'good','check','next'}
    assert 'Русский текст\nс переносом' in r['message']
    a['metrics']=['none','weight']
    with pytest.raises(ValueError): validate_answers(a)

def test_api_security_and_limits():
    with TestClient(app) as c:
        c.get('/audit/')
        assert c.post('/api/events',json={'kind':'audit_completed'},headers={'origin':'https://evil.example'}).status_code==403
        assert c.post('/api/events',json={'kind':'page_opened','telegram_user_id':42},headers={'origin':config.BASE_URL}).status_code==422
        assert c.post('/telegram/webhook',json=update()).status_code==403
        for _ in range(60): assert c.post('/api/events',json={'kind':'page_opened'},headers={'origin':config.BASE_URL}).status_code==200
        assert c.post('/api/events',json={'kind':'page_opened'},headers={'origin':config.BASE_URL}).status_code==429

def test_admin_login_csrf_and_reply_disabled(monkeypatch):
    from argon2 import PasswordHasher
    monkeypatch.setattr(config,'ADMIN_PASSWORD_HASH',PasswordHasher().hash('test-password-only'))
    start()
    with TestClient(app) as c:
        c.get('/crm/login');token=c.cookies['ms_login']
        assert c.post('/crm/login',data={'csrf':token,'password':'test-password-only'},headers={'origin':config.BASE_URL}).status_code==200
        with Session() as db:lead=db.scalar(select(Lead));lead_id=lead.id
        r=c.get('/crm/leads/'+lead_id);assert r.status_code==200
        import re
        csrf=re.search('name="csrf" value="([^"]+)"',r.text).group(1)
        assert c.post('/crm/leads/'+lead_id,data={'csrf':'bad','action':'pause'},headers={'origin':config.BASE_URL}).status_code==403
        with Session.begin() as db:db.get(Lead,lead_id).stopped=True
        assert c.post('/crm/leads/'+lead_id,data={'csrf':csrf,'action':'reply','text':'x','confirmed':'yes'},headers={'origin':config.BASE_URL}).status_code==409
