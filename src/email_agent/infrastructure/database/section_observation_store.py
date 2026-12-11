"""Bounded per-message AI evidence index; selection hints never assign mail."""
import json,time
from collections import defaultdict
from email_agent.application.semantic_mail import digest
from email_agent.domain.navigation import ancestry

class SectionObservationStore:
 def __init__(self,store):self.store=store
 def initialize(self,db):
  db.execute("""CREATE TABLE IF NOT EXISTS section_fact_observations(
   account_id TEXT NOT NULL,message_id TEXT NOT NULL,root_id TEXT NOT NULL,root_scope TEXT NOT NULL,
   review_id TEXT,contract TEXT NOT NULL,input_fingerprint TEXT NOT NULL,
   relationship_name TEXT,relationship_key TEXT,purpose_name TEXT NOT NULL,purpose_key TEXT NOT NULL,
   assertion TEXT NOT NULL,evidence TEXT NOT NULL,observed_at REAL NOT NULL,
   PRIMARY KEY(account_id,message_id))""")
  db.execute('CREATE INDEX IF NOT EXISTS section_fact_pool ON section_fact_observations(account_id,root_id,review_id,contract,relationship_key,purpose_key)')
 def record(self,account,root,boundary,rows,observations,contract):
  mapped={'m'+str(i):row for i,row in enumerate(rows)};review=self.store.rebuild(account)
  with self.store.connect() as db,db:
   self.initialize(db)
   for item in observations:
    row=mapped[item['id']];purpose=item['current_action'].strip() if item['current_action'] else None
    relationship=item['relationship'].strip() if item['relationship'] else None
    if not purpose:continue
    values=(account,row['message_id'],root,digest(boundary),review,contract,row['input_fingerprint'],relationship,relationship.casefold() if relationship else None,purpose,purpose.casefold(),item['assertion'],item['evidence'].split(':',1)[1],time.time())
    db.execute("""INSERT INTO section_fact_observations
     SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,? WHERE EXISTS(
      SELECT 1 FROM semantic_frames f JOIN message_category_assignments a USING(account_id,message_id)
      WHERE f.account_id=? AND f.message_id=? AND f.input_fingerprint=?
       AND json_extract(f.payload,'$.dimensions.primary_category')=?
       AND json_extract(f.payload,'$.rebuild_id') IS ? AND a.source!='manual')
     ON CONFLICT(account_id,message_id) DO UPDATE SET
      root_id=excluded.root_id,root_scope=excluded.root_scope,review_id=excluded.review_id,
      contract=excluded.contract,input_fingerprint=excluded.input_fingerprint,
      relationship_name=excluded.relationship_name,relationship_key=excluded.relationship_key,
      purpose_name=excluded.purpose_name,purpose_key=excluded.purpose_key,
      assertion=excluded.assertion,evidence=excluded.evidence,observed_at=excluded.observed_at
     WHERE section_fact_observations.input_fingerprint!=excluded.input_fingerprint
      OR section_fact_observations.root_id!=excluded.root_id OR section_fact_observations.root_scope!=excluded.root_scope
      OR section_fact_observations.review_id IS NOT excluded.review_id OR section_fact_observations.contract!=excluded.contract
      OR section_fact_observations.relationship_key IS NOT excluded.relationship_key
      OR section_fact_observations.purpose_key!=excluded.purpose_key
      OR section_fact_observations.assertion!=excluded.assertion OR section_fact_observations.evidence!=excluded.evidence""",(*values,account,row['message_id'],row['input_fingerprint'],root,review))
 def current(self,account,root,boundary,rows,contract):
  from email_agent.application.semantic_organizer import row_fingerprint
  review=self.store.rebuild(account);ids=[r['message_id'] for r in rows]
  if not ids or len(ids)>4:return []
  with self.store.connect() as db:
   if not db.execute("SELECT 1 FROM sqlite_master WHERE name='section_fact_observations'").fetchone():return []
   records={r['message_id']:dict(r) for r in db.execute("""SELECT o.* FROM section_fact_observations o
    JOIN semantic_frames f USING(account_id,message_id) JOIN message_category_assignments a USING(account_id,message_id)
    WHERE o.account_id=? AND o.root_id=? AND o.root_scope=? AND o.review_id IS ? AND o.contract=?
     AND json_extract(f.payload,'$.dimensions.primary_category')=?
     AND a.source!='manual' AND a.status='classified' AND o.input_fingerprint=f.input_fingerprint
     AND json_extract(f.payload,'$.rebuild_id') IS ? AND json_extract(f.payload,'$.understood')=1
     AND json_extract(f.payload,'$.quality_verified')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL
     AND o.message_id IN ("""+','.join('?' for _ in ids)+')',(account,root,digest(boundary),review,contract,root,review,*ids))}
  out=[]
  for i,row in enumerate(rows):
   old=records.get(row['message_id'])
   if not old or old['input_fingerprint']!=row['input_fingerprint'] or old['input_fingerprint']!=row_fingerprint(row):continue
   alias='m'+str(i)
   out.append(dict(id=alias,current_action=old['purpose_name'],relationship=old['relationship_name'],assertion=old['assertion'],evidence=alias+':'+old['evidence']))
  return out

 def select(self,account,parent,catalog,revision,limit=4):
  from email_agent.application.section_structure import observation_contract
  from email_agent.application.semantic_organizer import row_fingerprint
  path=ancestry(parent['id'],catalog)
  if not path:return None
  root=path[0];review=self.store.rebuild(account)
  axis='relationship_key' if parent['kind']=='root' else 'purpose_key'
  with self.store.connect() as db:
   if not db.execute("SELECT 1 FROM sqlite_master WHERE name='section_fact_observations'").fetchone():return None
   records=[dict(r) for r in db.execute("""SELECT o.* FROM section_fact_observations o
    JOIN semantic_frames f USING(account_id,message_id)
    JOIN message_category_assignments a USING(account_id,message_id)
    JOIN messages m USING(account_id,message_id)
    JOIN message_content_state c USING(account_id,message_id)
    WHERE o.account_id=? AND o.root_id=? AND o.root_scope=? AND o.review_id IS ? AND o.contract=?
     AND o.input_fingerprint=f.input_fingerprint AND a.category_id=? AND a.source!='manual' AND a.status='classified'
     AND c.status='complete' AND json_extract(f.payload,'$.taxonomy_policy')='organic-taxonomy-3'
     AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.quality_verified')=1
     AND json_extract(f.payload,'$.analysis_reason') IS NULL AND json_extract(f.payload,'$.rebuild_id') IS ?
     AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))
    ORDER BY o.observed_at DESC,o.message_id""",(account,root['id'],digest(root['purpose']),review,observation_contract(),parent['id'],review))]
  buckets=defaultdict(list)
  for row in records:
   if row[axis]:buckets[row[axis]].append(row)
  ready=[]
  for label,items in buckets.items():
   if len(items)<3:continue
   key='section-evidence-pool:'+digest([account,review,parent['id'],revision,observation_contract(),axis,label])
   try:state=json.loads(self.store.cache(key) or '{}')
   except (ValueError,TypeError):state={}
   if not isinstance(state,dict):state={}
   seen=state.get('seen',{});seen=seen if isinstance(seen,dict) else {}
   unseen=[r for r in items if seen.get(r['message_id'])!=r['input_fingerprint']]
   if not unseen:continue
   chosen=(unseen+[r for r in items if r not in unseen])[:limit]
   context=digest(sorted((r['message_id'],r['input_fingerprint']) for r in chosen))
   due=state.get('due',0);due=due if isinstance(due,(float,int)) else 0
   if state.get('waiting_context')==context and due>time.time():continue
   checked=state.get('last_checked',0);checked=checked if isinstance(checked,(float,int)) else 0
   ready.append((checked,-len(unseen),key,context,chosen))
  for _,__,key,context,items in sorted(ready,key=lambda r:r[:2]):
   ids=[r['message_id'] for r in items];loaded=self.store.message_rows(account,ids)
   rows=[loaded[id] for id in ids if id in loaded]
   rows=[r for r in rows if r['content_complete'] and r['input_fingerprint']==row_fingerprint(r) and self.store.frame_fit_verified(r,r.get('semantic') or {})]
   siblings=any(c.get('parent_id')==parent['id'] and c.get('kind')=='section' for c in catalog)
   if len(rows)<(1 if siblings else 3):continue
   for row in rows:row.update(_section_cohort_key=key,_section_cohort_context=context)
   return rows
  return None
