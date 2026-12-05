import hashlib
import secrets
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select, update
from .db import Lead, Link, Event, Job, Setting, Enrollment, Conversation, Update, now
from .seed_messages import defaults
from .config import BASE_URL, STOP_STATUSES, SERVERLESS_MODE

def digest(value): return hashlib.sha256(value.encode()).hexdigest()

def source_for(cfg,tag):
    if not isinstance(tag,str) or len(tag)>64:return 'unknown'
    if tag in cfg['sources']:return cfg['sources'][tag]
    if tag.endswith('_page') and tag[:-5] in cfg['sources']:return tag
    return 'unknown'

def settings(db):
    row = db.get(Setting, 'campaign')
    if not row:
        row = Setting(id='campaign', value=defaults()); db.add(row); db.flush()
    return row.value

def event(db, lead, kind, details=None):
    lead.last_at = now()
    db.add(Event(lead_id=lead.id, kind=kind,details=details))
    if kind == 'audit_completed': lead.audit_completed = True
    if kind == 'dm_clicked':
        pause(db, lead, 'dm_clicked')
        restore_dm_second_message(db, lead)

def pause(db, lead, reason):
    # A click must never override an explicit opt-out, manual pause or reply.
    if reason != 'dm_clicked' or not lead.pause_reason:
        lead.pause_reason = reason
    keys = ['1','3','4'] if lead.pause_reason == reason == 'dm_clicked' else ['1','2','3','4']
    db.execute(update(Job).where(Job.lead_id == lead.id, Job.state == 'pending', Job.message_key.in_(keys)).values(state='skipped', error=lead.pause_reason))

def allowed(lead, message_key=None):
    if lead.stopped or lead.blocked or lead.status in STOP_STATUSES:
        return False
    return not lead.pause_reason or (lead.pause_reason == 'dm_clicked' and message_key == '2')

def last_sent_step(db,lead):
    return db.scalar(select(Job.message_key).where(Job.lead_id==lead.id,Job.message_key.in_(['1','2','3','4']),Job.state=='sent').order_by(Job.sent_at.desc()).limit(1)) or '0'

def stop_event(db,lead,kind):
    event(db,lead,kind,{'after_step':last_sent_step(db,lead)})

def link(db, lead, target, message_key=None):
    token = secrets.token_urlsafe(32)
    db.add(Link(id=digest(token), lead_id=lead.id, target=target,message_key=message_key, expires_at=now()+timedelta(days=30)))
    # URL fragments stay out of Vercel access logs; exchange through a POST body.
    return BASE_URL + '/go/' + ('#' if SERVERLESS_MODE else '') + token

def enqueue(db, lead, key, snapshot=None, enrollment=None, due=None):
    job=Job(lead_id=lead.id,message_key=key,snapshot=snapshot,enrollment_id=enrollment,due_at=due or now())
    db.add(job)
    return job

def direct(db, lead, text, buttons=None):
    enqueue(db, lead, 'direct', {'text':text, 'buttons':buttons or [], 'image':''})

def slot(due, last, cfg):
    if last: due = max(due, last+timedelta(hours=cfg['gap_hours']))
    local = due.replace(tzinfo=timezone.utc).astimezone(ZoneInfo('Europe/Moscow'))
    if local.hour >= cfg['window_end']:
        local = (local+timedelta(days=1)).replace(hour=cfg['window_start'],minute=0,second=0,microsecond=0)
    elif local.hour < cfg['window_start']:
        local = local.replace(hour=cfg['window_start'],minute=0,second=0,microsecond=0)
    return local.astimezone(timezone.utc).replace(tzinfo=None)

