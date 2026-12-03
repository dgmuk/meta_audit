import os
os.environ['DATABASE_URL']='sqlite:///./bot/test.db'
from datetime import datetime,timedelta
from sqlalchemy import select
from fastapi.testclient import TestClient
from bot import config
from bot.db import Session,Lead,Job,Event,EntryClick,Link,now
from bot.analytics import report,cohort
from bot.service import handle_update,link,digest,event
from bot.app import app
from bot.tests.test_chain import database,update,start,FakeBot,run

def test_counts_use_unique_bot_profiles_and_confirmed_send_not_anonymous_sessions():
    start()
    with Session.begin() as db:
        lead=db.scalar(select(Lead));lead_id=lead.id
        for key in ('1','2'):
            job=db.scalar(select(Job).where(Job.message_key==key));job.state='sent';job.sent_at=now()
        db.add(Lead(name='Не пользователь бота',path='youtube'))
        for _ in range(3):event(db,lead,'lesson_clicked',{'message_key':'1'})
        event(db,lead,'audit_completed')
        result=report(db)
        assert result['total']==1
        assert result['rows'][0]['sent']==1 and result['rows'][2]['sent']==0
        assert result['rows'][0]['clicks'][0]['count']==1
        assert next(x for x in result['funnel'] if x['label']=='Завершили аудит')['count']==1

def test_stop_and_block_are_separate_and_keep_last_sent_step_after_resume():
    start()
    with Session.begin() as db:
        job=db.scalar(select(Job).where(Job.message_key=='2'));job.state='sent';job.sent_at=now()
        handle_update(db,update('/stop',2));handle_update(db,update('/stop',3));handle_update(db,update('/resume',4))
        handle_update(db,{'update_id':5,'my_chat_member':{'chat':{'id':42},'old_chat_member':{'status':'member'},'new_chat_member':{'status':'kicked'}}})
        result=report(db)
        assert result['stops']==1 and result['stopped_now']==0
        assert result['blocks']==1 and result['unavailable_now']==1
        assert result['rows'][1]['stops']==1 and result['rows'][1]['blocks']==1
        assert db.scalar(select(Event).where(Event.kind=='reminders_disabled')).details['after_step']=='2'

def test_forbidden_delivery_does_not_invent_confirmed_block():
    from aiogram.exceptions import TelegramForbiddenError
    from aiogram.methods import SendMessage
    start()
    run(FakeBot(TelegramForbiddenError(method=SendMessage(chat_id=42,text='test'),message='user is deactivated')))
    with Session() as db:
        result=report(db)
        assert result['blocks']==0 and result['unavailable']==1

def test_step_click_attribution_and_entry_browser_counts(monkeypatch):
    start();monkeypatch.setattr(config,'BOT_USERNAME','MetaSystemTrainingBot')
    with Session.begin() as db:
        url=link(db,db.scalar(select(Lead)),'audit','3')
    with TestClient(app,base_url=config.BASE_URL) as c:
        c.get(url)
        for _ in range(2):
            r=c.get('/b/ig_bio',follow_redirects=False)
            assert r.status_code==303 and r.headers['location']=='https://t.me/MetaSystemTrainingBot?start=ig_bio'
    with Session() as db:
        result=report(db)
        assert result['entry_total']==2 and result['entry_unique']==1
        assert result['total']==1
        assert next(x for x in result['rows'][2]['clicks'] if x['label']=='Аудит')['count']==1

def test_cohort_dates_follow_moscow_and_source_filters():
    with Session.begin() as db:
        # 21:30 UTC is already December 4 in Moscow.
        lead=Lead(telegram_user_id=7,chat_id=7,path='bot',source='ig_bio',created_at=datetime(2026,12,3,21,30))
        db.add(lead);db.flush();event(db,lead,'bot_started')
        assert report(db,since='2026-12-04',until='2026-12-04')['total']==1
        assert report(db,since='2026-12-03',until='2026-12-03')['total']==0
        assert report(db,source='other')['total']==0

def test_history_without_step_context_stays_unattributed():
    start()
    with Session.begin() as db:
        event(db,db.scalar(select(Lead)),'bot_blocked')
        result=report(db)
        assert result['blocks']==1
        assert all(row['blocks']==0 for row in result['rows'])
        assert result['losses'][-1]['blocks']==1
