"""Admin-only operational checks and explicit, owner-only test previews."""
from types import SimpleNamespace
from sqlalchemy import select
from . import config
from .db import Lead,Job,Link,Setting,AuditReport,Event,now
from .service import settings,enqueue,event
from .worker import snapshot

def launch_checks(db):
    from .safety import configured,latest
    backup=latest() if configured() else None
    review=db.get(Setting,'launch_review')
    flags=review.value if review else {}
    flags=dict(flags)
    test_sends=list(db.scalars(select(Job).where(Job.message_key=='preview',Job.state=='sent')))
    flags['messages_verified']=all(any((j.snapshot or {}).get('text','').startswith('ТЕСТОВОЕ СООБЩЕНИЕ '+key+'\n') and j.message_id for j in test_sends) for key in ('2','3','4'))
    flags['report_verified']=bool(db.scalar(select(AuditReport.id).where(AuditReport.is_test.is_(True)).limit(1)))
    cfg=settings(db)
    checks=[('Подключение Telegram',bool(config.BOT_TOKEN and config.WEBHOOK_SECRET)),
            ('Канал и адрес тренера',bool(cfg['channel_url'] and cfg['trainer_url'])),
            ('Страница обработки данных',bool(cfg['privacy_url'])),
            ('Независимые зашифрованные копии',bool(backup and (now()-backup['created_at']).total_seconds()<129600)),
            ('Проверка восстановления копии',bool(flags.get('restore_verified'))),
            ('Передача тестового отчёта',bool(flags.get('report_verified'))),
            ('Отправка тестов сообщений 2–4',bool(flags.get('messages_verified'))),
            ('Очередь проверена на PostgreSQL',bool(flags.get('queue_verified'))),
            ('Результат открыт из настоящего Telegram',bool(db.scalar(select(Event.id).join(Lead,Lead.id==Event.lead_id).where(Lead.telegram_user_id.in_(config.TEST_CHAT_IDS),Event.kind=='test_result_opened',Event.details['telegram_session'].as_boolean().is_(True)).limit(1)))),
            ('Текст обработки данных подтверждён',bool(flags.get('privacy_approved'))),
            ('Текст о канале подтверждён',bool(flags.get('channel_approved')))]
    return checks,flags,backup

def preview(db,key):
    if config.SEND_MODE!='test' or key not in ('2','3','4'):raise ValueError('Тест доступен только в режиме test')
    # Pin previews to the existing owner profile, never a username supplied by a form.
    lead=db.scalar(select(Lead).where(Lead.telegram_user_id.in_(config.TEST_CHAT_IDS),Lead.chat_id==config.ADMIN_CHAT_ID).with_for_update())
    if not lead or lead.stopped or lead.blocked:raise ValueError('Тестовый аккаунт не готов: проверь запуск, /stop и блокировку')
    cfg=settings(db)
    item=SimpleNamespace(message_key=key,snapshot=None)
    content=snapshot(db,item,lead,cfg,include_test=True)
    for row in list(db.new):
        if isinstance(row,Link) and row.lead_id==lead.id:row.message_key='test:'+key
    content['text']='ТЕСТОВОЕ СООБЩЕНИЕ '+key+'\n\n'+content['text']
    content['buttons']=[[title,url+'?test=1' if url.startswith('webapp:') else url] for title,url in content['buttons']]
    enqueue(db,lead,'preview',content)
    event(db,lead,'test_preview_queued',{'message_key':key})
    return lead.id
