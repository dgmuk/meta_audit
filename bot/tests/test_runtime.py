from bot import config
from bot.config import can_send as configured_can_send
from bot.runtime import mode,can_send
from bot.db import Session,Setting
from bot.tests.test_chain import database

def test_admin_runtime_switch_is_explicit_and_disabled_environment_is_authoritative(monkeypatch):
    monkeypatch.setattr(config,'SEND_MODE','test')
    monkeypatch.setattr(config,'BOT_TOKEN','test-placeholder')
    monkeypatch.setattr(config,'TEST_CHAT_IDS',{42})
    monkeypatch.setattr(config,'can_send',configured_can_send)
    with Session.begin() as db:
        assert mode(db)=='test' and not can_send(43,mode(db))
        row=Setting(id='runtime',value={'live_enabled':True});db.add(row);db.flush()
        assert mode(db)=='live' and can_send(43,mode(db))
        row.value={'live_enabled':False};db.flush()
        assert mode(db)=='test' and not can_send(43,mode(db))
        monkeypatch.setattr(config,'SEND_MODE','disabled')
        row.value={'live_enabled':True};db.flush()
        assert mode(db)=='disabled'
