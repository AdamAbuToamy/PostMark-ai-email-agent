"""Durable complete-catalog review receipts; existing merge gates own publication."""
import json,time
from email_agent.application.catalog_review import CONTRACT,SYSTEM
from email_agent.application.semantic_mail import digest
from email_agent.infrastructure.database.root_consolidation_store import purpose_revision,propose,definition

class CatalogReviewStore:
 def __init__(self,evidence):
  self.evidence,self.semantic=evidence,evidence.semantic
  with self.semantic.connect() as db,db:
   db.execute("CREATE TABLE IF NOT EXISTS tag_published_catalog_reviews(account_id TEXT PRIMARY KEY,revision TEXT NOT NULL,attempts INTEGER NOT NULL,due REAL NOT NULL,complete INTEGER NOT NULL,result TEXT)")
   db.execute("CREATE TABLE IF NOT EXISTS tag_catalog_review_requests(account_id TEXT,stage TEXT,status TEXT NOT NULL,result TEXT,updated_at REAL NOT NULL,PRIMARY KEY(account_id,stage))")
 def context(self,account):
  context=self.evidence.context(account)
  context['catalog_review_id']=self.semantic.rebuild(account)
  context['roots']=[r for r in context['roots'] if r['state']=='published']
  roots={r['id']:r for r in context['roots']}
  rejected=[]
  with self.semantic.connect() as db:
   tentative=[];reserved=[]
   for proposal in db.execute("SELECT status,payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('validation_pending','suggested','approved') AND json_extract(payload,'$.action')='merge_roots'",(account,)):
    plan=json.loads(proposal['payload'])
    if plan.get('review_id')!=context['catalog_review_id']:continue
    if proposal['status'] in ('approved','validation_pending') or not set(plan['merge_roots'])<=set(roots):reserved.append([id for id in plan['merge_roots'] if id in roots])
    else:tentative.append(dict(root_ids=plan['merge_roots'],name=plan['name'],scope=plan['merge_scope']))
   context['pending_root_merges']=reserved
   context['proposed_root_merges']=tentative
   for receipt in db.execute("SELECT p.id,p.payload,v.reason FROM semantic_taxonomy_proposals p JOIN tag_merge_validations v ON v.proposal_id=p.id AND v.fingerprint=p.fingerprint WHERE p.account_id=? AND p.status='superseded' AND v.accepted=0 ORDER BY v.updated_at DESC LIMIT 32",(account,)):
    plan=json.loads(receipt['payload'])
    from email_agent.application.merge_review import REVIEW_CONTRACT
    if plan.get('review_id')!=context['catalog_review_id'] or plan.get('merge_review_contract')!=REVIEW_CONTRACT:continue
    audit=db.execute("SELECT after_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='ai_merge_compatibility' ORDER BY id DESC LIMIT 1",(receipt['id'],)).fetchone()
    if not audit or json.loads(audit[0]).get('review_contract')!=REVIEW_CONTRACT:continue
    if all(r['id'] in roots and definition(r)==definition(roots[r['id']]) for r in plan.get('expected_roots',[])):
     rejected.append(dict(root_ids=plan['merge_roots'],scope=plan['merge_scope'],reason=receipt['reason']))
  context['independent_rejections']=rejected
  return context
 @staticmethod
 def revision(context):
  return digest([CONTRACT,SYSTEM,context.get('catalog_review_id'),sorted((r['id'],r['name'],r['scope'],purpose_revision(r),r.get('support',0)>=3) for r in context['roots']),sorted(sorted(pair) for pair in context.get('pending_root_merges',[])),sorted(sorted(pair) for pair in context.get('rejected_root_merges',[])),context.get('independent_rejections',[]),sorted(context.get('proposed_root_merges',[]),key=lambda p:sorted(p['root_ids']))])
 def pending(self,account):
  if not self.evidence.active(account):return None
  context=self.context(account);reserved={id for pair in context.get('pending_root_merges',[]) for id in pair}
  if sum(r.get('support',0)>=3 and r['id'] not in reserved for r in context['roots'])<2:return None
  available={r['id'] for r in context['roots'] if r.get('support',0)>=3 and r['id'] not in reserved}
  if any(available<=set(p['root_ids']) for p in context.get('proposed_root_merges',[])):return None
  revision=self.revision(context)
  with self.semantic.connect() as db:
   row=db.execute('SELECT * FROM tag_published_catalog_reviews WHERE account_id=?',(account,)).fetchone()
   if row and (row['due']>time.time() or row['revision']==revision and (row['complete'] or row['attempts']>=2)):return None
  return dict(context=context,revision=revision,generation=row['attempts'] if row and row['revision']==revision else 0,validation_issue=json.loads(row['result'] or '{}').get('validation_issue') if row and row['revision']==revision else None)
 def reserve(self,account,revision):
  with self.semantic.connect() as db,db:
   db.execute('BEGIN IMMEDIATE')
   row=db.execute('SELECT * FROM tag_published_catalog_reviews WHERE account_id=?',(account,)).fetchone()
   if row and (row['due']>time.time() or row['revision']==revision and (row['complete'] or row['attempts']>=2)):return False
   db.execute('INSERT INTO tag_published_catalog_reviews VALUES(?,?,1,?,0,NULL) ON CONFLICT(account_id) DO UPDATE SET attempts=CASE WHEN revision=excluded.revision THEN attempts+1 ELSE 1 END,revision=excluded.revision,due=excluded.due,complete=0,result=NULL',(account,revision,time.time()+90))
   return True
 def save(self,account,row,merges,reason,attempt_id,assessments=None,validation_issue=None):
  current=self.context(account)
  if self.revision(current)!=row['revision']:return False
  ids=[];roots={r['id']:r for r in row['context']['roots']}
  for merge in merges:ids.append(propose(self.evidence,account,merge,roots,attempt_id))
  with self.semantic.connect() as db,db:
   return bool(db.execute('UPDATE tag_published_catalog_reviews SET result=? WHERE account_id=? AND revision=?',(json.dumps(dict(proposals=ids,reason=reason,attempt_id=attempt_id,root_assessments=assessments or [],validation_issue=validation_issue)),account,row['revision'])).rowcount)
 def reject(self,account,revision,reason):
  with self.semantic.connect() as db,db:db.execute('UPDATE tag_published_catalog_reviews SET result=? WHERE account_id=? AND revision=?',(json.dumps(dict(validation_issue=reason)),account,revision))
 def failure_states(self,account,since_attempt):
  with self.semantic.connect() as db:
   return tuple(r[0] for r in db.execute("SELECT error FROM hybrid_attempts WHERE account_id=? AND id>? AND status='failed' ORDER BY id",(account,since_attempt)))
 def deferred(self,account):
  with self.semantic.connect() as db:
   row=db.execute("SELECT due,complete,attempts FROM tag_published_catalog_reviews WHERE account_id=?",(account,)).fetchone()
   return bool(row and not row["complete"] and row["attempts"]<2 and row["due"]>time.time())
 def finish(self,account,revision,complete,attempted=True,transport_failed=False):
  with self.semantic.connect() as db,db:db.execute('UPDATE tag_published_catalog_reviews SET due=?,complete=?,attempts=MAX(0,attempts-?) WHERE account_id=? AND revision=?',(time.time()+(60 if attempted else 3),int(complete),int(not attempted or transport_failed),account,revision))

 def enqueue(self,account,stage):
  if account not in ('personal','university') or stage not in ('catalog','validation'):raise ValueError('Invalid explicit catalog review')
  with self.semantic.connect() as db,db:
   return bool(db.execute("INSERT INTO tag_catalog_review_requests VALUES(?,?,'pending',NULL,?) ON CONFLICT(account_id,stage) DO UPDATE SET status='pending',result=NULL,updated_at=excluded.updated_at WHERE tag_catalog_review_requests.status!='pending'",(account,stage,time.time())).rowcount)
 def pending_request(self,account):
  with self.semantic.connect() as db:
   row=db.execute("SELECT stage FROM tag_catalog_review_requests WHERE account_id=? AND status='pending' AND updated_at<=? ORDER BY CASE stage WHEN 'catalog' THEN 0 ELSE 1 END LIMIT 1",(account,time.time())).fetchone()
   return row['stage'] if row else None
 def defer_request(self,account,stage,seconds=30):
  with self.semantic.connect() as db,db:db.execute("UPDATE tag_catalog_review_requests SET updated_at=? WHERE account_id=? AND stage=? AND status='pending'",(time.time()+seconds,account,stage))
 def finish_request(self,account,stage,result):
  with self.semantic.connect() as db,db:db.execute("UPDATE tag_catalog_review_requests SET status='done',result=?,updated_at=? WHERE account_id=? AND stage=? AND status='pending'",(json.dumps(result),time.time(),account,stage))
 def requests(self,account):
  with self.semantic.connect() as db:return [dict(r)|{'result':json.loads(r['result']) if r['result'] else None} for r in db.execute('SELECT stage,status,result,updated_at FROM tag_catalog_review_requests WHERE account_id=? ORDER BY stage',(account,))]
