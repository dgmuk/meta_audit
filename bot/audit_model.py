import json
from .config import ROOT

SCHEMA = json.loads((ROOT/'bot/audit_schema.json').read_text(encoding='utf-8'))

def validate_answers(a):
    if not isinstance(a, dict) or set(a) != {q['id'] for q in SCHEMA['questions']} | {'period', 'comment'}:
        raise ValueError('Некорректный набор ответов')
    for q in SCHEMA['questions']:
        value = a[q['id']]
        options = {o[0] for o in q['options']}
        if q.get('multi'):
            if not isinstance(value, list) or not value or any(not isinstance(v, str) for v in value) or len(set(value)) != len(value) or not set(value) <= options:
                raise ValueError('Некорректный выбор')
        elif not isinstance(value, str) or value not in options:
            raise ValueError('Некорректный выбор')
    metrics = a['metrics']
    if 'none' in metrics and len(metrics) != 1:
        raise ValueError('Несовместимые показатели')
    tracked = bool(set(metrics) & {'weight', 'measure', 'photo', 'strength'})
    if not isinstance(a['period'], str) or (a['period'] not in {v[0] for v in SCHEMA['period']} if tracked else a['period'] != ''):
        raise ValueError('Некорректный период')
    if not isinstance(a['comment'], str) or len(a['comment']) > 500:
        raise ValueError('Комментарий длиннее 500 символов')
    return a

def calculate(a):
    from .native_model import model, message_for
    a=validate_answers(a)
    result=model(a)
    return {'result':result,'message':message_for(a,result,SCHEMA),'version':SCHEMA['version']}
