import asyncio
import getpass
import os
import sys
from argon2 import PasswordHasher
from aiogram import Bot
from aiogram.types import BotCommand
from sqlalchemy import delete, select
from . import config
from .db import Session, Lead, Job, Event, AuditReport, Enrollment, WebSession, Link, Conversation, Note, Deletion, AdminSession, RateLimit, now

def record_deletion(lead_id):
    from .safety import configured,journal
    if configured():return journal(lead_id)
    if config.SERVERLESS_MODE:raise RuntimeError('Independent deletion journal is not configured')
    path=os.getenv('DELETION_JOURNAL',str(config.ROOT/'bot/deletions.log'))
    with open(path,'a',encoding='utf-8') as journal:
        journal.write(lead_id+'\n'); journal.flush(); os.fsync(journal.fileno())

async def telegram_setup():
    if config.SEND_MODE!='test' or not config.TEST_CHAT_IDS or not config.WEBHOOK_SECRET or not config.BASE_URL.startswith('https://'):
        raise SystemExit('Configure HTTPS, WEBHOOK_SECRET, SEND_MODE=test and TEST_CHAT_IDS first')
    async with Bot(config.BOT_TOKEN) as bot:
        me=await bot.get_me()
        if not config.BOT_USERNAME or (me.username or '').lower()!=config.BOT_USERNAME.lstrip('@').lower():
            raise SystemExit('BOT_USERNAME does not match this BOT_TOKEN')
        await bot.set_my_description('Урок Дмитрия Мухина о тренировках, питании и восстановлении. Внутри ссылка на видео и мини-аудит, который поможет понять, что стоит проверить в своём подходе.')
        await bot.set_my_commands([BotCommand(command=k,description=v) for k,v in [('start','Начать'),('lesson','Урок'),('audit','Аудит'),('channel','Канал'),('stop','Отключить напоминания'),('resume','Включить напоминания'),('help','Помощь')]])
        await bot.set_webhook(config.BASE_URL+'/telegram/webhook',secret_token=config.WEBHOOK_SECRET,allowed_updates=['message','my_chat_member','callback_query'],drop_pending_updates=False)

def main():
    command=sys.argv[1] if len(sys.argv)>1 else ''
    if command=='password':
        password=getpass.getpass('Новый пароль CRM: ')
        if len(password)<14: raise SystemExit('Используй минимум 14 символов')
        print(PasswordHasher().hash(password))
    elif command=='telegram-setup': asyncio.run(telegram_setup())
    elif command=='backup':
        from .safety import create_backup
        create_backup();print('Encrypted backup created.')
    elif command=='verify-backup':
        from .safety import verify_restore
        result=verify_restore();print('Isolated restore verified:',result['verified'])
    elif command=='export-deletions':
        path=os.getenv('DELETION_JOURNAL',str(config.ROOT/'bot/deletions.log'))
        journal=set(open(path,encoding='utf-8').read().splitlines()) if os.path.exists(path) else set()
        with Session() as db:
            journal.update(row.id for row in db.scalars(select(Deletion)))
        for lead_id in sorted(journal): print(lead_id)
    elif command=='export-deletions-journal':
        path=os.getenv('DELETION_JOURNAL',str(config.ROOT/'bot/deletions.log'))
        if os.path.exists(path):
            with open(path,encoding='utf-8') as journal: print(journal.read(),end='')
    elif command=='apply-deletions':
        with Session.begin() as db:
            for line in sys.stdin:
                lead_id=line.strip()
                for cls in (Job,Link,WebSession,Event,AuditReport,Conversation,Note,Enrollment): db.execute(delete(cls).where(cls.lead_id==lead_id))
                db.execute(delete(Lead).where(Lead.id==lead_id))
                if lead_id and not db.get(Deletion,lead_id): db.add(Deletion(id=lead_id))
            db.execute(delete(AdminSession)); db.execute(delete(WebSession)); db.execute(delete(Link))
            for job in db.scalars(select(Job).where(Job.state.in_(['pending','sending']))):
                job.state='uncertain';job.error='restored_backup'
            from .service import settings
            from .db import Setting
            cfg=dict(settings(db));cfg['enabled']=False;cfg['test_accounts_verified']=False;db.get(Setting,'campaign').value=cfg
            row=db.get(Setting,'runtime')
            if row:row.value={'live_enabled':False}
            row=db.get(Setting,'launch_review')
            if row:row.value={}
    elif command=='cleanup':
        with Session.begin() as db:
            for cls in (WebSession,Link,AdminSession,RateLimit): db.execute(delete(cls).where(cls.expires_at<now()))
    else: raise SystemExit('password | telegram-setup | export-deletions | export-deletions-journal | apply-deletions | cleanup')

if __name__=='__main__': main()
