import asyncio
from copy import deepcopy
from datetime import datetime, timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import select

from bot.app import app
from bot.db import Session, Job, Lead, Link, Setting
from bot.resource_offer import activate, revised_settings
from bot.service import settings
from bot.worker import deliver, snapshot
from bot.tests.test_chain import database, start, FakeBot, run, update

TEXT = (
    'После урока можно сразу попробовать вести записи своих тренировок. Для этого я выложил в канале бесплатную таблицу.\n\n'
    'Внутри есть **пустой дневник, заполненные примеры и короткая памятка**. Показываю, как сравнивать вес, повторы и запас, '
    'чтобы замечать изменения, даже когда на штанге всё те же килограммы.\n\n'
    'Забирай и попробуй записать одно упражнение на двух ближайших тренировках.\n\n'
    'А если такие разборы тебе полезны, подписывайся на канал. Там показываю технику упражнений и разбираю, как применять всё это в своих тренировках.'
)


def test_exact_copy_formatting_and_tracked_post_button():
    start()
    with Session.begin() as db:
        cfg = revised_settings(settings(db))
        assert cfg['messages']['2']['alternative'] == TEXT
        db.get(Setting, 'campaign').value = cfg
        lead = db.scalar(select(Lead))
        snap = snapshot(db, SimpleNamespace(message_key='2', snapshot=None), lead, cfg)
        assert snap['text'] == TEXT.replace('**пустой дневник, заполненные примеры и короткая памятка**',
                                           '<b>пустой дневник, заполненные примеры и короткая памятка</b>')
        assert snap['parse_mode'] == 'HTML' and snap['image'] == ''
        assert snap['buttons'][0][0] == 'Забрать таблицу'
        url = snap['buttons'][0][1]
        tracked = next(row for row in db.new if isinstance(row, Link))
        assert tracked.target == 'resource' and tracked.message_key == '2'
        bot = FakeBot()
        asyncio.run(deliver(bot, db, lead, snap))
        assert bot.sent[0][2]['parse_mode'] == 'HTML'
    with TestClient(app) as client:
        response = client.get(url, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers['location'] == 'https://t.me/BodyBal/161'


def test_revision_preserves_sent_history_deadlines_and_other_messages():
    start()
    with Session.begin() as db:
        before = deepcopy(settings(db))
        jobs = list(db.scalars(select(Job).order_by(Job.message_key)))
        first, second = jobs[:2]
        first.state = 'sent'; first.snapshot = {'text': 'Original first'}
        second.snapshot = {'text': 'Cached old second'}
        second.error = '429'; second.attempts = 2
        preserved = {j.id: (j.state, j.due_at, j.error, j.attempts) for j in jobs}
        assert activate(db) == 1
        after = settings(db)
        for key in ('1', '3', '4'):
            assert before['messages'][key] == after['messages'][key]
        for key in ('window_start', 'window_end', 'gap_hours', 'enabled', 'test_accounts_verified'):
            assert before[key] == after[key]
        assert before['messages']['2']['delay_hours'] == after['messages']['2']['delay_hours']
        assert second.snapshot is None and first.snapshot == {'text': 'Original first'}
        assert preserved == {j.id: (j.state, j.due_at, j.error, j.attempts) for j in jobs}
        second.state = 'sent'; second.snapshot = {'text': 'Old second already delivered'}
        assert activate(db) == 0
        assert second.snapshot == {'text': 'Old second already delivered'}


def test_new_version_only_for_pending_sends_and_never_resends_sent_second(monkeypatch):
    start()
    clock = datetime(2026, 12, 5, 10)
    monkeypatch.setattr('bot.worker.now', lambda: clock)
    with Session.begin() as db:
        jobs = list(db.scalars(select(Job)))
        for job in jobs:
            if job.message_key == '1':
                job.state = 'sent'; job.sent_at = clock - timedelta(hours=4)
            elif job.message_key == '2':
                job.due_at = clock; job.snapshot = {'text': 'Old snapshot'}
            else:
                job.due_at = clock + timedelta(days=2)
        activate(db)
    bot = FakeBot(); run(bot); run(bot)
    assert len(bot.sent) == 1 and 'После урока можно сразу' in bot.sent[0][1]
    with Session.begin() as db:
        second = db.scalar(select(Job).where(Job.message_key == '2'))
        sent_snapshot = deepcopy(second.snapshot)
        from bot.service import handle_update
        handle_update(db, update('/start', 2))
        assert second.state == 'sent' and second.snapshot == sent_snapshot
        assert len(list(db.scalars(select(Job).where(Job.message_key == '2')))) == 1


def test_markup_escapes_edits_and_is_scoped_to_table_offer():
    start()
    with Session.begin() as db:
        lead = db.scalar(select(Lead))
        before = deepcopy(settings(db)); after = revised_settings(before)
        for key in ('1', '3', '4'):
            item = SimpleNamespace(message_key=key, snapshot=None)
            old = snapshot(db, item, lead, before); new = snapshot(db, item, lead, after)
            assert old['text'] == new['text'] and 'parse_mode' not in new
        after['messages']['2']['alternative'] = '**Сравнение**: <5 & >2'
        snap = snapshot(db, SimpleNamespace(message_key='2', snapshot=None), lead, after)
        assert snap['text'] == '<b>Сравнение</b>: &lt;5 &amp; &gt;2'
