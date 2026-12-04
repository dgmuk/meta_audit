"""Bot cohorts use unique Telegram profiles, never anonymous website sessions."""
from datetime import datetime,time,timedelta,timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from sqlalchemy import select,func
from .db import Lead,Event,Job,EntryClick

STEPS=('1','2','3','4')
CLICK_KINDS={'lesson_clicked':'Урок','audit_clicked':'Аудит','channel_clicked':'Канал','dm_clicked':'Личка'}
FUNNEL=[('bot_started','Запустили бота'),('lesson_clicked','Открыли урок по кнопке'),
        ('audit_clicked','Открыли аудит по кнопке'),('audit_started','Начали аудит'),
        ('audit_completed','Завершили аудит'),('result_transferred','Передали результат'),('dm_clicked','Перешли в личку')]

def boundary(value,end=False):
    if not value:return None
    day=datetime.strptime(value,'%Y-%m-%d').date()
    if end:day+=timedelta(days=1)
    return datetime.combine(day,time(),ZoneInfo('Europe/Moscow')).astimezone(timezone.utc).replace(tzinfo=None)

def cohort(source='',since='',until=''):
    lower,upper=boundary(since),boundary(until,True)
    if lower and upper and lower>=upper:raise ValueError('Дата окончания раньше даты начала')
    query=select(Lead.id).where(Lead.path=='bot',Lead.telegram_user_id.is_not(None))
    if source:query=query.where(Lead.source==source)
    if lower:query=query.where(Lead.created_at>=lower)
    if upper:query=query.where(Lead.created_at<upper)
    return query

def metric_query(metric,step=None):
    if metric=='sent':
        q=select(Job.lead_id).where(Job.state=='sent',Job.message_key.in_(STEPS))
        return q.where(Job.message_key==step) if step else q
    if metric in ('reminders_disabled','bot_blocked','bot_unavailable',*CLICK_KINDS,'audit_started','audit_completed','result_transferred','bot_started'):
        q=select(Event.lead_id).where(Event.kind==metric)
        if step:q=q.where(Event.details['after_step' if metric in ('reminders_disabled','bot_blocked','bot_unavailable') else 'message_key'].as_string()==step)
        return q
    raise ValueError('Неизвестный показатель')

def report(db,source='',since='',until=''):
    ids=cohort(source,since,until)
    total=db.scalar(select(func.count()).select_from(ids.subquery()))
    counts=dict(db.execute(select(Event.kind,func.count(func.distinct(Event.lead_id))).where(Event.lead_id.in_(ids)).group_by(Event.kind)).all())
    sent={(key,state):n for key,state,n in db.execute(select(Job.message_key,Job.state,func.count(func.distinct(Job.lead_id))).where(Job.lead_id.in_(ids),Job.message_key.in_(STEPS)).group_by(Job.message_key,Job.state))}
    message_key=Event.details['message_key'].as_string()
    after_step=Event.details['after_step'].as_string()
    clicks={(kind,key):n for kind,key,n in db.execute(select(Event.kind,message_key,func.count(func.distinct(Event.lead_id))).where(Event.lead_id.in_(ids),Event.kind.in_(CLICK_KINDS)).group_by(Event.kind,message_key))}
    losses={(kind,key):n for kind,key,n in db.execute(select(Event.kind,after_step,func.count(func.distinct(Event.lead_id))).where(Event.lead_id.in_(ids),Event.kind.in_(['reminders_disabled','bot_blocked','bot_unavailable'])).group_by(Event.kind,after_step))}
    def drill(metric,step=None):
        fields={'metric':metric,'source':source,'since':since,'until':until}
        if step:fields['step']=step
        return '/crm/leads?'+urlencode({k:v for k,v in fields.items() if v})
    rows=[]
    for key in STEPS:
        n=sent.get((key,'sent'),0)
        visible={'1':('lesson_clicked',),'2':('channel_clicked',),'3':('audit_clicked',),'4':('audit_clicked','dm_clicked')}[key]
        rows.append({'key':key,'sent':n,'rate':round(100*n/total,1) if total else None,
          'waiting':sent.get((key,'pending'),0)+sent.get((key,'sending'),0),
          'skipped':sent.get((key,'skipped'),0),'failed':sent.get((key,'failed'),0),'uncertain':sent.get((key,'uncertain'),0),
          'clicks':[{'label':'Урок и аудит' if key=='1' else CLICK_KINDS[kind],'count':clicks.get((kind,key),0),'url':drill(kind,key)} for kind in visible],
          'stops':losses.get(('reminders_disabled',key),0),'blocks':losses.get(('bot_blocked',key),0),
          'sent_url':drill('sent',key),'stop_url':drill('reminders_disabled',key),'block_url':drill('bot_blocked',key)})
    entries=select(EntryClick)
    lower,upper=boundary(since),boundary(until,True)
    if source:entries=entries.where(EntryClick.source==source)
    if lower:entries=entries.where(EntryClick.created_at>=lower)
    if upper:entries=entries.where(EntryClick.created_at<upper)
    entry_sub=entries.subquery()
    entry_total,entry_unique=db.execute(select(func.count(),func.count(func.distinct(entry_sub.c.session_hash))).where(entry_sub.c.stage.in_(['direct','page_click']))).one()
    stages={stage:(total,unique) for stage,total,unique in db.execute(select(entry_sub.c.stage,func.count(),func.count(func.distinct(entry_sub.c.session_hash))).group_by(entry_sub.c.stage))}
    page_views,page_unique=stages.get('page_view',(0,0));page_clicks,page_click_unique=stages.get('page_click',(0,0))
    sources=sorted(set(db.scalars(select(Lead.source).where(Lead.path=='bot').distinct()))|set(db.scalars(select(EntryClick.source).distinct())))
    losses_rows=[{'label':('До первого сообщения' if key=='0' else 'Шаг не зафиксирован' if key is None else 'После сообщения '+key),
                  'stops':losses.get(('reminders_disabled',key),0),'blocks':losses.get(('bot_blocked',key),0),
                  'unavailable':losses.get(('bot_unavailable',key),0)} for key in ('0',*STEPS,None)]
    return {'total':total,'sources':sources,'rows':rows,'entry_total':entry_total,'entry_unique':entry_unique,
      'page_views':page_views,'page_unique':page_unique,'page_clicks':page_clicks,'page_click_unique':page_click_unique,
      'page_rate':round(100*page_click_unique/page_unique,1) if page_unique and page_click_unique<=page_unique else None,
      'stops':counts.get('reminders_disabled',0),'blocks':counts.get('bot_blocked',0),
      'unavailable':counts.get('bot_unavailable',0),
      'stopped_now':db.scalar(select(func.count()).select_from(Lead).where(Lead.id.in_(ids),Lead.stopped.is_(True))),
      'unavailable_now':db.scalar(select(func.count()).select_from(Lead).where(Lead.id.in_(ids),Lead.blocked.is_(True))),
      'funnel':[{'label':label,'count':total if kind=='bot_started' else counts.get(kind,0),'url':drill(kind)} for kind,label in FUNNEL],
      'losses':losses_rows,'menu_clicks':sum(n for (kind,key),n in clicks.items() if key not in STEPS)}
