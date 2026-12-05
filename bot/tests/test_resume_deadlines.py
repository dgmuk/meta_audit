from datetime import datetime,timedelta
from sqlalchemy import select
from bot.db import Session,Lead,Job,Enrollment
from bot.service import handle_update,restore_campaign_jobs,pause,settings
from bot.tests.test_chain import database,start,update

def test_user_resume_does_not_accelerate_24_and_48_hour_steps(monkeypatch):
    start();first=datetime(2026,12,4,8)
    monkeypatch.setattr('bot.service.now',lambda:first+timedelta(minutes=10))
    with Session.begin() as db:
        enrollment=db.scalar(select(Enrollment));enrollment.created_at=first
        for job in db.scalars(select(Job)):job.due_at=first
        handle_update(db,update('/stop',2));handle_update(db,update('/resume',3))
        for job in db.scalars(select(Job).where(Job.enrollment_id.is_not(None))):
            assert job.due_at==max(first+timedelta(minutes=10),first+timedelta(hours=settings(db)['messages'][job.message_key]['delay_hours']))

def test_admin_resume_preserves_sent_and_failed_states_and_existing_backoff(monkeypatch):
    start();first=datetime(2026,12,4,8);later=first+timedelta(hours=5)
    monkeypatch.setattr('bot.service.now',lambda:later)
    with Session.begin() as db:
        db.scalar(select(Enrollment)).created_at=first
        lead=db.scalar(select(Lead));pause(db,lead,'dm_clicked')
        jobs={j.message_key:j for j in db.scalars(select(Job))}
        jobs['1'].state='sent';jobs['1'].sent_at=first
        jobs['2'].due_at=later+timedelta(hours=1)
        jobs['3'].due_at=first
        jobs['4'].state='uncertain'
        restore_campaign_jobs(db,lead,['dm_clicked'])
        assert jobs['1'].state=='sent' and jobs['4'].state=='uncertain'
        assert jobs['2'].due_at==later+timedelta(hours=1)
        assert jobs['3'].due_at==first+timedelta(hours=24)

def test_start_never_undoes_dm_pause_or_block_cancellation():
    start()
    with Session.begin() as db:
        lead=db.scalar(select(Lead));pause(db,lead,'dm_clicked')
        handle_update(db,update('/start',2))
        assert lead.pause_reason=='dm_clicked'
        for job in db.scalars(select(Job).where(Job.enrollment_id.is_not(None))):
            assert job.state==('pending' if job.message_key=='2' else 'skipped')
