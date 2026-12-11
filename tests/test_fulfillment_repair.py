"""One-time repair reuses saved full evidence and never reclassifies manual mail."""
import unittest
import test_direct_review as fixture
from scripts.repair_fulfillment_evidence import run
from email_agent.application.semantic_mail import SEMANTIC_VERSION

class FulfillmentRepairTests(unittest.TestCase):
 def setUp(self):
  self.base=fixture.DirectReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
  self.base.step();self.store=self.base.store
  proposal=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  self.message=proposal['payload']['assignments'][0]['message_id']
  self.base.base.messages.record_search_content('personal',self.message,'Your order is confirmed. We will tell you when your order is on the way.',complete=True)
  row=self.store.message_row('personal',self.message);frame=dict(row['semantic'])
  frame.update(status_source='local',status='shipped',workflow_quality_score=.7,document_quality_verified=False)
  frame['dimensions']=dict(frame.get('dimensions',{}),workflow_stage='shipped',document_type='shipping_notice')
  self.store.put_frame(row,frame,SEMANTIC_VERSION)
  with self.store.connect() as db,db:db.execute('UPDATE automation_accounts SET enabled=0,sync_enabled=0')
 def test_dry_run_apply_history_and_retry_without_provider_requests(self):
  before=self.base.provider.analyze.call_count
  self.assertEqual(run(self.store)['counts']['affected'],1)
  self.assertEqual(self.store.message_row('personal',self.message)['semantic']['status'],'shipped')
  result=run(self.store,True);self.assertEqual(result['counts']['saved'],1)
  row=self.store.message_row('personal',self.message)
  self.assertEqual(row['semantic']['status'],'ordered');self.assertEqual(row['decision']['category_id'],'other')
  self.assertNotIn('affected',run(self.store,True)['counts'])
  self.assertEqual(self.base.provider.analyze.call_count,before)
  with self.store.connect() as db:
   self.assertTrue(db.execute('SELECT 1 FROM semantic_frame_history WHERE account_id=? AND message_id=?',('personal',self.message)).fetchone())
 def test_manual_assignment_is_never_repaired(self):
  with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id=?",(self.message,))
  self.assertNotIn('affected',run(self.store,True)['counts'])
  self.assertEqual(self.store.message_row('personal',self.message)['semantic']['status'],'shipped')
