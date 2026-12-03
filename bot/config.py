import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
def normalize_database_url(value):
    for prefix in ('postgres://', 'postgresql://'):
        if value.startswith(prefix):
            return 'postgresql+psycopg://' + value[len(prefix):]
    return value

DATABASE_URL = normalize_database_url(os.getenv('DATABASE_URL', 'sqlite:///./bot/dev.db'))
BASE_URL = os.getenv('BASE_URL', 'http://127.0.0.1:8000').rstrip('/')
BOT_TOKEN = os.getenv('BOT_TOKEN', '')
BOT_USERNAME = os.getenv('BOT_USERNAME', '')
WEBHOOK_SECRET = os.getenv('WEBHOOK_SECRET', '')
ADMIN_PASSWORD_HASH = os.getenv('ADMIN_PASSWORD_HASH', '')
ADMIN_CHAT_ID = int(os.getenv('ADMIN_CHAT_ID', '0'))
SEND_MODE = os.getenv('SEND_MODE', 'disabled')
TEST_CHAT_IDS = {int(x) for x in os.getenv('TEST_CHAT_IDS', '').split(',') if x.strip()}
QUEUE_CHECK_SECRET = os.getenv('QUEUE_CHECK_SECRET', '')
SERVERLESS_MODE = os.getenv('SERVERLESS_MODE', 'false').lower() == 'true'
SCHEDULE_SECRET = os.getenv('CRON_SECRET', '')
TEST_WELCOME_ONLY = os.getenv('TEST_WELCOME_ONLY', 'false').lower() == 'true'
SECURE = BASE_URL.startswith('https://')
STATUSES = ['новый', 'переписка началась', 'рекомендация дана', 'предложение сделано', 'клиент', 'не актуально']
STOP_STATUSES = {'переписка началась', 'клиент', 'не актуально'}

def can_send(chat_id):
    return bool(BOT_TOKEN) and (SEND_MODE == 'live' or SEND_MODE == 'test' and chat_id in TEST_CHAT_IDS)
