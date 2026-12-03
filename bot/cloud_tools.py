"""Local operator checks; no credentials or report contents are printed."""
import json,os,shlex,sys
from .local_env import ROOT,load_local_env

def load_cloud():
    project=json.loads((ROOT/'.vercel/project.json').read_text(encoding='utf-8'))
    if project.get('projectName')!='metasystem-audit':raise SystemExit('Wrong project')
    load_local_env()
    values={}
    for line in (ROOT/'.vercel/cloud.env').read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.lstrip().startswith('#') or '=' not in line:continue
        key,value=line.split('=',1)
        if key.strip() in ('DATABASE_URL','DATABASE_URL_UNPOOLED','SAFETY_DATABASE_URL','SAFETY_DATABASE_URL_UNPOOLED'):
            parsed=shlex.split(value)
            values[key.strip()]=parsed[0] if parsed else ''
    os.environ['DATABASE_URL']=values.get('DATABASE_URL_UNPOOLED') or values['DATABASE_URL']
    os.environ['SAFETY_DATABASE_URL']=values.get('SAFETY_DATABASE_URL_UNPOOLED') or values['SAFETY_DATABASE_URL']
    os.environ.update(json.loads((ROOT/'.vercel/provisioning.json').read_text(encoding='utf-8')))
    os.environ['BASE_URL']='https://metasystem-audit.vercel.app'
    if not os.environ['DATABASE_URL'].startswith(('postgres://','postgresql://')):raise SystemExit('Invalid cloud database setting')

def main():
    if sys.argv[1]=='prepare-http':
        import httpx,re
        from html import unescape
        base='https://metasystem-audit.vercel.app'
        with httpx.Client(timeout=55,follow_redirects=False) as c:
            response=c.get(base+'/crm/login');response.raise_for_status()
            csrf=re.search('name="csrf" value="([^"]+)"',response.text).group(1)
            password=(ROOT/'.vercel/admin-access.txt').read_text(encoding='utf-8').split('Пароль: ',1)[1].strip()
            response=c.post(base+'/crm/login',data={'csrf':csrf,'password':password},headers={'Origin':base})
            if response.status_code!=303:raise ValueError('Admin login failed')
            response=c.get(base+'/crm/settings');response.raise_for_status()
            csrf=re.search('name="csrf" value="([^"]+)"',response.text).group(1)
            raw=re.search('<textarea name="value"[^>]*>(.*?)</textarea>',response.text,re.S).group(1)
            cfg=json.loads(unescape(raw));cfg['privacy_url']=base+'/privacy';cfg['resource_post_enabled']=False
            response=c.post(base+'/crm/settings',data={'csrf':csrf,'value':json.dumps(cfg,ensure_ascii=False)},headers={'Origin':base});assert response.status_code==303
            response=c.get(base+'/crm/system');response.raise_for_status()
            csrf=re.search('name="csrf" value="([^"]+)"',response.text).group(1)
            for action in ('backup','queue-test'):
                response=c.post(base+'/crm/system',data={'csrf':csrf,'action':action},headers={'Origin':base})
                print('Cloud operation',action,'HTTP',response.status_code,flush=True)
                if response.status_code!=303:raise ValueError('Cloud test did not pass')
            response=c.post(base+'/crm/system',data={'csrf':csrf,'action':'test-link'},headers={'Origin':base});response.raise_for_status()
            (ROOT/'.vercel/qa-link.json').write_text(json.dumps(response.json()),encoding='utf-8')
            (ROOT/'.vercel/qa-admin.json').write_text(json.dumps({'cookie':c.cookies.get('ms_admin'),'csrf':csrf}),encoding='utf-8')
            print('Cloud checks passed. Test link and admin session stored only in ignored local files.')
        return
    load_cloud()
    if sys.argv[1]=='backup-check':
        from .safety import create_backup,verify_restore
        create_backup();result=verify_restore()
        from .db import Session,Setting,now
        with Session.begin() as db:
            row=db.get(Setting,'launch_review')
            if not row:row=Setting(id='launch_review',value={});db.add(row)
            row.value={**row.value,'restore_verified':True,'restore_verified_at':now().isoformat()}
        print('Encrypted cloud backup and isolated restore verified:',result['verified'])
    elif sys.argv[1]=='prepare':
        from .db import Session,Setting
        from .service import settings
        with Session.begin() as db:
            cfg=dict(settings(db));cfg['privacy_url']=os.environ['BASE_URL']+'/privacy';cfg['resource_post_enabled']=False
            db.get(Setting,'campaign').value=cfg
        print('Technical privacy page linked; table offer remains disabled. No live sending enabled.')
    elif sys.argv[1]=='verify-previews':
        from sqlalchemy import select
        from .db import Session,Job,AuditReport,Setting,now
        with Session.begin() as db:
            rows=list(db.scalars(select(Job).where(Job.message_key=='preview',Job.state=='sent')))
            confirmed={str(key) for key in ('2','3','4') if any((row.snapshot or {}).get('text','').startswith('ТЕСТОВОЕ СООБЩЕНИЕ '+key+'\n') and row.message_id for row in rows)}
            report=bool(db.scalar(select(AuditReport.id).where(AuditReport.is_test.is_(True)).limit(1)))
            row=db.get(Setting,'launch_review')
            if not row:row=Setting(id='launch_review',value={});db.add(row)
            row.value={**row.value,'messages_verified':confirmed=={'2','3','4'},'report_verified':report,'technical_verified_at':now().isoformat()}
            print('Telegram confirmed test messages:',','.join(sorted(confirmed)))
            print('Test report persisted:',report)
    else:raise SystemExit('backup-check | prepare | verify-previews')

if __name__=='__main__':
    try:main()
    except Exception as exc:raise SystemExit('Cloud operation failed ('+type(exc).__name__+'). Credentials and data were not printed.') from None
