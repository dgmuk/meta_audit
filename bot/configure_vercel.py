"""Configure only the linked MetaSystem test project; never echo secret values."""
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from argon2 import PasswordHasher
from .local_env import ROOT,load_local_env

def main():
    cli=Path(sys.argv[1])
    project=json.loads((ROOT/'.vercel/project.json').read_text(encoding='utf-8'))
    if project.get('projectName')!='metasystem-audit':
        raise SystemExit('Refusing to configure another project.')
    load_local_env()
    target=ROOT/'.vercel/provisioning.json'
    if target.exists():
        saved=json.loads(target.read_text(encoding='utf-8'))
    else:
        password=secrets.token_urlsafe(24)
        saved={'WEBHOOK_SECRET':secrets.token_urlsafe(32),'CRON_SECRET':secrets.token_urlsafe(32),
               'ADMIN_PASSWORD_HASH':PasswordHasher().hash(password)}
        target.write_text(json.dumps(saved),encoding='utf-8')
        (ROOT/'.vercel/admin-access.txt').write_text('MetaSystem — тестовый доступ в CRM\nАдрес: /crm/login опубликованного проекта\nПароль: '+password+'\n',encoding='utf-8')
    state=json.loads((ROOT/'bot/.local-test-state.json').read_text(encoding='utf-8'))
    owner=state.get('owner_id')
    if not owner: raise SystemExit('Complete the local owner test first.')
    values={**saved,'BOT_TOKEN':os.environ['BOT_TOKEN'],'BOT_USERNAME':'MetaSystemTrainingBot',
            'SEND_MODE':'disabled','TEST_CHAT_IDS':str(owner),'ADMIN_CHAT_ID':str(owner)}
    for key,value in values.items():
        secret=key in ('BOT_TOKEN','WEBHOOK_SECRET','CRON_SECRET','ADMIN_PASSWORD_HASH')
        command=['node',str(cli),'env','add',key,'--environment','production','--project','metasystem-audit',
                 '--type','secret' if secret else 'config','--yes','--force']
        result=subprocess.run(command,input=value,text=True,encoding='utf-8',capture_output=True,cwd=ROOT)
        if result.returncode:
            raise SystemExit('Could not set '+key+'. No values or raw errors logged.')
        print('Configured: '+key,flush=True)
    print('Test configuration saved. SEND_MODE remains disabled. Admin password stored locally under .vercel/.',flush=True)

if __name__=='__main__': main()
