from fastapi.testclient import TestClient
from bot.app import app
from bot import config

def test_login_preserves_browser_origin_and_token_exchange_does_not_leak_referrer():
    with TestClient(app) as client:
        assert client.get('/crm/login').headers['referrer-policy']=='same-origin'
        assert client.get('/go/').headers['referrer-policy']=='no-referrer'
        assert client.get('/go/invalid-token').headers['referrer-policy']=='no-referrer'

def test_origin_null_and_external_sites_still_cannot_post_login():
    with TestClient(app) as client:
        client.get('/crm/login')
        csrf=client.cookies['ms_login']
        for origin in ('null','https://unrelated.example',''):
            response=client.post('/crm/login',data={'csrf':csrf,'password':'not-a-real-password'},headers={'origin':origin})
            assert response.status_code==403
