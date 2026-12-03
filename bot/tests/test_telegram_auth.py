import hashlib,hmac,json,time
from urllib.parse import urlencode
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from bot import config
from bot.db import Session,Lead,AuditReport,WebSession
from bot.app import app
from bot.telegram_auth import user_from_init_data
from bot.tests.test_chain import database,start,answers
from bot.audit_model import calculate

def signed(user_id,token='123:test',stamp=None):
    fields={'auth_date':str(int(time.time()) if stamp is None else stamp),'user':json.dumps({'id':user_id},separators=(',',':'))}
    key=hmac.new(b'WebAppData',token.encode(),hashlib.sha256).digest()
    fields['hash']=hmac.new(key,'\n'.join(k+'='+v for k,v in sorted(fields.items())).encode(),hashlib.sha256).hexdigest()
    return urlencode(fields)

def test_signature_expiry_duplicates_and_tampering():
    raw=signed(42,stamp=1000)
    assert user_from_init_data(raw,'123:test',clock=1001)==42
    for bad in (raw.replace('42','43'),raw+'&auth_date=1000'):
        with pytest.raises(ValueError):user_from_init_data(bad,'123:test',clock=1001)
    with pytest.raises(ValueError):user_from_init_data(raw,'123:test',clock=1400)
    with pytest.raises(ValueError):user_from_init_data(raw,'other-token',clock=1001)

def test_only_verified_owner_reads_report_after_old_browser_session_expired(monkeypatch):
    from uuid import uuid4
    monkeypatch.setattr(config,'BOT_TOKEN','123:test');start()
    with Session.begin() as db:
        lead=db.scalar(select(Lead));a=answers();r=calculate(a)
        db.add(AuditReport(lead_id=lead.id,verified_user_id=42,submission_id=str(uuid4()),session_hash='expired-browser',code='TESTCASE',answers=a,result=r['result'],model_version=r['version'],message=r['message'],contact='',consent_version='v1'))
    with TestClient(app) as c:
        headers={'origin':config.BASE_URL}
        assert c.post('/api/report-for-telegram',json={'init_data':'forged'},headers=headers).status_code==403
        assert c.post('/api/report-for-telegram',json={'init_data':signed(43)},headers=headers).status_code==404
        response=c.post('/api/report-for-telegram',json={'init_data':signed(42)},headers=headers)
        assert response.status_code==200 and response.json()['code']=='TESTCASE'
        assert 'ms_web' in c.cookies

def test_miniapp_allows_only_telegram_frame_ancestors():
    with TestClient(app) as c:
        response=c.get('/result')
        assert 'x-frame-options' not in response.headers
        assert 'https://web.telegram.org' in response.headers['content-security-policy']
        assert c.get('/crm/login').headers['x-frame-options']=='DENY'

def test_link_attribution_is_not_permission_to_read_old_reports(monkeypatch):
    from uuid import uuid4
    monkeypatch.setattr(config,'BOT_TOKEN','123:test');start()
    with Session.begin() as db:
        lead=db.scalar(select(Lead));a=answers();r=calculate(a)
        db.add(AuditReport(lead_id=lead.id,submission_id=str(uuid4()),session_hash='other-browser',code='UNVERIFIED',answers=a,result=r['result'],model_version=r['version'],message=r['message'],contact='',consent_version='v1'))
    with TestClient(app) as c:
        response=c.post('/api/report-for-telegram',json={'init_data':signed(42)},headers={'origin':config.BASE_URL})
        assert response.status_code==404
