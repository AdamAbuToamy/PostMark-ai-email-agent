"""Repeated readiness work must be bounded without caching authorization."""
import unittest
from unittest.mock import patch,Mock
from contextlib import contextmanager
import test_hybrid_ai as hybrid_fixture
import test_direct_review as review_fixture
from email_agent.application.hybrid_organizer import HybridOrganizer

class CandidateConnectionTests(unittest.TestCase):
 setUp=hybrid_fixture.HybridTests.setUp
 cap=hybrid_fixture.HybridTests.cap
 def test_candidate_lookup_uses_one_authorization_connection_and_revocation_is_immediate(self):
  model=self.cap("mistral")
  connect=self.hybrid.connect;calls=[]
  @contextmanager
  def counted():
   calls.append(1)
   with connect() as db:yield db
  with patch.object(self.hybrid,"connect",counted):
   self.assertIn(model.model,[m.model for m in self.hybrid.candidates("personal")])
   self.assertLessEqual(len(calls),2)
  self.hybrid.revoke("personal","mistral")
  self.assertNotIn(model.model,[m.model for m in self.hybrid.candidates("personal")])
 def test_role_history_uses_the_account_role_time_index(self):
  with self.hybrid.connect() as db:
   plan=db.execute("EXPLAIN QUERY PLAN SELECT provider,model FROM hybrid_attempts INDEXED BY hybrid_role_load_window WHERE account_id=? AND created_at>? AND CASE WHEN json_valid(usage) THEN json_extract(usage,'$.task_role') END=? GROUP BY provider,model",("personal",0,"document")).fetchall()
  self.assertTrue(any("hybrid_role_load_window" in str(tuple(r)) for r in plan))

class PreflightReadTests(unittest.TestCase):
 setUp=review_fixture.DirectReviewTests.setUp
 def test_one_pass_reuses_shared_context_and_prefetches_bounded_rows(self):
  agent=HybridOrganizer(self.work,self.engine,Mock())
  with patch.object(self.store,"section_vocabulary",wraps=self.store.section_vocabulary) as vocabulary,patch.object(self.store,"message_rows",wraps=self.store.message_rows) as rows:
   agent.refresh_eligibility("personal",4)
   self.assertEqual(vocabulary.call_count,1)
   self.assertTrue(rows.called)
   self.assertTrue(all(len(c.args[1])<=16 for c in rows.call_args_list))
 def test_compact_catalog_keeps_category_purposes_but_skips_observed_aggregates(self):
  full=self.store.model_catalog("personal")
  compact=self.store.model_catalog("personal",include_observed=False)
  self.assertEqual([{k:v for k,v in c.items() if k!="observed_types"} for c in full],
                   [{k:v for k,v in c.items() if k!="observed_types"} for c in compact])
  self.assertTrue(all(c["observed_types"]==[] for c in compact))
 def test_shared_context_does_not_change_request_identity_or_per_message_feedback(self):
  row=self.store.message_row("personal","personal-0");catalog=self.store.model_catalog("personal")
  before=self.agent.inputs("personal",row,catalog)
  context=self.agent.review_context("personal")
  after=self.agent.inputs("personal",row,catalog,review_context=context)
  self.assertEqual(before,after)

 def test_grouping_revision_does_not_materialize_every_frame_and_tracks_changes(self):
  from email_agent.infrastructure.database.read_revisions import initialize_read_revisions
  initialize_read_revisions(self.base.path)
  statements=[];connect=self.store.connect
  @contextmanager
  def traced():
   with connect() as db:
    db.set_trace_callback(statements.append);yield db
  with patch.object(self.store,"connect",traced):
   before=self.store.grouping_revision("personal")
   self.assertEqual(self.store.grouping_revision("personal"),before)
  self.assertFalse(any("SELECT f.message_id,f.input_fingerprint,f.payload" in q for q in statements))
  with self.store.connect() as db,db:
   db.execute("UPDATE semantic_frames SET payload=json_set(payload,'$.diagnostic_note','changed') WHERE account_id='personal' AND message_id='personal-0'")
  self.assertNotEqual(self.store.grouping_revision("personal"),before)

 def test_busy_background_preflight_does_not_rescan_and_resumes_when_capacity_returns(self):
  agent=HybridOrganizer(self.work,self.engine,Mock())
  busy={(self.cap.provider,self.cap.model):dict(reason="provider_busy",resume_at=None)}
  ready={(self.cap.provider,self.cap.model):dict(reason="ready",resume_at=None)}
  with patch.object(self.work,"routing_states",return_value=busy),patch.object(self.work,"routing_items",side_effect=AssertionError("Busy preflight rescanned mail")):
   self.assertEqual(agent.refresh_eligibility("personal",4,defer_busy=True),0)
  with patch.object(self.work,"routing_states",return_value=ready):
   self.assertEqual(agent.refresh_eligibility("personal",4,defer_busy=True),4)
 def test_manual_preflight_is_not_suppressed_by_busy_capacity(self):
  agent=HybridOrganizer(self.work,self.engine,Mock())
  busy={(self.cap.provider,self.cap.model):dict(reason="provider_busy",resume_at=None)}
  with patch.object(self.work,"routing_states",return_value=busy):
   self.assertEqual(agent.refresh_eligibility("personal",4),4)
