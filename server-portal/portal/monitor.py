"""Read-only machine monitoring; never imports or starts the analysis runtime."""
import hashlib
import hmac
import json
import sqlite3
import time
from contextlib import closing
from urllib.request import ProxyHandler, Request, build_opener
from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .views import backend_authorization


def authorized(header):
    scheme,_,token=header.partition(' ')
    if scheme!='Bearer' or len(token)!=64 or any(c not in '0123456789abcdef' for c in token):return False
    try:
        expected=(settings.STATE/'monitor-token.sha256').read_text().strip()
    except OSError:
        return False
    return len(expected)==64 and hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(),expected)


def snapshot():
    now=time.time()
    opener=build_opener(ProxyHandler({}))
    try:
        with opener.open(Request('http://email-agent:8000/api/worker-health',headers={
                'Host':'127.0.0.1:8000','Authorization':backend_authorization()}),timeout=2) as response:
            health=json.load(response)
        if abs(now-float(health['observed_at']))>15:raise ValueError('Stale worker observation')
    except (OSError,ValueError,KeyError,TypeError):
        return {'observed_at':now,'state':'unreachable','active':[],'reason':'worker_status_unavailable'}
    lanes={k.split(':',1)[1]:v for k,v in health.get('workers',{}).items() if k.startswith('provider:')}
    workers=list(lanes.values())
    if not workers or all(v.get('state')=='stopped' for v in workers):
        return {'observed_at':now,'state':'stopped','active':[]}
    epoch=min(float(v.get('started_at',0)) for v in workers)
    try:
        # Publication briefly uses an exclusive cross-file super-journal.
        # Allow its short lock to clear, while bounding actual query CPU work.
        with closing(sqlite3.connect(settings.MONITOR_DATABASE.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            deadline=time.process_time()+.05
            db.set_progress_handler(lambda:int(time.process_time()>deadline),500)
            active=[{'account':a,'provider':p,'model':m,'started_at':c,'lease_until':lease}
                    for a,p,m,c,lease in db.execute("SELECT account_id,provider,model,created_at,lease_until FROM hybrid_attempts WHERE account_id IN ('personal','university') AND status='running' AND lease_until>? AND created_at>=? ORDER BY id DESC LIMIT 24",(now,epoch))]
            enabled={r[0] for r in db.execute("SELECT DISTINCT p.provider FROM hybrid_providers p JOIN hybrid_account_providers a USING(provider) WHERE p.enabled=1 AND a.enabled=1 AND a.account_id IN ('personal','university')")}
    except (OSError,sqlite3.Error):
        return {'observed_at':now,'state':'unreachable','active':[],'reason':'model_status_unavailable'}
    # A reachable API alone does not prove an idle, healthy processing loop.
    # Long inference is independently evidenced by a current durable lease.
    fresh=not enabled or any(v.get('state')=='running' and now-float(v.get('heartbeat_at',0))<90 for p,v in lanes.items() if p in enabled)
    if enabled and all(lanes.get(p,{}).get('state')=='stopped' for p in enabled):
        state='stopped';active=[]
    else:
        state='running' if active else 'idle' if fresh else 'unreachable'
    return {'observed_at':now,'state':state,'active':active,
            'reason':None if state!='unreachable' else 'worker_heartbeat_stale'}


@never_cache
@require_GET
def status(request):
    if not authorized(request.headers.get('Authorization','')):
        return JsonResponse({'detail':'Monitor authorization required'},status=401)
    return JsonResponse(snapshot())
