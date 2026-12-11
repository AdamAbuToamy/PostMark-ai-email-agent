"""Identity audit requeues uncertainty, never writes a destination."""
import json,unittest
from dataclasses import replace
import test_tag_store as fixture

class IdentityRecheckTests(unittest.TestCase):
 def setUp(self):
  self.f=fixture.TagStoreTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.store=self.f.store;self.semantic=self.f.base.store
  self.rows=self.f.rows[:3]
  analyses=[]
  for row in self.rows:
   a=self.f.analysis(row)
   tag=dict(id=None,kind='relationship',label='Project Meridian',definition='One specific recurring project',primary=True,evidence=list(a.evidence))
   analyses.append(replace(a,tags=(tag,)))
  self.store.save('personal',self.rows,analyses,'fixture','reader')
 def assignments(self):
  with self.semantic.connect() as db:return [tuple(x) for x in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
 def test_legacy_weak_proof_is_requeued_once_with_feedback_and_no_manual_move(self):
  before=self.assignments();self.assertEqual(self.store.queue_identity_rechecks(),3)
  self.assertEqual(self.assignments(),before);self.assertEqual(self.store.queue_identity_rechecks(),0)
  selected=self.store.select('personal',3);self.assertTrue(selected)
  self.assertTrue(all(r.get('relationship_identity_recheck') and r.get('scope_review_feedback') for r in selected))
 def test_changed_content_and_manual_decisions_cannot_be_requeued(self):
  with self.semantic.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id=?",(self.rows[0]['message_id'],))
  self.f.base.base.messages.record_search_content('personal',self.rows[1]['message_id'],'Changed actual content',complete=True)
  before=self.assignments();self.assertEqual(self.store.queue_identity_rechecks(),1);self.assertEqual(self.assignments(),before)
 def test_requested_account_and_message_selection_never_requeues_other_mail(self):
  before=self.assignments()
  self.assertEqual(self.store.queue_identity_rechecks(account='personal',message_ids=[self.rows[1]['message_id']]),1)
  self.assertEqual(self.assignments(),before)
  with self.semantic.connect() as db:
   pending=[r[0] for r in db.execute("SELECT message_id FROM tag_analyses WHERE version LIKE 'scope-pending:%'")]
  self.assertEqual(pending,[self.rows[1]['message_id']])
  self.assertEqual(self.store.queue_identity_rechecks(account='university',message_ids=[self.rows[0]['message_id']]),0)
