"""Authoritative persisted inference activity shared by web, monitor and desktop."""
import json
import time
from email_agent.application.control_center import organization_state,waiting_detail,pending_reason


def task_label(key,tagged=False):
    for prefix,label in [('inbox-retention:','Reviewing Inbox retention'),('mailbox-review:','Reviewing Spam and Trash'),('tag-catalog-route:','Selecting relevant sections'),('root-review:','Reviewing category scopes and overlaps'),('merge-check:','Checking category merge'),('icons:','Choosing category icons')]:
        if key.startswith(prefix):return label
    return 'Analyzing mail and tags' if tagged else 'Planning sections' if key.startswith('group:') else 'Updating metadata' if key.startswith('metadata:') else 'Classifying'


def read_runtime(db,account,now,registry=None):
    if not db.in_transaction:db.execute('BEGIN')
    from email_agent.infrastructure.database.activity_scope import review_scope
    from email_agent.infrastructure.database.tag_store import enabled as tag_enabled
    scope,args,info=review_scope(db,account)
    # Legacy accounts retain their existing historical feed. Tag accounts use
    # exact current prompt provenance and the current review boundary.
    if not tag_enabled(db,account):scope,args='1',[]
    active=db.execute("SELECT a.id,a.account_id,a.provider,a.model,a.status,a.created_at,a.seconds,a.usage,a.error,a.task_key,a.worker_id,a.lease_until,(SELECT COUNT(*) FROM hybrid_attempt_messages am WHERE am.attempt_id=a.id AND am.account_id=a.account_id) message_count,(SELECT json_extract(e.detail,'$.reason') FROM hybrid_events e WHERE e.event='routing_selected' AND json_extract(e.detail,'$.attempt_id')=a.id ORDER BY e.id DESC LIMIT 1) routing_reason FROM hybrid_attempts a WHERE a.account_id=? AND a.status='running' AND COALESCE(NULLIF(a.lease_until,0),a.created_at+120)>? AND a.task_key NOT LIKE 'qual:%' AND a.task_key NOT LIKE 'probe:%' AND a.task_key NOT LIKE 'eval:%' AND ("+scope+") ORDER BY a.id DESC",(account,now,*args)).fetchall()
    on=db.execute('SELECT a.enabled AND COALESCE(p.enabled,0) FROM automation_accounts a LEFT JOIN local_organization_policy p USING(account_id) WHERE a.account_id=?',(account,)).fetchone()
    if tag_enabled(db,account):return read_tag_runtime(db,account,now,active,bool(on and on[0]),info,registry)
    # Per-message timestamps must not expand a light status read into thousands
    # of Python rows. Preserve the exact expiry boundary and earliest retry.
    rows=db.execute("""SELECT t.status,r.reason_code,
        MIN(CASE WHEN r.resume_at>? THEN r.resume_at END) resume_at,
        CASE WHEN r.checked_at>0 AND r.checked_at>=? THEN ? END checked_at,COUNT(*) n
        FROM hybrid_tasks t LEFT JOIN hybrid_routing r USING(account_id,message_id)
        WHERE t.account_id=? AND t.status NOT IN ('classified','analyzed_other')
        GROUP BY t.status,r.reason_code,COALESCE(r.resume_at>?,0),COALESCE(r.checked_at>0 AND r.checked_at>=?,0)""",
        (now,now-60,now,account,now,now-60)).fetchall()
    reasons={};resumes=[]
    for row in rows:
        code=pending_reason(row['status'],row['reason_code'],row['resume_at'],row['checked_at'],now)
        reasons[code]=reasons.get(code,0)+row['n']
        if code=='provider_cooldown' and row['resume_at']>now:resumes.append(row['resume_at'])
    state=organization_state(bool(on and on[0]),active,sum(reasons.values()),reasons)
    waits=[dict(r) for r in db.execute("SELECT h.provider,h.model,COALESCE(h.last_error,'provider_cooldown') reason,h.until retry_at FROM hybrid_health h JOIN hybrid_providers p USING(provider) JOIN hybrid_account_providers a USING(provider) WHERE a.account_id=? AND a.enabled=1 AND p.enabled=1 AND h.until>? AND h.disabled=0 ORDER BY h.until,h.provider",(account,now))]
    detail=waiting_detail(state,reasons,resumes,active)
    network=[w for w in waits if w['reason']=='network_unavailable']
    if not active and state=='Rate limited' and network:
        state='Waiting for provider'
        detail=dict(code='network_unavailable',summary='Provider connection interrupted; queued mail is preserved',retry_at=min(w['retry_at'] for w in network))
    return dict(active=[SQLiteActivityStore.active_run(r) for r in active],state=state,queued=sum(reasons.values()),waiting_reasons=reasons,wait_detail=detail,provider_waits=waits)


