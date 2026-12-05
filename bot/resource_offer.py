"""Apply the approved second-message revision without rescheduling any job."""
from copy import deepcopy
from sqlalchemy import select
from .db import Job, Setting
from .seed_messages import defaults
from .service import settings


def revised_settings(current):
    cfg = deepcopy(current)
    approved = defaults()
    cfg['messages']['2']['alternative'] = approved['messages']['2']['alternative']
    cfg['resource_post_url'] = approved['resource_post_url']
    cfg['resource_post_enabled'] = True
    return cfg


def activate(db):
    row = db.scalar(select(Setting).where(Setting.id == 'campaign').with_for_update())
    if not row:
        settings(db)
        row = db.get(Setting, 'campaign')
    current = row.value
    revised = revised_settings(current)
    if current == revised:
        return 0
    row.value = revised
    # A retry after Telegram 429 may retain the older snapshot. Refresh only
    # pending step 2, retaining retry deadlines, state, attempts and enrollment.
    pending = list(db.scalars(select(Job).where(
        Job.message_key == '2', Job.enrollment_id.is_not(None), Job.state == 'pending'
    ).with_for_update()))
    for job in pending:
        job.snapshot = None
    return len(pending)
