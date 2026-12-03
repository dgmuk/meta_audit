from bot import config
from bot.worker import campaign_enabled

def test_welcome_only_never_enables_other_steps(monkeypatch):
    monkeypatch.setattr(config,'SEND_MODE','test');monkeypatch.setattr(config,'TEST_WELCOME_ONLY',True)
    for enabled in (False,True):
        assert campaign_enabled({'enabled':enabled},'1')
        assert all(not campaign_enabled({'enabled':enabled},key) for key in ('2','3','4'))

def test_welcome_only_does_not_override_live_campaign_switch(monkeypatch):
    monkeypatch.setattr(config,'SEND_MODE','live');monkeypatch.setattr(config,'TEST_WELCOME_ONLY',True)
    assert not campaign_enabled({'enabled':False},'1')

def test_test_mode_never_sends_outside_pinned_allowlist(monkeypatch):
    monkeypatch.setattr(config,'SEND_MODE','test')
    monkeypatch.setattr(config,'BOT_TOKEN','synthetic-test-value')
    monkeypatch.setattr(config,'TEST_CHAT_IDS',{42})
    assert config.can_send(42)
    assert not config.can_send(43)
