"""Owner-only cloud smoke test setup. Credentials stay in local files/stdin."""
import json
import os
import subprocess
import sys
from .local_env import ROOT,load_local_env

BASE='https://metasystem-audit.vercel.app'

def main():
    load_local_env()
    owner=json.loads((ROOT/'bot/.local-test-state.json').read_text(encoding='utf-8')).get('owner_id')
    if not owner:raise SystemExit('Complete the local owner test first.')
    if sys.argv[1]=='env':
        project=json.loads((ROOT/'.vercel/project.json').read_text(encoding='utf-8'))
        if project.get('projectName')!='metasystem-audit':raise SystemExit('Wrong linked project')
        cli=sys.argv[2]
        for key,value in {'SEND_MODE':'test','TEST_WELCOME_ONLY':'true','TEST_CHAT_IDS':str(owner),'ADMIN_CHAT_ID':str(owner),'BASE_URL':BASE}.items():
            result=subprocess.run(['node',cli,'env','add',key,'--environment','production','--project','metasystem-audit','--type','config','--yes','--force'],input=value,text=True,encoding='utf-8',capture_output=True,cwd=ROOT)
            if result.returncode:raise SystemExit('Could not configure '+key+'. Values not logged.')
            print('Configured: '+key,flush=True)
    elif sys.argv[1]=='webhook':
        import httpx
        saved=json.loads((ROOT/'.vercel/provisioning.json').read_text(encoding='utf-8'))
        try:
            with httpx.Client(timeout=30) as client:
                check=client.get(BASE+'/health');check.raise_for_status()
                if check.json().get('send_mode')!='test':raise ValueError('Not in test mode')
                token=os.environ['BOT_TOKEN']
                def api(method,data=None):
                    result=client.post('https://api.telegram.org/bot'+token+'/'+method,json=data or {})
                    if not result.is_success or not result.json().get('ok'):raise ValueError('Telegram operation failed')
                    return result.json()['result']
                if api('getMe').get('username','').lower()!='metasystemtrainingbot':raise ValueError('Wrong bot')
                api('setWebhook',{'url':BASE+'/telegram/webhook','secret_token':saved['WEBHOOK_SECRET'],
                                 'allowed_updates':['message','callback_query','my_chat_member'],'drop_pending_updates':False})
                info=api('getWebhookInfo')
                if info.get('url')!=BASE+'/telegram/webhook':raise ValueError('Webhook not confirmed')
                print('Cloud webhook confirmed. Owner-only test mode. First message enabled; steps 2–4 remain paused.',flush=True)
        except Exception:
            raise SystemExit('Cloud connection check failed. Secret values and raw errors were not logged.') from None
    else:raise SystemExit('env CLI_PATH | webhook')

if __name__=='__main__':main()