class SQLiteActivityStore:
    def __init__(self,work,registry=None):self.work,self.registry=work,registry

    def activity(self,account,light=False,include_mail=False):
        now=time.time()
        with self.work.connect() as db:
            runtime=read_runtime(db,account,now,self.registry)
            from email_agent.infrastructure.database.activity_scope import review_scope
            scope,args,info=review_scope(db,account)
            if not info["policy"]:scope,args="1",[]
            if include_mail:runtime['mail_activity']=self.mail_activity(db,account,now,{r['id'] for r in runtime['active']})
            if light:
                completed=db.execute("SELECT COUNT(*),MAX(finished_at) FROM hybrid_attempts a WHERE account_id=? AND +status='done' AND task_key NOT LIKE 'qual:%' AND task_key NOT LIKE 'probe:%' AND task_key NOT LIKE 'eval:%' AND created_at>=? AND ("+scope+")",(account,now-3600,*args)).fetchone()
                return dict(runtime,completed_1h=completed[0],last_successful_inference=completed[1],refreshed_at=time.time())
            attempts=db.execute("SELECT id,provider,model,status,created_at,finished_at,seconds,usage,error,task_key FROM hybrid_attempts a WHERE account_id=? AND task_key NOT LIKE 'qual:%' AND task_key NOT LIKE 'probe:%' AND task_key NOT LIKE 'eval:%' AND ("+scope+") ORDER BY id DESC LIMIT 25",(account,*args)).fetchall()
            events=db.execute("SELECT event,detail FROM hybrid_events WHERE account_id=? AND event IN ('inference_finished','organization_verified') ORDER BY id DESC LIMIT 200",(account,)).fetchall()
            completed=db.execute("SELECT COUNT(*),MAX(created_at) FROM hybrid_attempts a WHERE account_id=? AND +status='done' AND task_key NOT LIKE 'qual:%' AND task_key NOT LIKE 'probe:%' AND task_key NOT LIKE 'eval:%' AND created_at>=? AND ("+scope+")",(account,now-3600,*args)).fetchone()
            last=db.execute("SELECT id,created_at,finished_at FROM hybrid_attempts a WHERE account_id=? AND +status='done' AND task_key NOT LIKE 'qual:%' AND task_key NOT LIKE 'probe:%' AND task_key NOT LIKE 'eval:%' AND ("+scope+") ORDER BY id DESC LIMIT 1",(account,*args)).fetchone()
        finish={};verified={}
        for e in events:
            d=json.loads(e['detail']);target=finish if e['event']=='inference_finished' else verified
            target.setdefault(d['attempt_id'],d)
        history=[];active_ids={r['id'] for r in runtime['active']}
        for r in attempts:
            status='processing' if r['status']=='running' and r['id'] in active_ids else 'interrupted' if r['status']=='running' else 'succeeded' if r['status']=='done' else 'failed' if r['status']=='failed' else 'interrupted' if r['status']=='interrupted' else 'waiting'
            usage=json.loads(r['usage'] or '{}');end=r['finished_at'] or finish.get(r['id'],{}).get('finished_at');saved=verified.get(r['id'],{})
            history.append(dict(id=r['id'],provider=r['provider'],model=r['model'],account=account,task=task_label(r['task_key'],bool(info['policy'])),started_at=r['created_at'],finished_at=end,duration=r['seconds'],result=status,category_changes=saved.get('category_changes'),organization_verified=saved.get('verified'),input_tokens=usage.get('prompt_tokens'),output_tokens=usage.get('output_tokens'),cost_usd=finish.get(r['id'],{}).get('cost_usd',0 if r['provider']=='ollama' else None)))
        return dict(runtime,history=history,completed_1h=completed[0],last_successful_inference=(last['finished_at'] or finish.get(last['id'],{}).get('finished_at')) if last else None,refreshed_at=now)


    def mail_activity(self,db,account,now,active_ids):
        """Opt-in local previews and committed outcomes, never hidden reasoning.

        No mail preview is written to activity events or response caches. A
        successful provider response is distinct from verified/persisted output.
        """
        from email_agent.infrastructure.database.activity_scope import review_scope
        scope,args,info=review_scope(db,account)
        if not info['policy']:scope,args='1',[]
        attempts=db.execute("SELECT a.id,a.provider,a.model,a.status,a.error,a.task_key,a.created_at,a.finished_at,a.seconds,d.payload diagnostic_json FROM hybrid_attempts a LEFT JOIN hybrid_attempt_diagnostics d ON d.attempt_id=a.id WHERE a.account_id=? AND task_key NOT LIKE 'qual:%' AND task_key NOT LIKE 'probe:%' AND task_key NOT LIKE 'eval:%' AND ("+scope+") ORDER BY id DESC LIMIT 4",(account,*args)).fetchall()
        categories=self.work.path.parent/'categories.db'
        catalog={}
        if categories.is_file():
            db.execute('ATTACH DATABASE ? AS activity_taxonomy',(str(categories),))
            catalog={r['id']:r['name'] for r in db.execute("SELECT id,name FROM activity_taxonomy.categories c WHERE NOT EXISTS(SELECT 1 FROM activity_taxonomy.local_category_accounts s WHERE s.category_id=c.id) OR EXISTS(SELECT 1 FROM activity_taxonomy.local_category_accounts s WHERE s.category_id=c.id AND s.account_id=?)",(account,))}
        feed=[]
        for attempt in attempts:
            event=db.execute("SELECT detail,created_at FROM hybrid_events WHERE account_id=? AND event='organization_verified' AND json_extract(detail,'$.attempt_id')=? ORDER BY id DESC LIMIT 1",(account,attempt['id'])).fetchone()
            result=json.loads(event['detail']) if event else None
            phase='analyzing' if attempt['id'] in active_ids else 'saved' if result and result.get('verified') else 'waiting_context' if result and result.get('deferred_reason')=='collection_navigation_required' else 'needs_evidence' if result else 'validating' if attempt['status']=='done' else 'interrupted' if attempt['status']=='running' else 'failed' if attempt['status']=='failed' else 'interrupted'
            route=db.execute("SELECT detail FROM hybrid_events WHERE account_id=? AND event='routing_selected' AND json_extract(detail,'$.attempt_id')=? ORDER BY id DESC LIMIT 1",(account,attempt['id'])).fetchone()
            provenance=json.loads(route['detail']) if route else {}
            targets=provenance.get('target_message_ids')
            if targets is None and result and result.get('message_id'):targets=[result['message_id']]
            if targets is None and provenance.get('task_role') in ('primary','review'):
                count=db.execute('SELECT COUNT(*) FROM hybrid_attempt_messages WHERE attempt_id=? AND account_id=?',(attempt['id'],account)).fetchone()[0]
                if count>1:targets=[]  # Legacy trace cannot distinguish target from context.
            target_filter=json.dumps(targets) if isinstance(targets,list) else None
            linked=db.execute("""SELECT m.message_id,m.subject,m.sender,b.body_text,h.headers,c.status content_status,a.category_id,a.source assignment_source,f.payload semantic_json,f.input_fingerprint,f.updated_at
                FROM hybrid_attempt_messages l JOIN hybrid_attempts request ON request.id=l.attempt_id AND request.account_id=l.account_id
                JOIN messages m USING(account_id,message_id) LEFT JOIN message_search_content b USING(account_id,message_id)
                LEFT JOIN message_list_headers h USING(account_id,message_id) LEFT JOIN message_content_state c USING(account_id,message_id)
                LEFT JOIN message_category_assignments a USING(account_id,message_id) LEFT JOIN semantic_frames f USING(account_id,message_id)
                WHERE l.attempt_id=? AND l.account_id=? AND (? IS NULL OR m.message_id IN (SELECT value FROM json_each(?))) ORDER BY m.message_id LIMIT 3""",(attempt['id'],account,target_filter,target_filter)).fetchall()
            messages=[]
            for row in linked:
                summary=None;decision=None;evidence=[]
                frame=json.loads(row['semantic_json'] or '{}')
                if result:
                    audit=db.execute("SELECT before_json,after_json FROM classification_audit WHERE account_id=? AND message_id=? AND created_at>=datetime(?,'unixepoch') AND created_at<=? AND json_extract(after_json,'$.source')='automatic' ORDER BY id DESC LIMIT 1",(account,row['message_id'],attempt['created_at'],event['created_at'])).fetchone()
                    if result.get('verified') and audit and (not info['policy'] or result.get('category_changes')):
                        before=json.loads(audit['before_json'] or '{}');value=json.loads(audit['after_json']);id=value.get('category_id');decision=dict(category_id=id,category_name=catalog.get(id,id),changed=before.get('category_id')!=id)
                    from email_agent.application.semantic_organizer import row_fingerprint
                    current=dict(account_id=account,message_id=row['message_id'],subject=row['subject'],sender=row['sender'],body=row['body_text'] or '',headers=json.loads(row['headers'] or '{}'),decision=dict(source=row['assignment_source'],category_id=row['category_id']))
                    own=frame.get('provider',frame.get('source'))==attempt['provider'] and frame.get('model')==attempt['model']
                    in_window=row['updated_at'] and row['updated_at']<=event['created_at']
                    if result.get('verified') and own and in_window and row['input_fingerprint']==row_fingerprint(current):
                        summary=str(frame.get('primary_intent') or '')[:240]
                        evidence=[dict(quote=str(item.get('quote',''))[:180]) for item in frame.get('evidence',[]) if item.get('field')=='excerpt'][:2]
                        if decision is None and not result.get('category_changes') and not info['policy']:
                            id=row['category_id'];decision=dict(category_id=id,category_name=catalog.get(id,id),changed=False)
                messages.append(dict(id=row['message_id'],subject=(row['subject'] or 'No subject')[:240],preview=(row['body_text'] or '')[:600],preview_kind='current_email_preview',body_complete=row['content_status']=='complete',summary=summary,evidence=evidence,decision=decision))
            error_code=attempt['error'] if attempt['status']=='failed' else None
            from email_agent.infrastructure.database.request_admission import reported_token_capacity
            try:diagnostic=json.loads(attempt['diagnostic_json'] or '{}')
            except (ValueError,TypeError):diagnostic={}
            if error_code=='provider_rate_limited' and reported_token_capacity(diagnostic):error_code='context_exceeded'
            feed.append(dict(id=attempt['id'],account=account,provider=attempt['provider'],model=attempt['model'],phase=phase,started_at=attempt['created_at'],finished_at=attempt['finished_at'],duration=attempt['seconds'],saved_at=event['created_at'] if event else None,verified=bool(result and result.get('verified')),category_changes=result.get('category_changes') if result else None,error_code=error_code,messages=messages))
        return feed

    @staticmethod
    def active_run(r,tagged=False):
        return dict(id=r['id'],account=r['account_id'],provider=r['provider'],model=r['model'],message_count=r['message_count'],task_id=r['id'],worker_id=r['worker_id'],routing_reason=r['routing_reason'],lease_until=r['lease_until'] or r['created_at']+120,started_at=r['created_at'],result='processing',task=task_label(r['task_key'],tagged))


