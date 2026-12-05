from copy import deepcopy
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from bot.db import Session, Lead, Job, Enrollment
from bot.service import allowed, event, pause, restore_dm_second_message, handle_update, resume_remaining_campaign
from bot.worker import snapshot as real_snapshot
from bot.tests.test_chain import database, start, FakeBot, run, update


def ready(monkeypatch):
    start()
    clock = datetime(2026, 12, 5, 10)
    monkeypatch.setattr('bot.worker.now', lambda: clock)
    monkeypatch.setattr('bot.service.now', lambda: clock)
    with Session.begin() as db:
        enrollment = db.scalar(select(Enrollment))
        enrollment.created_at = clock - timedelta(hours=5)
        jobs = {j.message_key: j for j in db.scalars(select(Job))}
        jobs['1'].state = 'sent'; jobs['1'].sent_at = enrollment.created_at
        for key in ('2','3','4'):jobs[key].due_at = clock + timedelta(minutes=int(key)-4)
    return clock


def test_dm_keeps_second_then_finishes_without_resending(monkeypatch):
    ready(monkeypatch)
    with Session.begin() as db:
        lead = db.scalar(select(Lead)); event(db, lead, 'dm_clicked')
        assert allowed(lead,'2') and not allowed(lead,'3') and not allowed(lead,'4')
        jobs = {j.message_key: j for j in db.scalars(select(Job))}
        assert jobs['2'].state == 'pending'
        assert jobs['3'].state == jobs['4'].state == 'skipped'
    bot = FakeBot(); run(bot); run(bot)
    assert len(bot.sent) == 1
    with Session.begin() as db:
        second = db.scalar(select(Job).where(Job.message_key=='2'))
        sent = (second.sent_at, deepcopy(second.snapshot), second.message_id)
        event(db, db.scalar(select(Lead)), 'dm_clicked')
        assert restore_dm_second_message(db, db.scalar(select(Lead))) == 0
        assert second.state == 'sent' and sent == (second.sent_at,second.snapshot,second.message_id)
    run(bot); assert len(bot.sent)==1


@pytest.mark.parametrize('reason',['stop','blocked','admin','user_message','status'])
def test_dm_never_overrides_stronger_stop(monkeypatch,reason):
    ready(monkeypatch)
    with Session.begin() as db:
        lead=db.scalar(select(Lead))
        if reason=='stop':lead.stopped=True
        elif reason=='blocked':lead.blocked=True
        elif reason=='status':lead.status='переписка началась'
        pause(db,lead,reason);event(db,lead,'dm_clicked')
        assert lead.pause_reason==reason and not allowed(lead,'2')
        assert restore_dm_second_message(db,lead)==0
        assert all(j.state=='skipped' for j in db.scalars(select(Job).where(Job.message_key.in_(['2','3','4']))))
    bot=FakeBot();run(bot);assert not bot.sent


@pytest.mark.parametrize('reason',['stop','blocked','admin','user_message','status'])
def test_stop_after_dm_cancels_the_remaining_second(monkeypatch,reason):
    ready(monkeypatch)
    with Session.begin() as db:
        lead=db.scalar(select(Lead));event(db,lead,'dm_clicked')
        if reason=='stop':lead.stopped=True
        elif reason=='blocked':lead.blocked=True
        elif reason=='status':lead.status='клиент'
        pause(db,lead,reason)
        assert not allowed(lead,'2')
    bot=FakeBot();run(bot);assert not bot.sent


def test_historical_dm_cancellation_restores_only_second_and_keeps_backoff(monkeypatch):
    clock=ready(monkeypatch)
    with Session.begin() as db:
        lead=db.scalar(select(Lead));lead.pause_reason='dm_clicked'
        jobs={j.message_key:j for j in db.scalars(select(Job))}
        for key in ('2','3','4'):jobs[key].state='skipped';jobs[key].error='dm_clicked'
        jobs['2'].snapshot={'text':'Old version'}
        jobs['2'].due_at=clock+timedelta(hours=1);jobs['2'].attempts=1
        assert restore_dm_second_message(db,lead)==1
        assert jobs['2'].state=='pending' and jobs['2'].snapshot is None
        assert jobs['2'].due_at==clock+timedelta(hours=1) and jobs['2'].attempts==1
        assert jobs['1'].state=='sent' and jobs['3'].state==jobs['4'].state=='skipped'
        assert restore_dm_second_message(db,lead)==0
    bot=FakeBot();run(bot);assert not bot.sent


