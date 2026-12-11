"""Model-selected individual misfits, never a hand-written category mapping."""
import json,unittest
from dataclasses import replace
import test_root_consolidation as fixture


class MemberScopeTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.RootConsolidationTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.case.publish();self.case.enable()
  self.store=self.case.store;self.evidence=self.case.evidence
 def request(self,ids=None):
  context=self.evidence.context('personal')
  root=next(r for r in context['roots'] if r['id']==self.case.roots[0]);root['review_required']=True
  id=root['members'][0]['message_id']
  check=self.case.check(root['id'],True,'An individually supplied current intent is outside the otherwise coherent source scope',reanalyse_message_ids=[id] if ids is None else ids)
  return context,id,check
 def record(self,context,check):
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[check])),context,None)
 def test_one_misfit_does_not_requeue_all_members_of_the_same_purpose(self):
  context,id,check=self.request();before=self.case.assignments()
  self.record(context,check)
  current=self.evidence.current_records('personal',self.case.roots[0])
  self.assertEqual(len(current),2);self.assertNotIn(id,{r['message_id'] for r in current})
  self.assertEqual(len(self.evidence.current_records('personal',self.case.roots[1])),3)
  self.assertEqual(self.case.assignments(),before)
  self.assertIn(id,{r['message_id'] for r in self.evidence.select('personal',3)})
 def test_foreign_or_unsupplied_members_cannot_trigger_reanalysis(self):
  context,id,check=self.request(ids=['another-account-message'])
  before=self.case.assignments();self.record(context,check)
  self.assertEqual(len(self.evidence.current_records('personal')),6)
  self.assertEqual(self.case.assignments(),before)
  with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_scope_reanalysis').fetchone()[0],0)
 def test_repeated_unchanged_null_purpose_reanalysis_is_bounded(self):
  context,id,check=self.request();self.record(context,check)
  row=next(r for r in self.case.rows if r['message_id']==id)
  analysis=replace(self.case.fixture.analysis(row),root_id=self.case.roots[0],new_root=None)
  self.evidence.save('personal',[row],[analysis],'fixture','reader')
  context,_,_=self.request()
  self.record(context,check)
  self.assertEqual(len(self.evidence.current_records('personal')),6)
  with self.store.connect() as db:
   self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_scope_reanalysis').fetchone()[0],1)
   self.assertEqual(db.execute('SELECT purpose_id FROM tag_scope_reanalysis').fetchone()[0],'')
 def test_changed_supplied_body_cannot_be_requeued_from_a_stale_review(self):
  context,id,check=self.request()
  self.case.fixture.base.base.messages.record_search_content('personal',id,'Different current evidence; old scope review is stale.',complete=True)
  before=self.case.assignments();self.record(context,check)
  with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_scope_reanalysis').fetchone()[0],0)
  self.assertEqual(self.case.assignments(),before)

 def test_stricter_merge_contract_rechecks_unapproved_history_without_erasing_it(self):
  from email_agent.infrastructure.database.merge_review_store import initialize
  p,_,_=self.case.proposal();before=self.case.assignments()
  with self.store.connect() as db,db:
   old=db.execute('SELECT payload FROM semantic_taxonomy_proposals WHERE id=?',(p['id'],)).fetchone()[0]
   plan=json.loads(old);plan.pop('merge_review_contract',None)
   from email_agent.application.semantic_mail import digest
   old_fingerprint=digest(plan)
   db.execute("UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=? WHERE id=?",(json.dumps(plan),old_fingerprint,p['id']))
   db.execute('DELETE FROM tag_merge_validation_versions WHERE version=2')
   initialize(db)
   row=db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE id=?',(p['id'],)).fetchone()
   self.assertEqual(row['status'],'validation_pending')
   self.assertNotEqual(row['fingerprint'],old_fingerprint)
   self.assertTrue(db.execute('SELECT 1 FROM tag_merge_validations WHERE proposal_id=?',(p['id'],)).fetchone())
   self.assertEqual(db.execute("SELECT COUNT(*) FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='merge_scope_contract_updated'",(p['id'],)).fetchone()[0],1)
   initialize(db)
   self.assertEqual(db.execute("SELECT COUNT(*) FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='merge_scope_contract_updated'",(p['id'],)).fetchone()[0],1)
  self.assertEqual(self.case.assignments(),before)
 def test_stricter_merge_contract_preserves_saved_human_approval(self):
  from email_agent.infrastructure.database.merge_review_store import initialize
  p,_,_=self.case.proposal()
  self.store.decide('personal',p['id'],p['fingerprint'],True)
  with self.store.connect() as db,db:
   db.execute('DELETE FROM tag_merge_validation_versions WHERE version=2');initialize(db)
   row=db.execute('SELECT status,fingerprint FROM semantic_taxonomy_proposals WHERE id=?',(p['id'],)).fetchone()
   self.assertEqual(row['status'],'approved');self.assertEqual(row['fingerprint'],p['fingerprint'])


if __name__=='__main__':unittest.main()
