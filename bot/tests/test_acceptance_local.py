import os
os.environ['DATABASE_URL']='sqlite:///./bot/test.db'
import asyncio
from datetime import datetime,timedelta
from uuid import uuid4
import pytest
from sqlalchemy import select,func
from fastapi.testclient import TestClient
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendPhoto
from bot import config
from bot.db import Session,Lead,Job,Setting,AuditReport,now
from bot.service import settings,handle_update,event,link
from bot.audit_model import calculate
from bot.worker import tick
from bot.app import app
from bot.tests.test_chain import database,start,update,answers,FakeBot,run

def test_all_four_steps_and_latest_report(monkeypatch):
    start();clock=[datetime(2026,12,3,7)]
    monkeypatch.setattr('bot.worker.now',lambda:clock[0])
    with Session.begin() as db:
        for j in db.scalars(select(Job)):j.due_at=clock[0]-timedelta(hours=5-int(j.message_key))
    bot=FakeBot();run(bot);run(bot)
    assert len(bot.sent)==2
    clock[0]+=timedelta(hours=8);run(bot)
    assert len(bot.sent)==3
    with Session.begin() as db:
        lead=db.scalar(select(Lead));a=answers();computed=calculate(a)
        db.add(AuditReport(lead_id=lead.id,submission_id=str(uuid4()),session_hash='test',code='LATEST01',answers=a,result=computed['result'],model_version=computed['version'],message=computed['message']+'\nКод отчёта: LATEST01',contact='',consent_version='v1'))
    # 23:00 Moscow is quiet; the fourth message moves to next morning.
    clock[0]+=timedelta(hours=8);run(bot);assert len(bot.sent)==3
    clock[0]=datetime(2026,12,4,6);run(bot)
    assert len(bot.sent)==4
    assert 'После аудита у тебя уже есть первый ориентир.' in bot.sent[-1][1]
    with Session() as db: assert all(j.state=='sent' for j in db.scalars(select(Job)))

def test_live_gate_cannot_be_bypassed_by_env_change(monkeypatch):
    start();monkeypatch.setattr(config,'SEND_MODE','live')
    bot=FakeBot();run(bot);assert not bot.sent

def test_photo_rejection_falls_back_to_text():
    class RejectPhoto(FakeBot):
        async def send_photo(self,*args,**kwargs):
            raise TelegramBadRequest(method=SendPhoto(chat_id=42,photo='x'),message='invalid photo')
    start();bot=RejectPhoto();run(bot)
    assert len(bot.sent)==1 and 'доступ к уроку' in bot.sent[0][1]

def test_stopped_resume_requires_telegram_action():
    start()
    with Session.begin() as db:
        handle_update(db,update('/stop',2))
        handle_update(db,{'update_id':3,'callback_query':{'id':'callback','from':{'id':42},'data':'resume'}})
        assert not db.scalar(select(Lead)).stopped

def test_forwarded_link_does_not_grant_report_reading():
    start()
    with Session.begin() as db:url=link(db,db.scalar(select(Lead)),'audit');result_url=link(db,db.scalar(select(Lead)),'result')
    with TestClient(app,base_url=config.BASE_URL) as original:
        original.get(url)
        payload={'answers':answers(),'submission_id':str(uuid4()),'consent':True,'contact':''}
        r=original.post('/api/audits',json=payload,headers={'origin':config.BASE_URL});assert r.status_code==200
        code=r.json()['code'];assert code in original.get('/result').text
        with TestClient(app,base_url=config.BASE_URL) as forwarded:
            forwarded.get(url)
            assert code not in forwarded.get('/result').text
            assert forwarded.post('/api/audits',json=payload,headers={'origin':config.BASE_URL}).status_code==409
            forwarded.get(result_url)
            assert code not in forwarded.get('/result').text

def test_settings_changes_preserve_sent_snapshot(monkeypatch):
    start();bot=FakeBot();run(bot)
    with Session.begin() as db:
        cfg=dict(settings(db));cfg['messages']=dict(cfg['messages']);cfg['messages']['1']={**cfg['messages']['1'],'text':'Новая редакция'}
        db.get(Setting,'campaign').value=cfg
        assert 'Привет! Я Дмитрий.' in db.scalar(select(Job).where(Job.message_key=='1')).snapshot['text']

def test_inbound_webhook_idempotency():
    with TestClient(app) as c:
        for _ in range(2):assert c.post('/telegram/webhook',json=update(),headers={'x-telegram-bot-api-secret-token':'test-secret'}).status_code==200
    with Session() as db:assert db.scalar(select(func.count()).select_from(Job))==4
