"""Import the approved copy from the supplied spec without rewriting it."""
import re
from .config import ROOT

def defaults():
    spec = (ROOT / 'bot/spec/MetaSystem_Bot_CRM_TZ.md').read_text(encoding='utf-8')
    messages = {}
    for i in range(1, 5):
        section = spec.split(f'### Сообщение {i}.')[1].split('\n### ')[0].split('\n## ')[0]
        blocks = re.findall(r'(?:^>.*(?:\n|$))+', section, re.M)
        texts = ['\n'.join(line[1:].lstrip() for line in b.strip().splitlines()) for b in blocks]
        messages[str(i)] = {'enabled': True, 'delay_hours': [0,4,24,48][i-1], 'text': texts[0], 'image': {1:'01_lesson.png',3:'03_audit.png'}.get(i,''), 'button': {1:'Смотреть урок и пройти аудит',2:'Посмотреть канал',3:'Пройти мини-аудит',4:'Отправить результат Дмитрию'}[i]}
        if i in (2,4): messages[str(i)]['alternative'] = texts[1]
    return {'messages':messages, 'channel_url':'https://t.me/BodyBal', 'trainer_url':'https://t.me/Dgmukhin', 'resource_post_url':'https://t.me/BodyBal/161', 'resource_post_enabled':False, 'privacy_url':'', 'consent_version':'v1', 'window_start':9, 'window_end':21, 'gap_hours':8, 'enabled':False, 'sources':{'ig_bio':'ig_bio'}, 'test_accounts_verified':False}
