"""Read-only action queues and honest provider retry times; never runs AI/Gmail."""
import time
from email_agent.application.excluded_mail_review import VERSION

class MailActionQueueStatus:
 def __init__(self,semantic,recovery,registry):self.semantic,self.recovery,self.registry=semantic,recovery,registry
 def read(self,account):
  now=time.time()
  with self.semantic.connect() as db:
   policy=db.execute('SELECT enabled,due FROM excluded_review_policy WHERE account_id=?',(account,)).fetchone()
   automation=db.execute('SELECT enabled FROM automation_accounts WHERE account_id=?',(account,)).fetchone()
   cleanup=db.execute('SELECT enabled,mode,revision FROM cleanup_policy WHERE account_id=?',(account,)).fetchone()
   pending=db.execute("""SELECT COUNT(*) FROM messages m JOIN message_content_state c USING(account_id,message_id)
    LEFT JOIN excluded_mail_reviews x USING(account_id,message_id) LEFT JOIN message_list_headers h USING(account_id,message_id)
    WHERE m.account_id=? AND m.labels_known=1 AND c.status='complete'
    AND EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('SPAM','TRASH'))
    AND (x.message_id IS NULL OR x.version!=? OR x.updated_at<? OR x.content_digest IS NOT c.digest OR x.subject IS NOT m.subject OR x.sender IS NOT m.sender OR x.labels_json IS NOT m.label_ids OR x.headers_json IS NOT COALESCE(h.headers,'{}'))""",(account,VERSION,now-86400)).fetchone()[0]
   restore=sum(1 for _ in self.recovery._candidates(db,account))
   valid_restore_ids={v['message_id'] for v in self.recovery._candidates(db,account,True)}
   retries=[v['next_check'] for v in db.execute("SELECT message_id,next_check FROM mail_recovery_attempts WHERE account_id=? AND status='retry' AND next_check>?",(account,now)) if v['message_id'] in valid_restore_ids]
   trash_retry=db.execute("SELECT MIN(COALESCE(json_extract(detail,'$.retry_at'),0)) FROM cleanup_items WHERE account_id=? AND status='queued' AND revision=?",(account,cleanup['revision'] if cleanup else '')).fetchone()[0]
   queued=db.execute("SELECT COUNT(*) FROM cleanup_items WHERE account_id=? AND status='queued' AND revision=?",(account,cleanup['revision'] if cleanup else '')).fetchone()[0]
   verification=db.execute("SELECT COUNT(*) FROM mail_recovery_attempts WHERE account_id=? AND status IN ('uncertain','needs_review')",(account,)).fetchone()[0]
   trash_verification=db.execute("SELECT COUNT(*) FROM cleanup_items WHERE account_id=? AND status IN ('running','uncertain')",(account,)).fetchone()[0]
   held=db.execute("SELECT COUNT(*),MIN(retry.retry_at) FROM excluded_review_retries retry JOIN messages m USING(account_id,message_id) JOIN message_content_state c USING(account_id,message_id) WHERE retry.account_id=? AND retry.content_digest IS c.digest AND retry.retry_at>? AND EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('SPAM','TRASH'))",(account,now)).fetchone()
   health=[dict(v) for v in db.execute('SELECT * FROM hybrid_health')]
  allowed=[m for m in self.registry.candidates(account) if m.free and m.provider not in ('gemini','openai') and m.structured and m.generation and m.validated]
  ready=any(self.registry.healthy(m.provider,m.model) and self.registry.capacity(m.provider) for m in allowed)
  busy=any(self.registry.healthy(m.provider,m.model) for m in allowed) and not ready
  resumes=[]
  for model in allowed:
   rows=[h for h in health if h['provider']==model.provider and h['model'] in (model.model,'*')]
   if any(h['disabled'] for h in rows):continue
   until=max((h['until'] for h in rows),default=0)
   if until>now:resumes.append(until)
  on=bool(automation and automation['enabled'])
  state='paused' if not on or not policy or not policy['enabled'] else 'ready' if ready else 'busy' if busy else 'waiting_provider'
  retry=max(now,policy['due']) if state=='ready' else min(resumes) if state=='waiting_provider' and resumes else None
  if pending and held[0]>=pending and state in ('ready','busy'):
   state='waiting_review_retry';retry=max(policy['due'],held[1])
  elif state=='waiting_provider' and retry is not None and pending and held[0]>=pending:retry=max(retry,held[1])
  enabled=self.recovery.policy(account)['enabled']
  return dict(observed_at=now,daily_review_cap=None,review=dict(pending=pending,state=state,next_attempt_at=retry),
   restore=dict(queued=restore+len(retries),state=('waiting_gmail_retry' if not restore and retries else 'queued') if on and enabled else 'paused',next_attempt_at=min(retries) if not restore and retries else None,needs_verification=verification),
   trash=dict(queued=queued,needs_verification=trash_verification,state=('waiting_gmail_retry' if trash_retry and trash_retry>now else 'queued') if on and cleanup and cleanup['enabled'] and cleanup['mode']=='automatic' else 'paused',next_attempt_at=trash_retry if trash_retry and trash_retry>now else None),
   time_is_retry_not_guaranteed_transfer=True)
