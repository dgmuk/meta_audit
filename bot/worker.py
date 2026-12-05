"""One durable worker. Row locks serialize sends with stop/pause operations."""
import asyncio
import re
from html import escape
from datetime import timedelta
from pathlib import Path
from sqlalchemy import select, update, case, or_
from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile, WebAppInfo
from aiogram.exceptions import TelegramRetryAfter, TelegramForbiddenError, TelegramBadRequest, TelegramNetworkError
from . import config
from .db import Session, Job, Lead, AuditReport, Setting, Conversation, now
from .service import settings, allowed, link, slot, pause, event, stop_event
from .runtime import mode,can_send

def telegram_bot():
    return Bot(config.BOT_TOKEN,session=AiohttpSession(timeout=10 if config.SERVERLESS_MODE else 60))

def campaign_enabled(cfg,key,delivery_mode=None):
    delivery_mode=delivery_mode or config.SEND_MODE
    if delivery_mode=='live' and key=='1':return True
    if delivery_mode=='test' and config.TEST_WELCOME_ONLY:
        return key=='1'
    return cfg['enabled']

def snapshot(db, job, lead, cfg, include_test=False):
    if job.snapshot: return job.snapshot
    step = cfg['messages'][job.message_key]
    key = job.message_key
    text = step['text']; target = {'1':'lesson','2':'channel','3':'audit','4':'result'}[key]
    label = step['button']; formatting = {}
    if key == '2' and cfg['resource_post_enabled']:
        # Only the approved table variant supports **bold**. Escape all other
        # markup so edited copy remains literal and other messages stay unchanged.
        text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', escape(step['alternative']))
        target='resource'; label='Забрать таблицу'; formatting={'parse_mode':'HTML'}
    buttons = [[label,link(db,lead,target,key)]]
    report_query=select(AuditReport).where(AuditReport.lead_id==lead.id)
    if not include_test:report_query=report_query.where(AuditReport.is_test.is_(False))
    if key=='4':
        report=db.scalar(report_query.order_by(AuditReport.created_at.desc()).limit(1))
        if report and report.verified_user_id==lead.telegram_user_id and lead.telegram_user_id:
            buttons=[[label,'webapp:'+config.BASE_URL+'/result']]
        elif not report:
            text = step['alternative']; buttons = [['Открыть аудит',link(db,lead,'audit',key)],['Написать Дмитрию',link(db,lead,'dm',key)]]
    return {'text':text,'buttons':buttons,'image':step['image'],**formatting}

async def deliver(bot, db, lead, snap, chat_id=None):
    if snap.get('callback_id'):
        from types import SimpleNamespace
        await bot.answer_callback_query(snap['callback_id'],text=snap['text'])
        return SimpleNamespace(message_id=None)
    markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t,callback_data=u[9:]) if u.startswith('callback:') else InlineKeyboardButton(text=t,web_app=WebAppInfo(url=u[7:])) if u.startswith('webapp:') else InlineKeyboardButton(text=t,url=u)] for t,u in snap.get('buttons',[])]) if snap.get('buttons') else None
    dest = chat_id or lead.chat_id
    image = snap.get('image')
    formatting = {'parse_mode':snap['parse_mode']} if snap.get('parse_mode') else {}
    if image:
        cache = db.get(Setting,'photo:'+image)
        file = config.ROOT/'bot/spec/assets'/image
        if cache or file.is_file():
            try:
                result = await bot.send_photo(dest,photo=cache.value['file_id'] if cache else FSInputFile(file),caption=snap['text'],reply_markup=markup,**formatting)
                if not cache: db.add(Setting(id='photo:'+image,value={'file_id':result.photo[-1].file_id}))
                return result
            except TelegramBadRequest:
                if cache: db.delete(cache)
                # Definitive rejection is safe to fall back. Never retry a timeout.
    return await bot.send_message(dest,snap['text'],reply_markup=markup,**formatting)

