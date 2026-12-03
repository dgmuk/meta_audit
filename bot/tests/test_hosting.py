import pytest
from fastapi.testclient import TestClient
from bot import config
from bot.app import app
import importlib

@pytest.mark.parametrize('prefix',['postgres://','postgresql://','postgresql+psycopg://'])
def test_neon_url_driver(prefix):
    assert config.normalize_database_url(prefix+'user:pass@host/db?sslmode=require')=='postgresql+psycopg://user:pass@host/db?sslmode=require'

def test_runtime_lock_is_shared():
    from bot.config import ROOT
    assert (ROOT/'requirements.txt').read_bytes()==(ROOT/'bot/requirements.lock').read_bytes()

def test_vercel_refuses_ephemeral_sqlite(monkeypatch):
    monkeypatch.setenv('DATABASE_URL','sqlite:///./data.db')
    with pytest.raises(RuntimeError): importlib.import_module('bot.vercel_app')

def test_vercel_schedule_auth_and_disabled_gate(monkeypatch):
    monkeypatch.setattr(config,'SCHEDULE_SECRET','test-only-secret')
    monkeypatch.setattr(config,'SEND_MODE','disabled')
    with TestClient(app) as client:
        assert client.post('/internal/scheduled-queue').status_code==403
        assert client.post('/internal/scheduled-queue',headers={'authorization':'Bearer wrong'}).status_code==403
        assert client.post('/internal/scheduled-queue',headers={'authorization':'Bearer test-only-secret'}).json()=={'checked':False}

def test_queue_endpoint_requires_secret_and_honors_disabled(monkeypatch):
    monkeypatch.setattr(config,'QUEUE_CHECK_SECRET','test-only-secret')
    monkeypatch.setattr(config,'SEND_MODE','disabled')
    with TestClient(app) as client:
        assert client.post('/internal/queue-check').status_code==403
        assert client.post('/internal/queue-check',headers={'x-queue-secret':'wrong'}).status_code==403
        response=client.post('/internal/queue-check',headers={'x-queue-secret':'test-only-secret'})
        assert response.status_code==200 and response.json()=={'checked':False}

def test_serverless_webhook_dispatches_after_commit(monkeypatch):
    from sqlalchemy import select
    from bot.tests.test_chain import database, update
    from bot.db import Base,engine,Session,Lead,Job
    Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
    monkeypatch.setattr(config,'SERVERLESS_MODE',True)
    monkeypatch.setattr(config,'WEBHOOK_SECRET','test-webhook')
    calls=[]
    async def dispatch(lead_id):
        with Session() as db:
            assert db.get(Lead,lead_id)
            assert len(list(db.scalars(select(Job).where(Job.lead_id==lead_id))))==4
        calls.append(lead_id)
    monkeypatch.setattr('bot.worker.dispatch_immediate',dispatch)
    with TestClient(app) as client:
        for _ in range(2):
            assert client.post('/telegram/webhook',json=update(),headers={'x-telegram-bot-api-secret-token':'test-webhook'}).status_code==200
    assert len(calls)==2 and calls[0]==calls[1]

def test_serverless_link_exchanges_fragment_without_leaking_token(monkeypatch):
    from bot.db import Base,engine,Session,Lead
    from bot.service import link
    Base.metadata.drop_all(engine);Base.metadata.create_all(engine)
    monkeypatch.setattr('bot.service.SERVERLESS_MODE',True)
    with Session.begin() as db:
        lead=Lead();db.add(lead);db.flush();url=link(db,lead,'audit')
    token=url.split('#')[1]
    with TestClient(app,base_url=config.BASE_URL) as client:
        page=client.get('/go/')
        assert token not in page.text
        response=client.post('/api/link-exchange',json={'token':token},headers={'origin':config.BASE_URL})
        assert response.status_code==200 and response.json()['url']=='/audit/'
        assert 'ms_web' in client.cookies
        assert token not in response.text
