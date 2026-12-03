import hashlib
import itertools
import json
import subprocess
from bot.audit_model import calculate,SCHEMA
from bot.config import ROOT

def test_python_runtime_matches_browser_on_all_profiles():
    profiles=[]
    dimensions=[['fat','muscle','recomp','strength'],['rule','coach','feel','repeat'],['full','basic','partial','none'],['tracked','plan','healthy','none'],['short','month','two','long','none'],['tracked','mental','late','none'],['data','calendar','react','fixed','coach']]
    keys=['goal','load','log','food','period','recovery','adjust']
    for row in itertools.product(*dimensions):
        profiles.append({**dict(zip(keys,row)),'metrics':['weight','measure','photo','strength'],'concern':['unclear'],'comment':'Русский текст\n& < > «» 🏋️'})
    assert len(profiles)==25600
    # Every valid subset of metrics; include the no-period paths.
    base=dict(profiles[0])
    for goal in dimensions[0]:
        for n in range(1,6):
            for values in itertools.combinations(['weight','measure','photo','strength','feel'],n):
                profiles.append({**base,'goal':goal,'metrics':list(values),'period':'month' if set(values)&{'weight','measure','photo','strength'} else ''})
        profiles.append({**base,'goal':goal,'metrics':['none'],'period':''})
    data=json.dumps(profiles,ensure_ascii=False)
    reference=subprocess.run(['node',str(ROOT/'bot/model.cjs'),'--digests'],input=data,text=True,encoding='utf-8',capture_output=True,check=True,timeout=60)
    expected=json.loads(reference.stdout)
    for index,profile in enumerate(profiles):
        result=calculate(profile)
        output={'result':result['result'],'message':result['message']}
        digest=hashlib.sha256(json.dumps(output,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        assert digest==expected[index], f'Model or report mismatch at profile {index}: {profile}'
    schema=subprocess.run(['node',str(ROOT/'bot/model.cjs'),'--schema'],text=True,encoding='utf-8',capture_output=True,check=True)
    assert json.loads(schema.stdout)==SCHEMA
