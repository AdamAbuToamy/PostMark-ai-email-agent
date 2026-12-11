"""Persistent grounded evidence selection cannot itself classify mail."""
import json,time,unittest
from unittest.mock import patch
from copy import deepcopy
import test_section_reuse_coverage as reuse_fixture
from email_agent.infrastructure.database.section_observation_store import SectionObservationStore
from email_agent.application.section_structure import observation_contract
from email_agent.application.section_planning import VERSION
from email_agent.application.semantic_mail import digest

class ObservationPoolTests(unittest.TestCase):
 def setUp(self):
  self.case=reuse_fixture.SectionReuseCoverageTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.store=self.case.store;self.pool=SectionObservationStore(self.store)
  self.catalog=self.store.section_planning_catalog('personal')
  self.root=next(c for c in self.catalog if c['id']==self.case.parent)
  self.rows=self.store.snapshot('personal')
  self.revision=digest([VERSION,self.root,[c for c in self.catalog if c.get('parent_id')==self.root['id']]])
  self.before=[r['decision'] for r in self.rows]
 def record(self,rows):
  for row in rows:
   self.pool.record('personal',self.root['id'],self.root['purpose'],[row],
    [dict(id='m0',relationship='Observed project',current_action='Current evidenced purpose',assertion='Fixture independently grounded quote',evidence='m0:excerpt:0')],observation_contract())
 def select(self):return self.pool.select('personal',self.root,self.catalog,self.revision)
 def test_three_independent_batches_reopen_already_checked_evidence_without_assigning(self):
  self.store.finish_section_planning('personal',self.rows,self.revision)
  self.record(self.rows[:2]);self.assertIsNone(self.select())
  self.record(self.rows[2:3]);selected=self.select()
  self.assertEqual({r['message_id'] for r in selected},{r['message_id'] for r in self.rows[:3]})
  parent,batch=self.store.section_planning_batch('personal')
  self.assertEqual(parent,self.root['id']);self.assertEqual(len(batch),3)
  self.assertEqual(self.before,[r['decision'] for r in self.store.snapshot('personal')])
 def test_success_is_idempotent_and_new_evidence_can_reopen_same_group(self):
  self.record(self.rows[:3]);selected=self.select()
  self.store.finish_section_planning('personal',selected,self.revision)
  self.assertIsNone(self.select());self.record(self.rows[:3]);self.assertIsNone(self.select())
  self.record(self.rows[3:]);self.assertEqual(len(self.select()),4)
  with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM section_fact_observations').fetchone()[0],4)
 def test_failed_group_obeys_retry_deadline_and_recovers_after_interruption(self):
  self.record(self.rows[:3]);selected=self.select()
  self.store.finish_section_planning('personal',selected,self.revision,failed=True,retry_after=30)
  self.assertIsNone(self.select())
  with patch('email_agent.infrastructure.database.section_observation_store.time.time',return_value=time.time()+31):
   self.assertEqual(len(self.select()),3)
  self.assertEqual(len(SectionObservationStore(self.store).select('personal',self.root,self.catalog,self.revision+'changed')),3)
 def test_stale_body_manual_assignment_other_account_and_review_are_excluded(self):
  self.record(self.rows[:3])
  self.assertIsNone(self.pool.select('university',self.root,self.catalog,self.revision))
  with self.store.connect() as db,db:
   db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id=?",(self.rows[0]['message_id'],))
  self.assertIsNone(self.select())
  with self.store.connect() as db,db:
   db.execute("UPDATE message_category_assignments SET source='ai' WHERE account_id='personal' AND message_id=?",(self.rows[0]['message_id'],))
   db.execute("UPDATE section_fact_observations SET input_fingerprint='stale' WHERE message_id=?",(self.rows[0]['message_id'],))
  self.assertIsNone(self.select())
  self.record(self.rows[:1]);self.assertEqual(len(self.select()),3)
  with self.store.connect() as db,db:db.execute("UPDATE section_fact_observations SET review_id='older'")
  self.assertIsNone(self.select())
 def test_missing_or_corrupted_checkpoint_preserves_messages_and_rechecks(self):
  self.record(self.rows[:3]);rows=self.select();key=rows[0]['_section_cohort_key']
  for raw in ('{broken','[]','null',json.dumps(dict(due='bad',last_checked='bad'))):
   self.store.cache(key,raw);self.assertEqual(len(self.select()),3)
  self.assertEqual(self.before,[r['decision'] for r in self.store.snapshot('personal')])

 def test_case_and_whitespace_do_not_fragment_grounded_evidence(self):
  for i,row in enumerate(self.rows[:3]):
   self.pool.record('personal',self.root['id'],self.root['purpose'],[row],
    [dict(id='m0',relationship=('Observed project',' observed PROJECT ','OBSERVED PROJECT')[i],current_action=' Current evidenced purpose ',assertion='Grounded test quote',evidence='m0:excerpt:0')],observation_contract())
  self.assertEqual(len(self.select()),3)

 def test_other_unreconciled_labels_do_not_block_an_already_supported_cohort(self):
  self.record(self.rows[:3])
  self.pool.record('personal',self.root['id'],self.root['purpose'],self.rows[3:],
   [dict(id='m0',relationship='Different Project',current_action='Another action',assertion='Grounded fixture quote',evidence='m0:excerpt:0')],observation_contract())
  self.assertEqual(len(self.select()),3)
