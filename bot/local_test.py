"""Owner-only first-message smoke test, without a public server or live campaign.

Runs against a separate SQLite DB. Website buttons use the existing public static
pages: server-side attribution and report transfer are NOT tested in this mode.
The production settings in .env remain disabled.
"""
import asyncio
import json
import os
from pathlib import Path
from .local_env import load_local_env, ROOT

STATE_FILE = ROOT / 'bot/.local-test-state.json'
EXPECTED_USERNAME = 'Dgmukhin'

def eligible(message, pinned_id):
    if message.get('chat', {}).get('type') != 'private':
        return False
    user = message.get('from', {})
    if pinned_id:
        return user.get('id') == pinned_id
    return (user.get('username', '').lower() == EXPECTED_USERNAME.lower()
            and message.get('text', '').split(' ', 1)[0] == '/start')

def write_state(state):
    temporary = STATE_FILE.with_suffix('.tmp')
    temporary.write_text(json.dumps(state), encoding='utf-8')
    temporary.replace(STATE_FILE)

def public_snapshot(db, snap):
    from .db import Link
    from .service import digest, settings
    from urllib.parse import urlparse
    cfg = settings(db)
    result = dict(snap)
    buttons = []
    for title, url in snap.get('buttons', []):
        parsed = urlparse(url)
        if parsed.path.startswith('/go/') and parsed.hostname == '127.0.0.1':
            attribution = db.get(Link, digest(parsed.path.rsplit('/', 1)[-1]))
            if not attribution:
                raise ValueError('Unknown local test link')
            target = attribution.target
            url = {'lesson':'https://dgmuk.github.io/meta_audit/',
                   'audit':'https://dgmuk.github.io/meta_audit/audit/',
                   'result':'https://dgmuk.github.io/meta_audit/audit/',
                   'dm':cfg['trainer_url'], 'channel':cfg['channel_url'],
                   'resource':cfg['channel_url']}[target]
        buttons.append([title, url])
    result['buttons'] = buttons
    return result

async def run():
    load_local_env()
    # Explicitly isolate the smoke test from every deployment configuration.
    os.environ['SEND_MODE'] = 'test'
    os.environ['DATABASE_URL'] = 'sqlite:///' + (ROOT/'bot/local-test.db').as_posix()
    os.environ['BASE_URL'] = 'http://127.0.0.1:8010'
    os.environ['TEST_CHAT_IDS'] = ''
    os.environ['ADMIN_CHAT_ID'] = '0'
    from aiogram import Bot
    from .local_transport import LocalSession
    from aiogram.methods import GetUpdates
    from aiogram.exceptions import TelegramNetworkError, TelegramConflictError
    from aiogram.types import BotCommand
    from sqlalchemy import select
    from . import config
    from .db import Base, engine, Session, Lead, Job, Setting
    from .service import settings, handle_update
    from .worker import snapshot, tick

    state = json.loads(STATE_FILE.read_text(encoding='utf-8')) if STATE_FILE.is_file() else {}
    pinned = state.get('owner_id')
    config.TEST_CHAT_IDS = {pinned} if pinned else set()
    Base.metadata.create_all(engine)
    with Session.begin() as db:
        cfg = dict(settings(db))
        cfg['enabled'] = True
        cfg['resource_post_enabled'] = False
        cfg['messages'] = {k:dict(v, enabled=k=='1') for k,v in cfg['messages'].items()}
        db.get(Setting, 'campaign').value = cfg

    async with Bot(config.BOT_TOKEN,session=LocalSession()) as bot:
        me = await bot.get_me()
        if (me.username or '').lower() != 'metasystemtrainingbot':
            print('Остановлено: токен принадлежит другому боту.', flush=True)
            return
        info = await bot.get_webhook_info()
        if info.url:
            print('Остановлено: у бота уже есть серверное подключение. Оно не изменено.', flush=True)
            return
        await bot.set_my_commands([BotCommand(command=k,description=v) for k,v in [
            ('start','Получить урок'),('lesson','Открыть урок'),('audit','Пройти аудит'),
            ('channel','Канал Дмитрия'),('stop','Отключить напоминания'),
            ('resume','Включить напоминания'),('help','Помощь')]])
        print('Тест запущен. Ожидается /start от @Dgmukhin. Другим аккаунтам бот не отвечает.', flush=True)

        async def sender():
            while True:
                if config.TEST_CHAT_IDS:
                    with Session.begin() as db:
                        cfg = settings(db)
                        for job in db.scalars(select(Job).where(Job.state=='pending')):
                            if job.message_key in ('2','3','4'):
                                continue
                            lead = db.get(Lead, job.lead_id)
                            if lead and lead.chat_id in config.TEST_CHAT_IDS:
                                job.snapshot = public_snapshot(db, snapshot(db,job,lead,cfg))
                    if await tick(bot):
                        with Session() as db:
                            last = db.scalar(select(Job).where(Job.state=='sent').order_by(Job.sent_at.desc()).limit(1))
                            if last and last.id != state.get('last_sent_id'):
                                state['last_sent_id'] = last.id; write_state(state)
                                print('Telegram подтвердил отправку тестовому аккаунту. Шаг: '+last.message_key, flush=True)
                await asyncio.sleep(1)

        async def receiver():
            nonlocal pinned
            while True:
                try:
                    updates = await bot(GetUpdates(offset=state.get('offset',0),timeout=20,
                                                   allowed_updates=['message','callback_query','my_chat_member']),request_timeout=30)
                except TelegramNetworkError:
                    print('Временная ошибка соединения с Telegram. Повтор подключения.', flush=True)
                    await asyncio.sleep(5)
                    continue
                except TelegramConflictError:
                    raise RuntimeError('Another bot process is polling') from None
                for item in updates:
                    # Service accepts the Telegram wire format: Message.from_user
                    # must serialize as "from", including inside callback queries.
                    data = item.model_dump(exclude_none=True,by_alias=True)
                    msg = data.get('message')
                    callback = data.get('callback_query')
                    member = data.get('my_chat_member')
                    accepted = eligible(msg,pinned) if msg else bool(callback and pinned and callback['from']['id']==pinned)
                    if member and pinned and member.get('chat',{}).get('id')==pinned: accepted=True
                    if accepted:
                        if not pinned:
                            pinned = msg['from']['id']
                            state['owner_id'] = pinned
                            config.TEST_CHAT_IDS = {pinned}
                        with Session.begin() as db:
                            handle_update(db,data)
                        print('Получено действие тестового аккаунта.', flush=True)
                    state['offset'] = item.update_id + 1
                    write_state(state)

        await asyncio.gather(receiver(),sender())

def main():
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print('Тест остановлен.')
    except Exception as exc:
        print('Тест остановлен. Тип ошибки: '+type(exc).__name__+'. Секреты и детали запроса не выведены.', flush=True)
        raise SystemExit(1) from None

if __name__ == '__main__':
    main()
