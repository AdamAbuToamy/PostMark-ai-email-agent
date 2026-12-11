"""Bytez contract from official recorded shapes; no external requests."""
import json,time,unittest
from unittest.mock import Mock,MagicMock,patch
from email_agent.infrastructure.ai.hybrid_providers import OpenAICompatibleProvider,JSONTransport
from email_agent.application.hybrid_ai import ModelCapability,ACTIVE_PROVIDERS
from email_agent.application.model_errors import ModelFailure
from email_agent.application.semantic_mail import SCHEMA
import test_hybrid_api as fixture

CATALOG={'error':None,'output':[
 {'modelId':'Qwen/Qwen3-4B','task':'chat','params':4,'meter':'sm-free','meterPrice':'0.00007 / sec'},
 {'modelId':'meta-llama/Large-70B','task':'chat','params':70,'meter':'large'},
 {'modelId':'openai/gpt-paid','task':'chat','params':1,'meter':'sm-free'},
 {'modelId':'owner/unknown','task':'chat','meter':'sm-free'},
 {'modelId':'owner/embedding','task':'feature-extraction','params':1,'meter':'sm-free'}]}

class BytezAdapterTests(unittest.TestCase):
 def test_live_catalog_contract_failure_has_safe_static_diagnosis(self):
  response=MagicMock();response.__enter__.return_value=response;response.status_code=500;response.headers={};response.iter_content.return_value=[b'{"error":"Expected parameter(s): modelId"}']
  session=MagicMock();session.__enter__.return_value=session;session.request.return_value=response
  with patch('requests.Session',return_value=session),self.assertRaises(ModelFailure) as failure:
   OpenAICompatibleProvider('bytez','private-fixture').discover()
  self.assertEqual(failure.exception.safe_context['reason_class'],'catalog_contract_mismatch')
  self.assertNotIn('private-fixture',json.dumps(failure.exception.diagnostic()))
 def test_documented_catalog_path_raw_auth_and_credit_candidates(self):
  response=MagicMock();response.__enter__.return_value=response;response.status_code=200;response.headers={};response.iter_content.return_value=[json.dumps(CATALOG).encode()]
  session=MagicMock();session.__enter__.return_value=session;session.request.return_value=response
  adapter=OpenAICompatibleProvider('bytez','private-fixture');adapter.metadata_reserve=Mock(return_value=True)
  with patch('requests.Session',return_value=session):models=adapter.discover()
  call=session.request.call_args;self.assertEqual(call.args[:2],('GET','https://api.bytez.com/models/v2/list/models?task=chat'));self.assertEqual(call.kwargs['headers']['Authorization'],'Key private-fixture');adapter.metadata_reserve.assert_called_once()
  self.assertEqual([m['model'] for m in models],['Qwen/Qwen3-4B']);self.assertFalse(models[0]['free']);self.assertFalse(models[0]['structured'])
  self.assertTrue(adapter.discovery_info['authentication_verified']);self.assertFalse(adapter.discovery_info['account_free_verified']);self.assertIsNone(adapter.discovery_info['remaining_credits'])
 def test_unverified_credit_route_cannot_invoke_inference(self):
  adapter=OpenAICompatibleProvider('bytez','private-fixture');adapter.http=Mock()
  with self.assertRaises(ModelFailure) as e:adapter.analyze(ModelCapability('bytez','Qwen/Qwen3-4B',8192),'system',{},SCHEMA)
  self.assertEqual(e.exception.state,'free_eligibility_unverified');adapter.http.request.assert_not_called()
 def test_supported_future_verified_route_is_bounded_without_autoscale_or_vendor_schema(self):
  adapter=OpenAICompatibleProvider('bytez','private-fixture');adapter.http=Mock();adapter.http.request.return_value={'model':'Qwen/Qwen3-4B','choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}
  cap=ModelCapability('bytez','Qwen/Qwen3-4B',8192,free=True,fingerprint='bytez:sm-free:4:Qwen/Qwen3-4B')
  adapter.analyze(cap,'system',{'messages':[{'id':'m0'}],'catalog':[]},SCHEMA)
  request=adapter.http.request.call_args.args[1];self.assertIs(request['autoScale'],False);self.assertEqual(request['max_completion_tokens'],2048);self.assertNotIn('response_format',request);self.assertEqual(adapter.http.authorization_prefix,'')
 def test_semantic_provenance_requires_actual_quality_evidence(self):
  from email_agent.application.semantic_mail import validated_model_frame
  self.assertFalse(validated_model_frame({'source':'bytez','model':'Qwen/Qwen3-4B'}))
  self.assertTrue(validated_model_frame({'source':'bytez','model':'Qwen/Qwen3-4B','quality_verified':True}))
 def test_metadata_error_and_empty_candidates_are_explained(self):
  adapter=OpenAICompatibleProvider('bytez','private-fixture')
  with patch.object(JSONTransport,'request',return_value={'error':'Unauthorized','output':None}):
   with self.assertRaises(ModelFailure) as e:adapter.discover()
  self.assertEqual(e.exception.http_status,401)
  with patch.object(JSONTransport,'request',return_value={'error':None,'output':[]}):self.assertEqual(adapter.discover(),[])
  self.assertIn('No compatible',adapter.discovery_info['free_verification_reason'])
 def test_metadata_ceiling_and_bad_response_are_bounded(self):
  adapter=OpenAICompatibleProvider('bytez','private-fixture');adapter.metadata_reserve=Mock(return_value=False)
  with patch.object(JSONTransport,'request') as call:
   with self.assertRaises(ValueError):adapter.discover()
   call.assert_not_called()

 def test_catalog_modelid_recovery_is_bounded_and_empty_is_not_free_eligibility(self):
  failure=ModelFailure('provider_unavailable','withheld',500);failure.safe_context={'reason_class':'catalog_contract_mismatch'}
  adapter=OpenAICompatibleProvider('bytez','private-fixture');adapter.metadata_reserve=Mock(return_value=True)
  with patch.object(JSONTransport,'request',side_effect=[failure,{'error':None,'output':[]}]) as call:
   self.assertEqual(adapter.discover(),[])
  self.assertEqual(adapter.metadata_reserve.call_count,2)
  self.assertIn('modelId=Qwen%2FQwen3-4B',call.call_args.args[0])
  self.assertFalse(adapter.discovery_info['catalog_complete']);self.assertFalse(adapter.discovery_info['account_free_verified'])
  self.assertIn('no accessible',adapter.discovery_info['free_verification_reason'])
  adapter.metadata_reserve=Mock(side_effect=[True,False])
  with patch.object(JSONTransport,'request',side_effect=failure) as call:
   with self.assertRaises(ValueError):adapter.discover()
  call.assert_called_once()

class BytezAPITests(unittest.TestCase):
 setUp=fixture.HybridAPITests.setUp
 api=fixture.HybridAPITests.api
 add=fixture.HybridAPITests.add
 def test_retired_routes_are_hidden_and_rejected_without_provider_calls(self):
  api=self.api();store=self.app.state.hybrid_store
  for provider in ('bytez','openrouter'):
   self.assertNotIn(provider,ACTIVE_PROVIDERS)
   store.register(ModelCapability(provider,'historical-model',8192,free=True))
   with patch.object(OpenAICompatibleProvider,'discover') as discover,patch.object(OpenAICompatibleProvider,'analyze') as analyze:
    response=api.post('/api/hybrid/personal/providers/'+provider,headers=self.headers,json={'enabled':True,'key':'synthetic-private-key','connect_metadata':True})
    self.assertEqual(response.status_code,400,response.text)
    response=api.post('/api/hybrid/personal/providers/'+provider+'/probe',headers=self.headers,json={'approved':True,'free_account_confirmed':True,'model':'historical-model','request_id':'retired'})
    self.assertEqual(response.status_code,400,response.text)
    discover.assert_not_called();analyze.assert_not_called()
  state=api.get('/api/hybrid/personal').json()
  self.assertFalse({'bytez','openrouter'} & {p['provider'] for p in state['providers']})
  self.assertFalse({'bytez','openrouter'} & {m['provider'] for m in state['models']})
  self.assertEqual({'bytez','openrouter'} & {m['provider'] for m in store.models()},{'bytez','openrouter'})