def handle_update(db, payload):
    if db.get(Update, payload['update_id']): return
    db.add(Update(id=payload['update_id'])); db.flush()
    callback=payload.get('callback_query')
    if callback:
        lead=db.scalar(select(Lead).where(Lead.telegram_user_id==callback['from']['id']).with_for_update())
        if lead and callback.get('data')=='resume':
            resume(db,lead)
            enqueue(db,lead,'callback',{'callback_id':callback['id'],'text':'Напоминания включены'})
        return
    member = payload.get('my_chat_member')
    if member:
        lead = db.scalar(select(Lead).where(Lead.chat_id == member['chat']['id']).with_for_update())
        if lead:
            state=member['new_chat_member']['status']
            if state=='kicked' and member.get('old_chat_member',{}).get('status')!='kicked': stop_event(db,lead,'bot_blocked')
            elif state=='left' and not lead.blocked: stop_event(db,lead,'bot_unavailable')
            elif state=='member' and lead.blocked: event(db,lead,'bot_unblocked')
            lead.blocked = state in ('kicked','left')
            if lead.blocked: pause(db, lead, 'blocked')
        return
    msg = payload.get('message', {})
    if msg.get('chat',{}).get('type') != 'private' or 'from' not in msg: return
    user = msg['from']; text = msg.get('text', '')
    command = text.split(' ',1)[0].split('@',1)[0]
    lead = db.scalar(select(Lead).where(Lead.telegram_user_id == user['id']).with_for_update())
    cfg = settings(db)
    if not lead:
        if command != '/start': return
        tag = text.split(' ',1)[1] if ' ' in text else ''
        lead = Lead(telegram_user_id=user['id'], chat_id=msg['chat']['id'], source=source_for(cfg,tag), path='bot')
        db.add(lead); db.flush()
        enrollment = Enrollment(lead_id=lead.id); db.add(enrollment); db.flush()
        for key, step in cfg['messages'].items():
            enqueue(db, lead, key, enrollment=enrollment.id, due=enrollment.created_at+timedelta(hours=step['delay_hours']))
        event(db,lead,'bot_started')
        first = True
    else: first = False
    lead.name = ' '.join(filter(None,[user.get('first_name'),user.get('last_name')]))[:256]
    lead.username = user.get('username'); lead.language = user.get('language_code'); lead.blocked = False
    if command == '/start':
        if not first:
            direct(db,lead,'Урок и аудит доступны по кнопке ниже.', [['Смотреть урок и пройти аудит',link(db,lead,'lesson')]])
    elif command in ('/lesson','/audit','/channel'):
        target = command[1:]
        direct(db,lead,{'lesson':'Урок и мини-аудит','audit':'Мини-аудит тренировок','channel':'Канал Дмитрия'}[target], [['Открыть',link(db,lead,target)]])
    elif command == '/stop':
        if not lead.stopped: stop_event(db,lead,'reminders_disabled')
        lead.stopped = True; pause(db,lead,'stop')
        direct(db,lead,'Напоминания отключены. Урок и аудит по-прежнему доступны через меню бота', [['Включить напоминания','callback:resume']])
    elif command == '/resume':
        resume(db,lead)
    elif command == '/help':
        direct(db,lead,'/lesson — урок\n/audit — аудит\n/channel — канал\n/stop — отключить напоминания\n/resume — включить напоминания. Можно написать Дмитрию здесь.')
    else:
        db.add(Conversation(lead_id=lead.id,direction='in',text=text[:4096] or '[Сообщение без текста; вложение в Telegram]'))
        pause(db,lead,'user_message'); event(db,lead,'user_message')
        if not lead.ack_at or lead.ack_at < now()-timedelta(hours=24):
            direct(db,lead,'Сообщение получил. Дмитрий увидит его и сможет ответить здесь. Если удобнее общаться напрямую, можешь написать ему в личку', [['Открыть личку',link(db,lead,'dm')]])
            lead.ack_at = now()

def restore_campaign_jobs(db,lead,reasons,message_keys=('1','2','3','4')):
    """Resume unsent jobs without bringing future steps ahead of first-start deadlines."""
    cfg=settings(db);current=now()
    jobs=db.scalars(select(Job).where(Job.lead_id==lead.id,Job.message_key.in_(message_keys),Job.state=='skipped',Job.error.in_(reasons)).with_for_update())
    restored = 0
    for job in jobs:
        enrollment=db.get(Enrollment,job.enrollment_id) if job.enrollment_id else None
        if not enrollment:continue
        original=enrollment.created_at+timedelta(hours=cfg['messages'][job.message_key]['delay_hours'])
        job.due_at=max(current,original,job.due_at)
        job.state='pending';job.error=None;job.snapshot=None
        restored += 1
    return restored

def restore_dm_second_message(db,lead):
    """Restore only a never-sent step 2 cancelled by the old DM-click rule."""
    if lead.pause_reason != 'dm_clicked' or not allowed(lead,'2'):
        return 0
    return restore_campaign_jobs(db,lead,['dm_clicked'],message_keys=('2',))

def resume_remaining_campaign(db,lead,reasons):
    """An explicit resume after a DM handoff can restore only the table step."""
    handed_off = lead.pause_reason == 'dm_clicked' or bool(db.scalar(
        select(Event.id).where(Event.lead_id==lead.id,Event.kind=='dm_clicked').limit(1)))
    lead.pause_reason = None
    if handed_off:
        pause(db,lead,'dm_clicked')
    return restore_campaign_jobs(db,lead,reasons,message_keys=('2',) if handed_off else ('1','2','3','4'))

def resume(db,lead):
    lead.stopped = False
    if lead.pause_reason == 'stop':
        resume_remaining_campaign(db,lead,['stop'])
    event(db,lead,'reminders_enabled')
    direct(db,lead,'Напоминания включены. Уже отправленные сообщения не повторятся.')
