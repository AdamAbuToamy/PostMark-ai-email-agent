"""Verified combined proposals replace drafts, never approved categories or mail."""
import json,unittest
import test_root_consolidation as fixtures
from email_agent.infrastructure.database.merge_review_store import MergeReviewStore
from email_agent.infrastructure.database import root_consolidation_store as roots


class DraftReplacementTests(unittest.TestCase):
 def setUp(self):
  self.fixture=fixtures.RootConsolidationTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
  self.evidence=self.fixture.evidence;self.store=self.fixture.store;self.engine=self.fixture.engine
  self.original=[]
  for root in self.fixture.roots:
   ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
   id=self.evidence.propose_node('personal',[root],ids)
   self.original.append(next(p for p in self.store.proposals('personal') if p['id']==id))
  self.fixture.enable()
 def candidate(self):
  context={r['id']:r for r in self.evidence.context('personal')['roots']}
  value=dict(root_ids=self.fixture.roots,target_root_id=self.fixture.roots[0],name='Collaborative research',
   scope='Recurring collaborative research across projects and communication purposes',
   reason='Supported related project purposes are branches of one broad area',
   evidence_message_ids=[context[i]['members'][0]['message_id'] for i in self.fixture.roots])
  id=roots.propose(self.evidence,'personal',value,context,None)
  adapter=MergeReviewStore(self.evidence);row=adapter.pending('personal')
  self.assertEqual(row['id'],id)
  return adapter,row
 def confirm(self):
  adapter,row=self.candidate()
  self.assertTrue(adapter.save(row,dict(compatible=True,reason='Independent membership confirmation',
   evidence_message_ids=[r['members'][0]['message_id'] for r in row['roots']]),None))
  return next(p for p in self.store.proposals('personal') if p['id']==row['id'])
 def suggested(self,account='personal'):
  return [p for p in self.store.proposals(account) if p['status']=='suggested']
 def test_only_the_combined_category_is_offered_and_counted(self):
  before=self.fixture.assignments();p=self.confirm()
  self.assertEqual([v['id'] for v in self.suggested()],[p['id']])
  self.assertEqual(self.store.proposal_notifications('personal'),dict(count=1,ids=[p['id']]))
  self.assertEqual(set(p['payload']['evidence_fingerprints']),{r['message_id'] for r in self.fixture.rows})
  self.assertEqual(self.fixture.assignments(),before)
  originals={v['id']:v for v in self.store.proposals('personal')}
  for old in self.original:
   self.assertEqual(originals[old['id']]['replacement_id'],p['id'])
   self.assertEqual(originals[old['id']]['status'],'superseded')
  # Source history remains durable and recoverable; no manufactured approval.
  with self.store.connect() as db:
   self.assertEqual(db.execute("SELECT COUNT(*) FROM semantic_taxonomy_audit WHERE action='approved'").fetchone()[0],0)
   for old in self.original:
    self.assertEqual(db.execute('SELECT fingerprint FROM semantic_taxonomy_proposals WHERE id=?',(old['id'],)).fetchone()[0],old['fingerprint'])
 def test_pending_or_rejected_ai_check_does_not_replace_sources(self):
  adapter,row=self.candidate()
  self.assertEqual({p['id'] for p in self.suggested()},{p['id'] for p in self.original})
  self.assertTrue(adapter.save(row,dict(compatible=False,reason='Distinct membership boundaries',evidence_message_ids=[]),None))
  self.assertEqual({p['id'] for p in self.suggested()},{p['id'] for p in self.original})
 def test_cached_source_approval_and_rejection_are_blocked(self):
  self.confirm();before=self.fixture.assignments()
  for old in self.original:
   for approved in (True,False):
    with self.assertRaisesRegex(ValueError,'combined category'):
     self.store.decide('personal',old['id'],old['fingerprint'],approved)
  self.assertEqual(self.fixture.assignments(),before)
 def test_rejecting_combination_restores_original_choices(self):
  p=self.confirm();before=self.fixture.assignments()
  self.engine.decide('personal',p['id'],p['fingerprint'],False)
  self.assertEqual({v['id'] for v in self.suggested()},{v['id'] for v in self.original})
  self.assertEqual(self.store.proposal_notifications('personal')['count'],2)
  self.assertEqual(self.fixture.assignments(),before)
 def test_combined_approval_still_requires_human_and_normal_reanalysis(self):
  p=self.confirm();before=self.fixture.assignments()
  with self.assertRaises(ValueError):self.store.decide('personal',p['id'],p['fingerprint'],True,authority='standing')
  result=self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertEqual(len(result['category_ids']),1);self.assertEqual(result['reanalysis_queued'],6)
  self.assertEqual(self.fixture.assignments(),before)
  self.assertFalse(self.suggested())
 def test_a_pending_source_publication_wins_the_approval_race(self):
  adapter,row=self.candidate()
  with self.store.connect() as db,db:
   db.execute("UPDATE semantic_taxonomy_proposals SET status='approved' WHERE id=?",(self.original[0]['id'],))
  self.assertFalse(adapter.save(row,dict(compatible=True,reason='Too late to replace a saved approval'),None))
  self.assertEqual(self.store.proposal_notifications('personal')['count'],1)
 def test_published_source_after_capture_invalidates_confirmation(self):
  adapter,row=self.candidate()
  with self.store.connect() as db,db:
   db.execute("UPDATE tag_concepts SET state='published',category_id='independently-published' WHERE id=?",(self.fixture.roots[0],))
  self.assertFalse(adapter.save(row,dict(compatible=True,reason='A stale draft snapshot'),None))
 def test_foreign_account_proposals_are_never_suppressed(self):
  self.confirm()
  with self.store.connect() as db,db:
   old=self.original[0]
   db.execute("INSERT INTO semantic_taxonomy_proposals(id,account_id,proposal_key,payload,fingerprint,status) VALUES('foreign','university','foreign',?,?,'suggested')",(json.dumps(old['payload']),old['fingerprint']))
  self.assertEqual([p['id'] for p in self.suggested('university')],['foreign'])
  self.assertEqual(self.store.proposal_notifications('university'),dict(count=1,ids=['foreign']))
 def test_stale_review_or_validation_never_suppresses_sources(self):
  p=self.confirm()
  with self.store.connect() as db,db:
   db.execute("UPDATE tag_merge_validations SET fingerprint='old-preview' WHERE proposal_id=?",(p['id'],))
  self.assertTrue({v['id'] for v in self.original}<={v['id'] for v in self.suggested()})
 def test_a_mixed_merge_replaces_only_the_unapproved_source(self):
  # An approved root is retained; the draft is folded into the expansion card.
  root=self.fixture.roots[0]
  with self.store.connect() as db,db:
   db.execute("UPDATE tag_concepts SET state='published',category_id='retained' WHERE id=?",(root,))
   db.execute("UPDATE semantic_taxonomy_proposals SET status='applied' WHERE id=?",(self.original[0]['id'],))
  p=self.confirm()
  choices={v['id']:v for v in self.store.proposals('personal')}
  self.assertEqual(choices[self.original[0]['id']]['status'],'applied')
  self.assertEqual(choices[self.original[1]['id']]['status'],'superseded')
  self.assertEqual([v['id'] for v in self.suggested()],[p['id']])
 def test_historical_conflicting_source_approval_is_not_overwritten(self):
  p=self.confirm()
  with self.store.connect() as db,db:
   db.execute("UPDATE semantic_taxonomy_proposals SET status='approved' WHERE id=?",(self.original[0]['id'],))
  with self.assertRaisesRegex(ValueError,'saved approval'):
   self.store.decide('personal',p['id'],p['fingerprint'],True)

 def test_repeated_reads_are_idempotent_and_do_not_write_history(self):
  self.confirm()
  with self.store.connect() as db:before=db.execute('SELECT COUNT(*) FROM semantic_taxonomy_audit').fetchone()[0]
  a=self.store.proposals('personal');b=self.store.proposals('personal')
  self.assertEqual(a,b)
  with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM semantic_taxonomy_audit').fetchone()[0],before)


if __name__=='__main__':unittest.main()
