"""Encrypted 14-day logical snapshots and deletion journal in an independent DB."""
import base64,gzip,hashlib,json,os,secrets
from datetime import datetime,timedelta
from functools import lru_cache
from sqlalchemy import MetaData,Table,Column,String,DateTime,LargeBinary,JSON,create_engine,select,delete
from sqlalchemy.engine import make_url
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from . import config
from .db import Base,engine,now,uid

metadata=MetaData()
backups=Table('metasystem_backups',metadata,Column('id',String(36),primary_key=True),Column('created_at',DateTime,nullable=False,index=True),Column('ciphertext',LargeBinary,nullable=False),Column('digest',String(64),nullable=False),Column('counts',JSON,nullable=False))
tombstones=Table('metasystem_deletions',metadata,Column('lead_id',String(36),primary_key=True),Column('created_at',DateTime,nullable=False))
OMIT={'admin_sessions','web_sessions','links','rate_limits'}

def configured():return bool(os.getenv('SAFETY_DATABASE_URL') and os.getenv('BACKUP_KEY'))

@lru_cache(maxsize=1)
def store():
    raw=config.normalize_database_url(os.environ['SAFETY_DATABASE_URL'])
    primary=make_url(config.DATABASE_URL);other=make_url(raw)
    normalize_host=lambda host:(host or '').replace('-pooler','')
    if (normalize_host(primary.host),primary.database)==(normalize_host(other.host),other.database):raise ValueError('Safety database must be independent')
    return create_engine(raw,pool_pre_ping=True,pool_size=1,max_overflow=1)

def cipher():
    key=base64.urlsafe_b64decode(os.environ['BACKUP_KEY'])
    if len(key)!=32:raise ValueError('Invalid backup key')
    return AESGCM(key)

def initialize():
    if configured():metadata.create_all(store());cipher()

def journal(lead_id):
    if not configured():raise RuntimeError('Independent backup storage is not configured')
    with store().begin() as c:
        if not c.scalar(select(tombstones.c.lead_id).where(tombstones.c.lead_id==lead_id)):
            c.execute(tombstones.insert().values(lead_id=lead_id,created_at=now()))

def capture(source=engine):
    tables={}
    with source.connect() as c:
        if source.dialect.name=='postgresql':c=c.execution_options(isolation_level='REPEATABLE READ')
        with c.begin():
            for table in Base.metadata.sorted_tables:
                if table.name in OMIT:continue
                tables[table.name]=[{k:v.isoformat() if isinstance(v,datetime) else v for k,v in row.items()} for row in c.execute(select(table)).mappings()]
    return {'version':1,'created_at':now().isoformat(),'tables':tables}

def encode(snapshot):
    data=gzip.compress(json.dumps(snapshot,ensure_ascii=False,separators=(',',':')).encode())
    if len(data)>32*1024*1024:raise ValueError('Snapshot too large for this deployment')
    nonce=secrets.token_bytes(12)
    return nonce+cipher().encrypt(nonce,data,b'MetaSystem-backup-v1')

def decode(data):
    raw=cipher().decrypt(data[:12],data[12:],b'MetaSystem-backup-v1')
    snapshot=json.loads(gzip.decompress(raw))
    if snapshot.get('version')!=1:raise ValueError('Unsupported snapshot')
    return snapshot

def create_backup():
    initialize();snapshot=capture();encrypted=encode(snapshot);backup_id=uid()
    with store().begin() as c:
        c.execute(backups.insert().values(id=backup_id,created_at=now(),ciphertext=encrypted,digest=hashlib.sha256(encrypted).hexdigest(),counts={k:len(v) for k,v in snapshot['tables'].items()}))
        c.execute(delete(backups).where(backups.c.created_at<now()-timedelta(days=14)))
    return backup_id

def latest():
    if not configured():return None
    with store().connect() as c:
        row=c.execute(select(backups.c.id,backups.c.created_at,backups.c.counts).order_by(backups.c.created_at.desc()).limit(1)).mappings().first()
        return dict(row) if row else None

def load_latest():
    with store().connect() as c:
        row=c.execute(select(backups).order_by(backups.c.created_at.desc()).limit(1)).mappings().first()
        if not row:raise ValueError('No backup')
        content=bytes(row['ciphertext'])
        if hashlib.sha256(content).hexdigest()!=row['digest']:raise ValueError('Damaged backup')
        removed=set(c.scalars(select(tombstones.c.lead_id)))
    return decode(content),removed

def restore_into(snapshot,target,removed=()):
    """Explicit CLI/test operation, never exposed as a web endpoint."""
    removed=set(removed)
    with target.begin() as c:
        for table in reversed(Base.metadata.sorted_tables):c.execute(delete(table))
        for table in Base.metadata.sorted_tables:
            if table.name in OMIT:continue
            for original in snapshot['tables'].get(table.name,[]):
                row=dict(original)
                if row.get('lead_id') in removed or table.name=='leads' and row.get('id') in removed:continue
                for column in table.columns:
                    if isinstance(column.type,DateTime) and row.get(column.name):row[column.name]=datetime.fromisoformat(row[column.name])
                if table.name=='scheduled_messages' and row['state'] in ('pending','sending'):
                    row.update(state='uncertain',error='restored_backup')
                if table.name=='settings' and row['id']=='campaign':row['value']={**row['value'],'enabled':False,'test_accounts_verified':False}
                if table.name=='settings' and row['id']=='runtime':row['value']={'live_enabled':False}
                if table.name=='settings' and row['id']=='launch_review':row['value']={}
                c.execute(table.insert().values(**row))

def verify_restore():
    snapshot,removed=load_latest()
    # PostgreSQL restores into a new disposable schema; tests use in-memory SQLite.
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.schema import CreateSchema,DropSchema
    pg=engine.dialect.name=='postgresql';schema='ms_restore_'+secrets.token_hex(12)
    if pg:
        with engine.begin() as c:c.execute(CreateSchema(schema))
        disposable=engine.execution_options(schema_translate_map={None:schema})
    else:disposable=create_engine('sqlite://',poolclass=StaticPool)
    try:
        Base.metadata.create_all(disposable)
        restore_into(snapshot,disposable,removed)
        with disposable.connect() as c:
            for table in Base.metadata.sorted_tables:
                if table.name in OMIT:continue
                expected=[r for r in snapshot['tables'].get(table.name,[]) if r.get('lead_id') not in removed and not(table.name=='leads' and r.get('id') in removed)]
                expected=json.loads(json.dumps(expected))
                for row in expected:
                    for column in table.columns:
                        if column.name not in row:
                            if column.default is not None and column.default.is_scalar:row[column.name]=column.default.arg
                            elif column.nullable:row[column.name]=None
                    if table.name=='scheduled_messages' and row['state'] in ('pending','sending'):row.update(state='uncertain',error='restored_backup')
                    if table.name=='settings' and row['id']=='campaign':row['value']={**row['value'],'enabled':False,'test_accounts_verified':False}
                    if table.name=='settings' and row['id']=='runtime':row['value']={'live_enabled':False}
                    if table.name=='settings' and row['id']=='launch_review':row['value']={}
                actual=[{k:v.isoformat() if isinstance(v,datetime) else v for k,v in row.items()} for row in c.execute(select(table)).mappings()]
                canonical=lambda rows:sorted(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':')) for row in rows)
                assert canonical(actual)==canonical(expected)
        return {'verified':True,'deleted_profiles_excluded':len(removed),'backend':disposable.dialect.name}
    finally:
        if pg:
            with engine.begin() as c:c.execute(DropSchema(schema,cascade=True))
        else:disposable.dispose()
