import json,unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
from email_agent.application.tag_catalog_routing import narrow
from email_agent.application.hybrid_ai import ModelFailure
import test_tag_analysis as fixture

class CatalogRoutingTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.TagAnalysisTests() if hasattr(fixture,'TagAnalysisTests') else None
  if self.case is None:
   cls=next(v for k,v in vars(fixture).items() if isinstance(v,type) and issubclass(v,unittest.TestCase) and k!='ClassificationContextSizeTests')
   self.case=cls()
  self.case.setUp();self.context=deepcopy(self.case.context)
  self.context['roots'].append(dict(id='second-root',name='Independent area',scope='A different genuine activity'))
  self.context['tags']=[dict(id='tag'+str(i),root_id='r' if i%2 else 'second-root',kind='purpose',name='Purpose '+str(i),scope='Full definition '+str(i)) for i in range(100)]
  self.inference=Mock();self.inference.options.return_value=[SimpleNamespace(provider='zai',model='fake',free=True)]
  routes=[dict(id='m0',root_ids=['r'])]
  self.inference.run.return_value=(SimpleNamespace(text=json.dumps(dict(routes=routes))),None)
 def call(self,context=None):return narrow('personal',self.case.rows[:1],context or self.context,self.inference,'auto')
 def test_only_ai_selected_root_tags_are_loaded_and_all_root_scopes_remain(self):
  before=deepcopy(self.context);result=self.call()
  self.assertEqual(result['roots'],before['roots']);self.assertEqual(len(result['tags']),50)
  self.assertTrue(all(t['root_id']=='r' for t in result['tags']));self.assertEqual(self.context,before)
 def test_small_catalog_and_pending_scope_review_do_not_change(self):
  small={**self.context,'tags':[]};self.assertIs(self.call(small),small)
  self.context['roots'][0]['review_required']=True;self.assertIs(self.call(),self.context);self.inference.run.assert_not_called()
 def test_unknown_root_or_repeated_identity_is_rejected_without_placement(self):
  for routes in [[dict(id='m0',root_ids=['invented'])],[dict(id='wrong',root_ids=['r'])]]:
   self.inference.run.return_value=(SimpleNamespace(text=json.dumps(dict(routes=routes))),None)
   with self.assertRaises(ModelFailure):self.call()
 def test_final_reader_correction_is_added_to_catalog_without_forcing_a_destination(self):
  self.case.rows[0]['previous_validation_issue']=dict(code='tag_catalog_root_mismatch:second-root')
  result=self.call();self.assertEqual(len(result['tags']),100)
 def test_paid_or_gemini_capacity_is_not_used_for_routing(self):
  self.inference.options.return_value=[SimpleNamespace(provider='gemini',free=True)]
  with self.assertRaises(ModelFailure):self.call()
  self.inference.run.assert_not_called()

 def test_malformed_cached_result_is_excluded_before_another_attempt(self):
  work=Mock();work.excluded.return_value=[]
  self.inference.run.return_value=(SimpleNamespace(text='{"routes":[]}',usage={}),SimpleNamespace(provider='zai',model='fake'))
  with self.assertRaises(ModelFailure):narrow('personal',self.case.rows[:1],self.context,self.inference,'auto',work=work)
  work.escalate.assert_called_once()

 def test_valid_auxiliary_reply_records_a_check_without_claiming_any_classification(self):
  work=Mock();work.excluded.return_value=[]
  model=SimpleNamespace(provider='zai',model='fake')
  self.inference.run.return_value=(SimpleNamespace(text='{"routes":[{"id":"m0","root_ids":["r"]}]}',usage={}),model)
  narrow('personal',self.case.rows[:1],self.context,self.inference,'auto',work=work)
  work.record_organization_result.assert_called_once()
  args,kwargs=work.record_organization_result.call_args
  self.assertEqual(args[3:],[True,0] if isinstance(args,list) else (True,0));self.assertEqual(kwargs['newly_organized'],0);self.assertEqual(kwargs['validation_scope'],'catalog_routing')

class CatalogFailoverTests(unittest.TestCase):
 def setUp(self):
  import test_hybrid_ai as hybrid_fixture
  hybrid_fixture.HybridTests.setUp(self)
  self.cap=hybrid_fixture.HybridTests.cap.__get__(self)

 def test_catalog_network_failure_uses_another_eligible_free_provider(self):
  from email_agent.application.hybrid_ai import HybridInference,InferenceResult
  case=CatalogRoutingTests();case.setUp()
  first=self.cap('mistral');second=self.cap('groq')
  from dataclasses import replace
  import time
  self.hybrid.register(replace(first,latency=1),time.time()+86400)
  self.hybrid.register(replace(second,latency=8),time.time()+86400)
  self.cap('gemini')
  providers={name:Mock() for name in ('mistral','groq','gemini')}
  providers['mistral'].analyze.side_effect=ModelFailure('network_unavailable','Synthetic connection failure')
  providers['groq'].analyze.return_value=InferenceResult('{"routes":[{"id":"m0","root_ids":["r"]}]}','groq',second.model,{},.01)
  result=narrow('personal',case.case.rows[:1],case.context,HybridInference(self.hybrid,providers.__getitem__),'auto')
  self.assertEqual(result['tag_catalog_root_ids'],['r'])
  providers['mistral'].analyze.assert_called_once();providers['groq'].analyze.assert_called_once()
  providers['gemini'].analyze.assert_not_called()
  self.assertFalse(self.hybrid.healthy(first.provider,first.model))

 def test_explicit_catalog_lane_and_account_authorization_are_preserved(self):
  from email_agent.application.hybrid_ai import HybridInference
  case=CatalogRoutingTests();case.setUp();self.cap('mistral');self.cap('groq')
  providers={name:Mock() for name in ('mistral','groq')}
  providers['mistral'].analyze.side_effect=ModelFailure('network_unavailable','Synthetic connection failure')
  inference=HybridInference(self.hybrid,providers.__getitem__)
  with self.assertRaises(ModelFailure):narrow('personal',case.case.rows[:1],case.context,inference,'auto',provider='mistral')
  providers['groq'].analyze.assert_not_called()
  with self.assertRaises(ModelFailure):narrow('university',case.case.rows[:1],case.context,inference,'auto')
  providers['groq'].analyze.assert_not_called()

 def test_catalog_failover_never_adds_a_disallowed_gemini_route(self):
  from email_agent.application.hybrid_ai import HybridInference
  case=CatalogRoutingTests();case.setUp()
  for name in ('mistral','groq','gemini'):self.cap(name)
  providers={name:Mock() for name in ('mistral','groq','gemini')}
  for name in ('mistral','groq'):
   providers[name].analyze.side_effect=ModelFailure('network_unavailable','Synthetic connection failure')
  with self.assertRaises(ModelFailure):
   narrow('personal',case.case.rows[:1],case.context,HybridInference(self.hybrid,providers.__getitem__),'auto')
  providers['mistral'].analyze.assert_called_once();providers['groq'].analyze.assert_called_once()
  providers['gemini'].analyze.assert_not_called()