@pytest.mark.parametrize('state',['sent','sending','uncertain','failed'])
def test_historical_restore_never_retries_attempted_delivery_states(monkeypatch,state):
    ready(monkeypatch)
    with Session.begin() as db:
        lead=db.scalar(select(Lead));lead.pause_reason='dm_clicked'
        job=db.scalar(select(Job).where(Job.message_key=='2'));job.state=state;job.error='dm_clicked'
        assert restore_dm_second_message(db,lead)==0 and job.state==state


def test_dm_between_send_checks_still_allows_second(monkeypatch):
    ready(monkeypatch)
    def clicked(db,job,lead,cfg,include_test=False):
        result=real_snapshot(db,job,lead,cfg,include_test)
        event(db,lead,'dm_clicked')
        return result
    monkeypatch.setattr('bot.worker.snapshot',clicked)
    bot=FakeBot();run(bot)
    assert len(bot.sent)==1
    with Session() as db:
        assert db.scalar(select(Job).where(Job.message_key=='2')).state=='sent'
        assert db.scalar(select(Job).where(Job.message_key=='4')).state=='skipped'


def test_opt_out_between_send_checks_cancels_second(monkeypatch):
    ready(monkeypatch)
    def stopped(db,job,lead,cfg,include_test=False):
        result=real_snapshot(db,job,lead,cfg,include_test)
        lead.stopped=True;pause(db,lead,'stop')
        return result
    monkeypatch.setattr('bot.worker.snapshot',stopped)
    bot=FakeBot();run(bot)
    assert not bot.sent


def test_second_still_respects_quiet_hours_after_dm(monkeypatch):
    ready(monkeypatch)
    late=datetime(2026,12,5,19)  # 22:00 Moscow
    monkeypatch.setattr('bot.worker.now',lambda:late)
    with Session.begin() as db:event(db,db.scalar(select(Lead)),'dm_clicked')
    bot=FakeBot();run(bot);assert not bot.sent
    with Session() as db:
        assert db.scalar(select(Job).where(Job.message_key=='2')).due_at==datetime(2026,12,6,6)


def test_admin_resume_after_dm_and_sent_table_never_revives_fourth(monkeypatch):
    clock=ready(monkeypatch)
    with Session.begin() as db:
        lead=db.scalar(select(Lead));event(db,lead,'dm_clicked')
        second=db.scalar(select(Job).where(Job.message_key=='2'));second.state='sent';second.sent_at=clock
        assert resume_remaining_campaign(db,lead,['dm_clicked','admin'])==0
        assert lead.pause_reason=='dm_clicked'
        assert db.scalar(select(Job).where(Job.message_key=='4')).state=='skipped'


def test_user_opt_in_after_dm_during_stop_restores_only_second(monkeypatch):
    ready(monkeypatch)
    with Session.begin() as db:
        handle_update(db,update('/stop',2))
        event(db,db.scalar(select(Lead)),'dm_clicked')
        assert db.scalar(select(Lead)).stopped
        handle_update(db,update('/resume',3))
        lead=db.scalar(select(Lead));assert lead.pause_reason=='dm_clicked' and not lead.stopped
        for job in db.scalars(select(Job).where(Job.message_key.in_(['2','3','4']))):
            assert job.state==('pending' if job.message_key=='2' else 'skipped')


def test_explicit_admin_resume_preserves_handoff_after_manual_pause(monkeypatch):
    ready(monkeypatch)
    with Session.begin() as db:
        lead=db.scalar(select(Lead));pause(db,lead,'admin');event(db,lead,'dm_clicked')
        assert lead.pause_reason=='admin'
        resume_remaining_campaign(db,lead,['admin','dm_clicked'])
        assert lead.pause_reason=='dm_clicked'
        assert db.scalar(select(Job).where(Job.message_key=='2')).state=='pending'
        assert db.scalar(select(Job).where(Job.message_key=='4')).state=='skipped'