def read_tag_runtime(db,account,now,active,on,info,registry=None):
    from email_agent.infrastructure.database.tag_store import tag_progress,SQLiteTagStore
    from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore
    from email_agent.application.control_center import tag_runtime_state
    review=tag_progress(db,account)['review']
    counts=dict(ready=review['needs_primary'],waiting_body=review['needs_body'],awaiting_approval=review['awaiting_approval'],collecting_evidence=review['awaiting_category'],needs_review=review['needs_review'])
    registry=registry or SQLiteHybridStore(next(r[2] for r in db.execute('PRAGMA database_list') if r[1]=='main'))
    waits=[dict(r) for r in db.execute("SELECT h.provider,h.model,COALESCE(h.last_error,'provider_cooldown') reason,h.until retry_at FROM hybrid_health h JOIN hybrid_providers p USING(provider) JOIN hybrid_account_providers a USING(provider) WHERE a.account_id=? AND a.enabled=1 AND p.enabled=1 AND h.until>? AND h.disabled=0",(account,now))]
    contract=SQLiteTagStore.contract_key()
    waits.extend(dict(r) for r in db.execute("""SELECT h.provider,h.model,'invalid_analysis_contract' reason,h.until retry_at FROM tag_contract_health h JOIN hybrid_models m USING(provider,model) JOIN hybrid_providers p USING(provider) JOIN hybrid_account_providers a USING(provider) LEFT JOIN hybrid_credential_revisions c USING(provider)
        WHERE a.account_id=? AND a.enabled=1 AND p.enabled=1 AND h.contract=? AND h.fingerprint=COALESCE(json_extract(m.payload,'$.fingerprint'),'') AND h.revision=COALESCE(c.revision,0) AND h.until>?""",(account,contract,now)))
    blocked={(w['provider'],w['model']) for w in waits if w['reason']=='invalid_analysis_contract'}
    candidates=registry.candidates(account)
    if registry.preference(account)=='local':candidates=[m for m in candidates if m.provider=='ollama']
    keys={(m.provider,m.model) for m in candidates};providers={m.provider for m in candidates}
    waits=[w for w in waits if (w['provider'],w['model']) in keys or w['model']=='*' and w['provider'] in providers]
    healthy=[m for m in candidates if m.generation and m.structured and registry.healthy(m.provider,m.model) and (m.provider,m.model) not in blocked]
    availability='ready' if any(registry.capacity(m.provider) for m in healthy) else 'busy' if healthy else 'cooldown' if waits else 'unavailable'
    retry=min((w['retry_at'] for w in waits),default=None) if availability=='cooldown' else None
    runs=[SQLiteActivityStore.active_run(r,tagged=True) for r in active]
    state,detail=tag_runtime_state(on,runs,counts,availability,retry)
    reasons={key:value for key,value in counts.items() if value}
    if counts['ready'] and availability!='ready':reasons.pop('ready',None);reasons[{'busy':'provider_busy','cooldown':'provider_cooldown','unavailable':'awaiting_model'}[availability]]=counts['ready']
    return dict(active=runs,state=state,queued=sum(counts.values()),waiting_reasons=reasons,wait_detail=detail,provider_waits=waits,model_availability=availability,**info,message_counts=dict(analyzed=review['analyzed'],assigned=review['assigned'],total=review['total'],**counts))
