from bot import config
from bot.worker import campaign_enabled

def test_welcome_only_never_enables_other_steps(monkeypatch):
    monkeypatch.setattr(config,'SEND_MODE','test');monkeypatch.setattr(config,'TEST_WELCOME_ONLY',True)
    for enabled in (False,True):
        assert campaign_enabled({'enabled':enabled},'1')
        assert all(not campaign_enabled({'enabled':enabled},key) for key in ('2','3','4'))

def test_welcome_only_does_not_override_live_campaign_switch(monkeypatch):
    monkeypatch.setattr(config,'SEND_MODE','live');monkeypatch.setattr(config,'TEST_WELCOME_ONLY',True)
    assert campaign_enabled({'enabled':False},'1')  # Materials remain available without reminders.
    assert not campaign_enabled({'enabled':False},'2')

def test_test_mode_never_sends_outside_pinned_allowlist(monkeypatch):
    monkeypatch.setattr(config,'SEND_MODE','test')
    monkeypatch.setattr(config,'BOT_TOKEN','synthetic-test-value')
    monkeypatch.setattr(config,'TEST_CHAT_IDS',{42})
    assert config.can_send(42)
    assert not config.can_send(43)

def test_paused_reminders_do_not_block_stop_resume_acknowledgements(monkeypatch):
    from bot.tests.test_chain import start,update,FakeBot,run
    from bot.db import Base,engine,Session
    from bot.service import handle_update,settings
    Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
    monkeypatch.setattr(config,'SEND_MODE','test')
    monkeypatch.setattr(config,'TEST_WELCOME_ONLY',True)
    monkeypatch.setattr(config,'TEST_CHAT_IDS',{42})
    monkeypatch.setattr(config,'can_send',lambda chat:bool(chat))
    start();bot=FakeBot();run(bot)
    with Session.begin() as db:handle_update(db,update('/stop',2))
    run(bot)
    assert 'Напоминания отключены.' in bot.sent[-1][1]
    with Session.begin() as db:handle_update(db,update('/resume',3))
    run(bot)
    assert 'Напоминания включены.' in bot.sent[-1][1]
