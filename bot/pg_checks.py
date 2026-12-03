"""Disposable PostgreSQL schema tests. Never monkeypatch production sessions."""
import asyncio,threading,uuid
from types import SimpleNamespace
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema,DropSchema
from .db import Base,engine,Lead,Job,Enrollment,Setting,now
from .service import settings,pause
from .worker import tick
from . import config

def run():
    if engine.dialect.name!='postgresql':raise ValueError('PostgreSQL required')
    schema='ms_qa_'+uuid.uuid4().hex
    with engine.begin() as c:c.execute(CreateSchema(schema))
    isolated=engine.execution_options(schema_translate_map={None:schema})
    factory=sessionmaker(bind=isolated,expire_on_commit=False)
    calls=[];started=threading.Event();release=threading.Event();errors=[]
    class Transport:
        async def send_photo(self,*args,**kwargs):
            calls.append('photo');started.set()
            await asyncio.to_thread(release.wait,5)
            return SimpleNamespace(message_id=1,photo=[SimpleNamespace(file_id='qa-file')])
        async def send_message(self,*args,**kwargs):
            calls.append('text');return SimpleNamespace(message_id=2)
    def dispatch():
        try:asyncio.run(tick(Transport(),session_factory=factory))
        except Exception as exc:errors.append(type(exc).__name__)
    try:
        Base.metadata.create_all(isolated)
        with factory.begin() as db:
            cfg=dict(settings(db));cfg['enabled']=True;db.get(Setting,'campaign').value=cfg
            owner=next(iter(config.TEST_CHAT_IDS))
            lead=Lead(chat_id=owner,telegram_user_id=owner,path='bot');db.add(lead);db.flush();lead_id=lead.id
            enrollment=Enrollment(lead_id=lead.id);db.add(enrollment);db.flush()
            for key in ('1','2','3','4'):db.add(Job(lead_id=lead.id,enrollment_id=enrollment.id,message_key=key,due_at=now()))
        first=threading.Thread(target=dispatch);second=threading.Thread(target=dispatch)
        first.start();assert started.wait(10);second.start()
        # A concurrent administrative pause must serialize behind the accepted send.
        paused=threading.Event()
        def cancel():
            try:
                with factory.begin() as db:
                    lead=db.scalar(select(Lead).where(Lead.id==lead_id).with_for_update())
                    pause(db,lead,'admin')
                paused.set()
            except Exception as exc:errors.append(type(exc).__name__)
        stop=threading.Thread(target=cancel);stop.start()
        assert not paused.wait(.15)
        release.set()
        for thread in (first,second,stop):thread.join(timeout=15);assert not thread.is_alive()
        assert not errors
        assert calls==['photo']
        with factory() as db:
            jobs=list(db.scalars(select(Job)))
            assert next(j for j in jobs if j.message_key=='1').state=='sent'
            assert all(j.state=='skipped' for j in jobs if j.message_key!='1')
        return {'concurrent_send':True,'serialized_pause':True,'no_duplicates':True}
    finally:
        release.set()
        with engine.begin() as c:c.execute(DropSchema(schema,cascade=True))
