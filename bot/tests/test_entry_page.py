from fastapi.testclient import TestClient
from sqlalchemy import select,func
from bot.app import app
from bot import config
from bot.db import Session,EntryClick,Lead
from bot.analytics import report
from bot.service import handle_update,source_for,settings
from bot.tests.test_chain import database,update

def test_page_does_not_redirect_or_create_bot_user_and_counts_cta_separately(monkeypatch):
    monkeypatch.setattr(config,'BOT_USERNAME','MetaSystemTrainingBot')
    with TestClient(app,base_url=config.BASE_URL) as c:
        page=c.get('/entry/ig_bio_page');assert page.status_code==200
        assert '/b/ig_bio_page?via=page' in page.text and 'Доступ выдаёт бот в Telegram' in page.text
        assert 'http-equiv="refresh"' not in page.text and 'location.replace' not in page.text
        assert c.post('/api/entry-view',json={'tag':'ig_bio_page'},headers={'origin':config.BASE_URL}).status_code==200
        r=c.get('/b/ig_bio_page?via=page',follow_redirects=False)
        assert r.status_code==303 and r.headers['location']=='https://t.me/MetaSystemTrainingBot?start=ig_bio_page'
    with Session.begin() as db:
        data=report(db);assert data['total']==0
        assert data['page_unique']==1 and data['page_click_unique']==1 and data['page_rate']==100
        assert data['entry_total']==1  # invitation view isn't also a bot redirect
        assert db.scalar(select(func.count()).select_from(Lead))==0
        handle_update(db,update('/start ig_bio_page'))
        assert db.scalar(select(Lead)).source=='ig_bio_page'
        assert source_for(settings(db),'unconfigured_page')=='unknown'

def test_repeated_views_are_unique_by_browser_and_origin_is_checked():
    with TestClient(app,base_url=config.BASE_URL) as c:
        c.get('/entry/ig_bio_page')
        for _ in range(2):assert c.post('/api/entry-view',json={'tag':'ig_bio_page'},headers={'origin':config.BASE_URL}).status_code==200
        assert c.post('/api/entry-view',json={'tag':'ig_bio_page'},headers={'origin':'https://other.example'}).status_code==403
    with Session() as db:
        data=report(db);assert data['page_views']==2 and data['page_unique']==1 and data['entry_total']==0
