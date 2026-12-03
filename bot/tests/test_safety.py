import base64,os,json
from datetime import timedelta
import pytest
from sqlalchemy import create_engine,select
from bot import safety
from bot.db import Base,Lead,Job,Setting,now

@pytest.fixture
def vault(tmp_path,monkeypatch):
    primary=create_engine('sqlite:///'+str(tmp_path/'primary.db'))
    safe=create_engine('sqlite:///'+str(tmp_path/'safety.db'))
    Base.metadata.create_all(primary);safety.metadata.create_all(safe)
    monkeypatch.setenv('BACKUP_KEY',base64.urlsafe_b64encode(os.urandom(32)).decode())
    monkeypatch.setattr(safety,'store',lambda:safe)
    monkeypatch.setattr(safety,'configured',lambda:True)
    return primary,safe

def test_encrypted_restore_excludes_deletions_and_never_resends_pending(vault):
    primary,safe=vault
    with primary.begin() as c:
        c.execute(Lead.__table__.insert(),[{'id':'one','name':'private one'},{'id':'two','name':'private two'}])
        c.execute(Job.__table__.insert().values(id='job',lead_id='two',message_key='reply',state='pending',snapshot={'text':'private reply'}))
        c.execute(Setting.__table__.insert().values(id='campaign',value={'enabled':True,'test_accounts_verified':True}))
    snapshot=safety.capture(primary);encrypted=safety.encode(snapshot)
    assert b'private one' not in encrypted
    assert safety.decode(encrypted)==snapshot
    with pytest.raises(Exception):safety.decode(encrypted[:-1]+bytes([encrypted[-1]^1]))
    target=create_engine('sqlite://');Base.metadata.create_all(target)
    safety.restore_into(snapshot,target,{'one'})
    with target.connect() as c:
        assert list(c.scalars(select(Lead.id)))==['two']
        assert c.scalar(select(Job.state))=='uncertain'
        assert c.scalar(select(Setting.value))['enabled'] is False

def test_independent_journal_is_not_overwritten_by_old_snapshot(vault):
    primary,safe=vault
    with primary.begin() as c:c.execute(Lead.__table__.insert().values(id='deleted',name='test'))
    old=safety.capture(primary)
    safety.journal('deleted')
    target=create_engine('sqlite://');Base.metadata.create_all(target)
    with safe.connect() as c:removed=set(c.scalars(select(safety.tombstones.c.lead_id)))
    safety.restore_into(old,target,removed)
    with target.connect() as c:assert not list(c.scalars(select(Lead.id)))
