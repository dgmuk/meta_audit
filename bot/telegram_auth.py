"""Validate Telegram Mini App identity, never trust initDataUnsafe."""
import hashlib,hmac,json,time
from urllib.parse import parse_qsl

def user_from_init_data(raw,bot_token,clock=None):
    if not isinstance(raw,str) or len(raw)>16384 or not bot_token:raise ValueError('Invalid data')
    pairs=parse_qsl(raw,keep_blank_values=True,strict_parsing=True)
    if len({k for k,v in pairs})!=len(pairs):raise ValueError('Duplicate field')
    data=dict(pairs);provided=data.pop('hash','')
    key=hmac.new(b'WebAppData',bot_token.encode(),hashlib.sha256).digest()
    check='\n'.join(k+'='+v for k,v in sorted(data.items()))
    if not hmac.compare_digest(hmac.new(key,check.encode(),hashlib.sha256).hexdigest(),provided):raise ValueError('Invalid signature')
    stamp=int(data.get('auth_date','0'));now=time.time() if clock is None else clock
    if stamp>now+30 or now-stamp>300:raise ValueError('Expired identity')
    user=json.loads(data['user'])
    if not isinstance(user,dict):raise ValueError('Invalid user')
    if not isinstance(user.get('id'),int) or isinstance(user['id'],bool):raise ValueError('Invalid user')
    return user['id']
