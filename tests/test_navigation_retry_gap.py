"""Unrepresented areas must return to collection discovery without inference loops."""
import json,unittest
from unittest.mock import patch
import test_direct_review as fixture
from email_agent.application.navigation_discovery import NavigationDiscovery,VERSION
from email_agent.application.direct_review import request

class NavigationRetryTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.DirectReviewTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.store=self.case.store;self.agent=self.case.agent;self.work=self.case.work
  self.store.enable_navigation_discovery('personal')
  self.reading=dict(version=VERSION,account='personal',review_id=self.store.rebuild('personal'),request_key='fixture-survey',sample_size=4,candidates=[dict(name='Another evidenced area',scope='A different current recipient responsibility',reason='Fixture diverse survey',members=[])])
  self.store.discovery_reading('personal',self.reading)
 def step(self):
  with patch.object(NavigationDiscovery,'ensure',return_value=dict(status='ready')):return self.case.step()
 def test_valid_but_unrepresented_purpose_waits_for_collection_without_failed_request_or_assignment(self):
  result=self.step();self.assertEqual(result['status'],'waiting_navigation_context')
  row=next(r for r in self.store.snapshot('personal') if (r.get('semantic') or {}).get('navigation_unresolved'))
  self.assertEqual(row['decision']['category_id'],'other');self.assertFalse(row['semantic']['understood'])
  self.assertFalse(row['semantic']['review_required']);self.assertEqual(row['semantic']['rebuild_id'],self.store.rebuild('personal'))
  self.assertEqual(self.store.discovery_trigger('personal')['count'],1)
  self.assertTrue(self.store.discovery_refresh_needed('personal',self.reading))
  with self.work.connect() as db:
   task=db.execute('SELECT * FROM hybrid_tasks WHERE message_id=?',(row['message_id'],)).fetchone()
   self.assertEqual(task['status'],'waiting_cloud');self.assertEqual(task['attempts'],0)
   event=json.loads(db.execute("SELECT detail FROM hybrid_events WHERE event='organization_verified' ORDER BY id DESC LIMIT 1").fetchone()[0])
   self.assertEqual(event['deferred_reason'],'collection_navigation_required')
 def test_valid_primary_is_cached_before_navigation_wait(self):
  self.step()
  with self.work.connect() as db:
   raw=db.execute('SELECT response FROM hybrid_responses ORDER BY attempt_id DESC LIMIT 1').fetchone()[0]
  with self.store.connect() as db:self.assertTrue(db.execute('SELECT 1 FROM organizer_cache WHERE result=?',(raw,)).fetchone())
 def test_new_collection_context_reopens_automatic_wait_without_erasing_history(self):
  self.step();self.store.reopen_discovery_unknowns('personal')
  self.assertEqual(self.store.discovery_trigger('personal')['count'],0)
  with self.work.connect() as db:
   task=db.execute("SELECT status,attempts FROM hybrid_tasks WHERE reason='New collection context available'").fetchone()
   self.assertEqual(tuple(task),('waiting_cloud',0))
  self.assertTrue(all(r['decision']['category_id']=='other' for r in self.store.snapshot('personal')))
 def test_route_identifies_target_separately_from_context_budget_members(self):
  self.step()
  with self.work.connect() as db:
   route=json.loads(db.execute("SELECT detail FROM hybrid_events WHERE event='routing_selected' ORDER BY id DESC LIMIT 1").fetchone()[0])
   self.assertEqual(len(route['target_message_ids']),1)
   target=route['target_message_ids'][0]
   self.assertTrue(db.execute('SELECT 1 FROM hybrid_attempt_messages WHERE attempt_id=? AND message_id=?',(route['attempt_id'],target)).fetchone())
 def test_schema_uses_only_current_ai_discovered_and_approved_meanings(self):
  _,schema=request(dict(messages=[],catalog=[],pending_categories=[],navigation_reading=self.reading))
  fields=schema['properties']['frames']['items']['properties']
  self.assertEqual(fields['category_name']['enum'],[None,'Another evidenced area'])
  self.assertEqual(fields['category_scope']['enum'],[None,'A different current recipient responsibility'])

 def test_weak_unverified_reply_is_not_treated_as_a_valid_navigation_gap(self):
  frame=dict(understood=False,quality_verified=False,analysis_reason='weak_evidence',attributes={})
  self.agent._bind_navigation_reading('personal',{'m0':frame})
  self.assertFalse(frame.get('navigation_unresolved',False))
  self.assertEqual(self.store.discovery_trigger('personal')['count'],0)

 def test_measured_review_capability_is_usable_without_unrelated_general_scores(self):
  from dataclasses import replace
  import time
  model=replace(self.case.cap,quality={},task_quality={'en':{'review':1}})
  self.work.register(model,time.time()+86400)
  self.assertEqual(self.step()['status'],'waiting_navigation_context')
  self.assertEqual(self.case.provider.analyze.call_count,1)
  frame=next(r['semantic'] for r in self.store.snapshot('personal') if (r.get('semantic') or {}).get('navigation_unresolved'))
  self.assertTrue(frame['quality_verified']);self.assertEqual(frame['quality_score'],1)

 def test_repeated_low_confidence_uses_existing_role_backoff_instead_of_endless_success_markers(self):
  from dataclasses import replace
  # The low-confidence response is structurally valid but cannot classify mail.
  self.store.navigation_policy=lambda _:False
  original=self.case.provider.analyze.side_effect
  def low(*args,**kwargs):
   result=original(*args,**kwargs);value=json.loads(result.text)
   value['frames'][0]['confidence']=.8
   return replace(result,text=json.dumps(value))
  self.case.provider.analyze.side_effect=low
  for _ in range(3):self.case.step()
  self.assertEqual(self.case.provider.analyze.call_count,3)
  self.assertFalse(self.work.primary_contract_available(self.case.cap,'review'))
  self.assertTrue(self.work.primary_contract_available(self.case.cap,'navigation_candidate'))
  self.assertTrue(all(r['decision']['category_id']=='other' for r in self.store.snapshot('personal')))