async def tick(bot, only_lead_id=None,session_factory=None):
    factory=session_factory or Session
    # A worker crash after Telegram accepted a request is ambiguous: no blind resend.
    with factory.begin() as db:
        db.execute(update(Job).where(Job.state=='sending',Job.locked_at < now()-timedelta(minutes=5)).values(state='uncertain',error='worker_interrupted'))
    with factory.begin() as db:
        cfg = settings(db)
        delivery_mode=mode(db)
        query=select(Job.id,Job.lead_id).where(Job.state=='pending',Job.due_at<=now())
        # A paused welcome-only campaign must not occupy the first queue slot
        # ahead of acknowledgements for /stop, /resume or material commands.
        if delivery_mode=='test' and config.TEST_WELCOME_ONLY:
            query=query.where(Job.message_key.not_in(['2','3','4']))
        elif not cfg['enabled']:
            query=query.where(Job.message_key.not_in(['2','3','4'] if delivery_mode=='live' else ['1','2','3','4']))
        if delivery_mode=='test':
            allowed_leads=select(Lead.id).where(Lead.chat_id.in_(config.TEST_CHAT_IDS))
            query=query.where(or_(Job.lead_id.in_(allowed_leads),Job.message_key=='notify'))
        if only_lead_id: query=query.where(Job.lead_id==only_lead_id)
        candidate = db.execute(query.order_by(case((Job.message_key=='1',0),(Job.enrollment_id.is_(None),1),else_=2),Job.due_at,Job.id).limit(1)).first()
        if not candidate: return False
        # Lock the lead before its jobs, just like pause/stop/admin operations.
        lead = db.scalar(select(Lead).where(Lead.id==candidate.lead_id).with_for_update())
        if not lead: return False
        job = db.scalar(select(Job).where(Job.id==candidate.id,Job.state=='pending').with_for_update(skip_locked=True))
        if not job: return False
        campaign = job.message_key in ('1','2','3','4')
        dest = config.ADMIN_CHAT_ID if job.message_key=='notify' else lead.chat_id
        if not can_send(dest,delivery_mode) or (delivery_mode=='live' and not cfg['test_accounts_verified']):
            job.due_at = now()+timedelta(minutes=1); return False
        if campaign:
            if not allowed(lead,job.message_key): job.state='skipped'; job.error=lead.pause_reason or 'stopped'; return True
            if not campaign_enabled(cfg,job.message_key,delivery_mode):
                job.due_at=now()+timedelta(minutes=1); return False
            if not cfg['messages'][job.message_key]['enabled']:
                job.state='skipped'; job.error='step_disabled'; return True
            if job.message_key=='3' and lead.audit_completed: job.state='skipped'; return True
            if job.message_key!='1':
                earlier = db.scalar(select(Job).where(Job.enrollment_id==job.enrollment_id,Job.message_key.in_(['1','2','3','4']),Job.message_key<job.message_key,Job.state.in_(['pending','sending','uncertain'])).limit(1))
                if earlier: job.due_at=max(now()+timedelta(minutes=1),earlier.due_at); return True
                last = db.scalar(select(Job.sent_at).where(Job.lead_id==lead.id,Job.message_key.in_(['2','3','4']),Job.state=='sent').order_by(Job.sent_at.desc()).limit(1))
                due = slot(max(job.due_at,now()),last,cfg)
                if due>now()+timedelta(seconds=1): job.due_at=due; return True
        elif job.message_key in ('reply','preview') and (lead.stopped or lead.blocked):
            job.state='skipped'; job.error='messages_disabled'; return True
        elif job.message_key=='direct' and lead.blocked:
            job.state='skipped'; return True
        job.snapshot = snapshot(db,job,lead,cfg); job.state='sending'; job.locked_at=now(); job.attempts+=1
        job_id=job.id
        # Commit the send intent while retaining the lead lock in the sending transaction below.
    with factory.begin() as db:
        lookup=db.get(Job,job_id)
        if not lookup: return True
        lead=db.scalar(select(Lead).where(Lead.id==lookup.lead_id).with_for_update())
        if not lead: return True
        job=db.scalar(select(Job).where(Job.id==job_id).with_for_update().execution_options(populate_existing=True))
        if not job or job.state!='sending': return True
        current=settings(db)
        delivery_mode=mode(db)
        if not can_send(dest,delivery_mode) or (delivery_mode=='live' and not current['test_accounts_verified']) or (campaign and not campaign_enabled(current,job.message_key,delivery_mode)):
            job.state='pending';job.due_at=now()+timedelta(minutes=1);return False
        if campaign and not allowed(lead,job.message_key): job.state='skipped'; job.error=lead.pause_reason or 'stopped'; return True
        if job.message_key in ('reply','preview') and (lead.stopped or lead.blocked): job.state='skipped'; return True
        try:
            result=await deliver(bot,db,lead,job.snapshot,dest)
            job.state='sent'; job.sent_at=now(); job.message_id=result.message_id
            if job.snapshot.get('conversation_id'):
                conversation=db.get(Conversation,job.snapshot['conversation_id'])
                if conversation:conversation.direction='out_sent'
            if campaign: event(db,lead,'message_sent',{'message_key':job.message_key})
        except TelegramRetryAfter as exc:
            job.state='pending'; job.due_at=now()+timedelta(seconds=exc.retry_after+1); job.error='429'
        except TelegramForbiddenError as exc:
            if not lead.blocked:
                stop_event(db,lead,'bot_blocked' if 'bot was blocked by the user' in exc.message.lower() else 'bot_unavailable')
            job.state='failed'; job.error='blocked'; lead.blocked=True; pause(db,lead,'blocked')
        except TelegramBadRequest:
            job.state='failed'; job.error='telegram_rejected'
        except (TelegramNetworkError, TimeoutError, OSError):
            job.state='uncertain'; job.error='network_uncertain'
        if job.snapshot.get('conversation_id') and job.state in ('failed','uncertain','skipped'):
            conversation=db.get(Conversation,job.snapshot['conversation_id'])
            if conversation:conversation.direction='out_'+job.state
    return True

async def dispatch_immediate(lead_id):
    """Complete bounded delivery before returning a serverless webhook response."""
    if not config.SERVERLESS_MODE or not config.BOT_TOKEN or config.SEND_MODE=='disabled': return
    async with telegram_bot() as bot:
        for _ in range(3):
            if not await tick(bot,only_lead_id=lead_id): break

async def main():
    if not config.BOT_TOKEN: raise SystemExit('Set BOT_TOKEN before starting worker')
    async with Bot(config.BOT_TOKEN) as bot:
        while True:
            await tick(bot)
            await asyncio.sleep(1)  # Polling only; all delayed work lives in PostgreSQL.

if __name__=='__main__': asyncio.run(main())
