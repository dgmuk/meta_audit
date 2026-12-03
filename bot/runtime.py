"""An authenticated, reviewed launch can promote a test deployment to live."""
from . import config
from .db import Setting

def mode(db):
    if config.SEND_MODE=='disabled':return 'disabled'
    row=db.get(Setting,'runtime')
    if row:return 'live' if row.value.get('live_enabled') is True else 'test'
    return config.SEND_MODE

def can_send(chat_id,delivery_mode):
    if delivery_mode==config.SEND_MODE:return config.can_send(chat_id)
    return bool(config.BOT_TOKEN) and (delivery_mode=='live' or delivery_mode=='test' and chat_id in config.TEST_CHAT_IDS)
