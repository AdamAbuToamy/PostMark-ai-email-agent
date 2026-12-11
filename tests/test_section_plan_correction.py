"""Malformed plans receive bounded correction without relaxing publication."""
import json,time,unittest
from unittest.mock import Mock,patch
import test_organic_taxonomy as fixture
from email_agent.application.section_planning import CollectionSectionPlanner
from email_agent.application.hybrid_ai import InferenceResult
from email_agent.application.model_errors import ModelFailure

class PlanCorrectionTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.OrganicTaxonomyTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.store=self.case.store;self.parent=self.case.classify_parent();self.model=self.case.model();self.case.work.register(self.model,time.time()+86400)
  self.case.work.collection_qualified=Mock(return_value=True)
  self.inference=Mock();self.inference.options.return_value=[self.model]
  self.bad=True
  def response(account,key,ids,system,data,schema,*args,**kwargs):
   value=self.case.plan_response(data)
   if self.bad:value['groups']=value['groups']*3
   else:self.assertIn('previous_plan_validation',data)
   return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=response
  self.planner=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference)
 def test_invalid_multi_group_plan_is_rejected_then_corrected_without_fifteen_minute_stall(self):
  before=[r['decision'] for r in self.store.snapshot('personal')]
  result=self.planner.step('personal','mistral');self.assertEqual(result['status'],'sections_waiting');self.assertEqual(result['reason'],'reply_contract')
  self.assertEqual(before,[r['decision'] for r in self.store.snapshot('personal')])
  with self.store.connect() as db:
   due=db.execute('SELECT MAX(due) FROM section_plan_checks').fetchone()[0]
   self.assertLessEqual(due-time.time(),31)
  self.bad=False
  with patch('email_agent.infrastructure.database.semantic_organizer_store.time.time',return_value=time.time()+31):
   result=self.planner.step('personal','mistral')
  self.assertEqual(result['applied'],1)
 def test_provider_capacity_error_does_not_become_a_fifteen_minute_semantic_failure(self):
  self.inference.run.side_effect=ModelFailure('no_eligible_model','Fixture capacity wait')
  result=self.planner.step('personal','mistral');self.assertEqual(result['status'],'sections_waiting_capacity')
  with self.store.connect() as db:self.assertLessEqual(db.execute('SELECT MAX(due) FROM section_plan_checks').fetchone()[0]-time.time(),31)
 def test_invalid_reply_feedback_is_bounded_for_an_unchanged_cohort(self):
  for _ in range(4):
   self.planner.step('personal','mistral')
   with self.store.connect() as db,db:db.execute('UPDATE section_plan_checks SET due=1')
  with self.store.connect() as db:
   states=[json.loads(r[0]) for r in db.execute("SELECT result FROM organizer_cache WHERE fingerprint LIKE 'section-plan-correction:%'")]
  self.assertTrue(states);self.assertTrue(all(s['attempt']<=2 for s in states))
  self.assertTrue(all(r['decision']['category_id']==self.parent for r in self.store.snapshot('personal')))
