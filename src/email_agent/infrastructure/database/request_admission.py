"""Admission from recorded, sanitized provider facts; never grants permission."""
import json
import time
import math

def failures(store,model):
    with store.connect() as db:
        binding=store._task_key(db,model,'')
        rows=db.execute("""SELECT a.task_key,a.error,a.finished_at,d.payload FROM hybrid_attempts a
            JOIN hybrid_attempt_diagnostics d ON d.attempt_id=a.id
            WHERE a.provider=? AND a.model=? AND a.created_at>? AND a.status='failed'
            AND a.error IN ('provider_rate_limited','provider_request_rejected','context_exceeded')
            ORDER BY a.id DESC LIMIT 16""",(model.provider,model.model,time.time()-86400)).fetchall()
    for row in rows:
        if not isinstance(row['task_key'],str):continue
        suffix=row['task_key'].split('#retry',1)[0]
        if not suffix.endswith(binding):continue
        try:detail=json.loads(row['payload'])
        except (ValueError,TypeError):continue
        if isinstance(detail,dict):yield row,detail

def reported_token_capacity(detail):
    if not isinstance(detail,dict):return None
    context=detail.get('context')
    if not isinstance(context,dict) or detail.get('http_status')!=413 or context.get('type')!='tokens' or context.get('code')!='rate_limit_exceeded' or context.get('limit_window')!='minute':return None
    headers=context.get('quota_headers')
    try:limit=int(headers.get('x-ratelimit-limit-tokens','0')) if isinstance(headers,dict) else 0
    except (TypeError,ValueError):return None
    return limit if limit>0 else None

def capacity(store,model,bound):
    for _,detail in failures(store,model):
        limit=reported_token_capacity(detail)
        # Same conservative UTF-8 bound as context admission, not a token guess.
        if limit and limit<bound+model.output_limit:return False
    return True

def admitted(store,model,contract):
    for row,detail in failures(store,model):
        context=detail.get('context')
        if detail.get('http_status')==400 and row['error']=='provider_request_rejected' and isinstance(context,dict) and context.get('request_contract')==contract and (row['finished_at'] or 0)>time.time()-3600:return False
    return True

def repair_mixed_streaks(store):
    """Repair only demonstrated mixed outage counters; quota/auth circuits are untouched."""
    with store.connect() as db:
        rows=db.execute("SELECT * FROM hybrid_health WHERE model!='*' AND disabled=0 AND failures>1 AND last_error IN ('network_unavailable','provider_unavailable')").fetchall()
        for health in rows:
            if type(health['failures']) is not int or type(health['until']) not in (int,float) or not math.isfinite(health['until']):continue
            attempts=db.execute("""SELECT a.id,a.status,a.error,a.finished_at,d.payload FROM hybrid_attempts a
                LEFT JOIN hybrid_attempt_diagnostics d ON d.attempt_id=a.id
                WHERE a.provider=? AND a.model=? ORDER BY a.id DESC LIMIT 32""",(health['provider'],health['model'])).fetchall()
            streak=0;boundary=False
            for attempt in attempts:
                if attempt['status']!='failed' or attempt['error']!=health['last_error']:
                    boundary=True;break
                streak+=1
            if not boundary or not 0<streak<health['failures']:continue
            finished=attempts[0]['finished_at']
            if type(finished) not in (int,float) or not math.isfinite(finished):continue
            try:detail=json.loads(attempts[0]['payload'] or '{}')
            except (ValueError,TypeError):continue
            retry=detail.get('retry_after') if isinstance(detail,dict) else None
            wait=float(retry) if type(retry) in (int,float) and 0<retry<=86400 else min(3600,30*2**min(streak,7))
            until=finished+wait
            if until>=health['until']:continue
            changed=db.execute("UPDATE hybrid_health SET failures=?,until=? WHERE provider=? AND model=? AND last_error=? AND failures=? AND until=?",(streak,until,health['provider'],health['model'],health['last_error'],health['failures'],health['until'])).rowcount
            if changed:db.execute("INSERT INTO hybrid_events(event,provider,model,detail) VALUES('failure_streak_repaired',?,?,?)",(health['provider'],health['model'],json.dumps(dict(previous_failures=health['failures'],failures=streak,previous_retry_at=health['until'],retry_at=until,reason='consecutive_failure_type_recount'))))
