import uuid
from datetime import datetime, timezone
from sqlalchemy import create_engine, String, Integer, BigInteger, Boolean, DateTime, JSON, ForeignKey, UniqueConstraint, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .config import DATABASE_URL

def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)

def uid():
    return str(uuid.uuid4())

class Base(DeclarativeBase): pass
engine = create_engine(DATABASE_URL, connect_args={'check_same_thread': False} if DATABASE_URL.startswith('sqlite') else {}, pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)

class Lead(Base):
    __tablename__ = 'leads'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger)
    name: Mapped[str] = mapped_column(String(256), default='Анонимный посетитель')
    username: Mapped[str | None] = mapped_column(String(64))
    language: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(64), default='youtube')
    path: Mapped[str] = mapped_column(String(16), default='youtube')
    status: Mapped[str] = mapped_column(String(64), default='новый')
    pause_reason: Mapped[str | None] = mapped_column(String(64))
    stopped: Mapped[bool] = mapped_column(Boolean, default=False)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    audit_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    next_contact: Mapped[str] = mapped_column(String(32), default='')
    ack_at: Mapped[datetime | None] = mapped_column(DateTime)

class WebSession(Base):
    __tablename__ = 'web_sessions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    lead_id: Mapped[str] = mapped_column(ForeignKey('leads.id', ondelete='CASCADE'))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    is_test: Mapped[bool] = mapped_column(Boolean,default=False)
    verified_user_id: Mapped[int | None] = mapped_column(BigInteger)

class Link(Base):
    __tablename__ = 'links'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    lead_id: Mapped[str] = mapped_column(ForeignKey('leads.id', ondelete='CASCADE'))
    target: Mapped[str] = mapped_column(String(16))
    message_key: Mapped[str | None] = mapped_column(String(16))
    expires_at: Mapped[datetime] = mapped_column(DateTime)

class Event(Base):
    __tablename__ = 'events'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    lead_id: Mapped[str] = mapped_column(ForeignKey('leads.id', ondelete='CASCADE'))
    kind: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

class AuditReport(Base):
    __tablename__ = 'audit_reports'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    lead_id: Mapped[str] = mapped_column(ForeignKey('leads.id', ondelete='CASCADE'))
    submission_id: Mapped[str] = mapped_column(String(36), unique=True)
    session_hash: Mapped[str] = mapped_column(String(64))
    code: Mapped[str] = mapped_column(String(16), unique=True)
    answers: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    model_version: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    contact: Mapped[str] = mapped_column(String(64), default='')
    consent_version: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    is_test: Mapped[bool] = mapped_column(Boolean,default=False)
    verified_user_id: Mapped[int | None] = mapped_column(BigInteger,index=True)

class Enrollment(Base):
    __tablename__ = 'campaign_enrollments'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    lead_id: Mapped[str] = mapped_column(ForeignKey('leads.id', ondelete='CASCADE'), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

class Job(Base):
    __tablename__ = 'scheduled_messages'
    __table_args__ = (UniqueConstraint('enrollment_id', 'message_key'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    lead_id: Mapped[str] = mapped_column(ForeignKey('leads.id', ondelete='CASCADE'))
    enrollment_id: Mapped[str | None] = mapped_column(ForeignKey('campaign_enrollments.id', ondelete='CASCADE'))
    message_key: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), default='pending')
    due_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    snapshot: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(64))

class Conversation(Base):
    __tablename__ = 'conversations'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    lead_id: Mapped[str] = mapped_column(ForeignKey('leads.id', ondelete='CASCADE'))
    direction: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

class Note(Base):
    __tablename__ = 'notes'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    lead_id: Mapped[str] = mapped_column(ForeignKey('leads.id', ondelete='CASCADE'))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

class Setting(Base):
    __tablename__ = 'settings'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)

class AdminSession(Base):
    __tablename__ = 'admin_sessions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    csrf: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime)

class Update(Base):
    __tablename__ = 'telegram_updates'
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

class RateLimit(Base):
    __tablename__ = 'rate_limits'
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=1)
    expires_at: Mapped[datetime] = mapped_column(DateTime)

class Deletion(Base):
    __tablename__ = 'deletions'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

class EntryClick(Base):
    __tablename__ = 'entry_clicks'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    session_hash: Mapped[str] = mapped_column(String(64),index=True)
    source: Mapped[str] = mapped_column(String(64))
    stage: Mapped[str] = mapped_column(String(16),default='direct')
    created_at: Mapped[datetime] = mapped_column(DateTime,default=now,index=True)
