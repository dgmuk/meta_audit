import os,subprocess,sys
from sqlalchemy import create_engine,inspect,text
from bot.config import ROOT

def test_fresh_migration_and_upgrade_preserve_existing_events(tmp_path):
    target=tmp_path/'migration.db'
    env={**os.environ,'DATABASE_URL':'sqlite:///'+target.as_posix()}
    args=[sys.executable,'-m','alembic','-c','bot/alembic.ini','upgrade']
    subprocess.run([*args,'001'],env=env,cwd=ROOT,check=True,capture_output=True)
    engine=create_engine(env['DATABASE_URL'])
    with engine.begin() as c:
        c.execute(text("INSERT INTO leads (id,name,source,path,status,pause_reason,stopped,blocked,audit_completed,created_at,last_at,next_contact) VALUES ('old','Old','youtube','youtube','новый',NULL,0,0,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,'')"))
        c.execute(text("INSERT INTO events (id,lead_id,kind,created_at) VALUES ('event','old','page_opened',CURRENT_TIMESTAMP)"))
    subprocess.run([*args,'head'],env=env,cwd=ROOT,check=True,capture_output=True)
    assert 'entry_clicks' in inspect(engine).get_table_names()
    with engine.connect() as c:
        assert c.execute(text("SELECT kind,details FROM events WHERE id='event'")).one()==('page_opened',None)
