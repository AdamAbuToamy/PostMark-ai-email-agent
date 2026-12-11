"""Probe-specific failure and lock boundaries, no external providers."""
import json
import unittest
from unittest.mock import patch,Mock,MagicMock
from dataclasses import replace
import test_multi_provider as fixture
from email_agent.application.hybrid_ai import ModelCapability,InferenceResult
from email_agent.application.semantic_mail import SCHEMA
from email_agent.application.model_errors import ModelFailure
from email_agent.infrastructure.ai.hybrid_providers import OpenAICompatibleProvider,JSONTransport
from email_agent.workers.fill_content import fill_lock
from email_agent.infrastructure.gmail.request_policy import sync_lock

class ProbeTests(unittest.TestCase):
    setUp=fixture.MultiProviderAPITests.setUp
    add=fixture.MultiProviderAPITests.add
    api=fixture.MultiProviderAPITests.api
    setup_mistral=fixture.MultiProviderAPITests.setup_mistral
    def test_synthetic_probe_needs_no_gmail_locks_and_reports_real_completion(self):
        api,store=self.setup_mistral()
        def response(provider,model,system,data,schema,**kwargs):
            self.assertIs(data['organization_scope']['synthetic'],True)
            frame=dict(id='m0',category_id='bills',primary_intent='Payment receipt',message_type='Receipt',status='Paid',entity=None,sensitivities=['financial'],confidence=.95,evidence=[dict(field='excerpt',quote=data['messages'][0]['excerpt'][:120])],attributes=[],related_ids=[])
            return InferenceResult(json.dumps(dict(frames=[frame],changes=[])),model.provider,model.model,{},.01)
        with fill_lock(self.root/'data'),sync_lock('personal',self.root/'data'),patch.object(OpenAICompatibleProvider,'analyze',response):
            r=api.post('/api/hybrid/personal/providers/mistral/probe',headers=self.headers,json=dict(approved=True,model='opaque-chat',free_account_confirmed=True,request_id='mail-locks-held'))
        self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()['inference_completed']);self.assertTrue(r.json()['passed']);self.assertFalse(r.json()['quality_qualified'])
    def test_configuration_failure_is_not_key_or_metadata_failure_and_is_durable(self):
        api,store=self.setup_mistral()
        error=ModelFailure('provider_request_rejected','Provider rejected configuration',400);error.safe_context={'param':'response_format'}
        with patch.object(OpenAICompatibleProvider,'analyze',side_effect=error) as call:
            r=api.post('/api/hybrid/personal/providers/mistral/probe',headers=self.headers,json=dict(approved=True,model='opaque-chat',free_account_confirmed=True,request_id='bad-schema'))
        self.assertEqual(r.status_code,200);self.assertEqual(r.json()['diagnostic']['http_status'],400);self.assertEqual(r.json()['requests'],1);self.assertFalse(r.json()['inference_completed']);call.assert_called_once()
        with store.connect() as db:
            self.assertEqual(db.execute('SELECT disabled FROM hybrid_health WHERE provider=\'mistral\'').fetchone()[0],0)
            self.assertIn('response_format',db.execute('SELECT payload FROM hybrid_attempt_diagnostics').fetchone()[0])
        self.assertEqual(api.get('/api/hybrid/university/tests').json()['tests'],[])
    def test_generated_invalid_json_is_a_validation_failure_not_connection_failure(self):
        api,store=self.setup_mistral()
        with patch.object(OpenAICompatibleProvider,'analyze',return_value=InferenceResult('invalid-json','mistral','opaque-chat',{},.01)):
            r=api.post('/api/hybrid/personal/providers/mistral/probe',headers=self.headers,json=dict(approved=True,model='opaque-chat',free_account_confirmed=True,request_id='invalid-json'))
        self.assertTrue(r.json()['inference_completed']);self.assertFalse(r.json()['structured_valid']);self.assertEqual(r.json()['reason'],'semantic_validation_failed')

    def test_quality_evaluation_uses_public_catalog_without_mailbox_consent(self):
        api,store=self.setup_mistral()
        import time
        store.register(ModelCapability('mistral','opaque-chat',64000,free=True),time.time()+86400)
        with patch.object(OpenAICompatibleProvider,'analyze',side_effect=ModelFailure('provider_unavailable','Fixture503',503)) as call:
            result=api.post('/api/hybrid/personal/providers/mistral/evaluate',headers=self.headers,json=dict(approved=True,model='opaque-chat',free_account_confirmed=True,request_id='public-catalog'))
        self.assertEqual(result.status_code,200,result.text)
        catalog=call.call_args.args[2]['catalog']
        self.assertIn('security',{c['id'] for c in catalog});self.assertTrue(all('observed_types' not in c for c in catalog))

class AdapterTests(unittest.TestCase):
    def test_openrouter_http200_error_is_not_malformed_model_output(self):
        for synthetic in (True,False):
            response=MagicMock();response.__enter__.return_value=response;response.status_code=200;response.headers={};response.iter_content.return_value=[json.dumps({'error':{'code':429,'message':'rate limit fixture-private','metadata':{'error_type':'rate_limit_exceeded'}}}).encode()]
            session=MagicMock();session.__enter__.return_value=session;session.request.return_value=response
            transport=JSONTransport('https://openrouter.ai/api/v1','fixture-private');transport.public_diagnostics=synthetic
            with patch('requests.Session',return_value=session),self.assertRaises(ModelFailure) as caught:transport.request('/chat/completions',{})
            self.assertEqual(caught.exception.state,'provider_rate_limited');self.assertEqual(caught.exception.http_status,200);self.assertEqual(caught.exception.code,429)
            self.assertEqual(caught.exception.safe_context['response_envelope'],'http_200_error')
            self.assertNotIn('fixture-private',json.dumps(caught.exception.diagnostic()))

    def test_openrouter_http200_grammar_rejection_retains_schema_failure_code(self):
        response=MagicMock();response.__enter__.return_value=response;response.status_code=200;response.headers={};response.iter_content.return_value=[json.dumps({'error':{'code':400,'message':'Failed to compile json grammar: pattern and maxLength cannot be enforced together'}}).encode()]
        session=MagicMock();session.__enter__.return_value=session;session.request.return_value=response
        with patch('requests.Session',return_value=session),self.assertRaises(ModelFailure) as caught:
            JSONTransport('https://openrouter.ai/api/v1','fixture').request('/chat/completions',{})
        self.assertEqual(caught.exception.code,400);self.assertEqual(caught.exception.http_status,200)
        self.assertEqual(caught.exception.safe_context['reason_class'],'schema_compatibility')
    def test_openrouter_schema_omits_rejected_uniqueitems_without_mutating_local_contract(self):
        from email_agent.application.hybrid_ai import organization_schema
        provider=OpenAICompatibleProvider('openrouter','fixture-private');provider.http=Mock()
        provider.http.request.return_value={'model':'liquid/lfm-2.5-2.6b','choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}
        data={'messages':[{'id':'m0'}],'catalog':[{'id':'bills'}],'organization_scope':{'synthetic':True}}
        provider.analyze(ModelCapability('openrouter','liquid/lfm-2.5-2.6b:free',65536,free=True,structured=True),'fixture',data,SCHEMA)
        payload=provider.http.request.call_args.args[1];schema=payload['response_format']['json_schema']['schema']
        self.assertNotIn('uniqueItems',json.dumps(schema))
        self.assertEqual(schema['properties']['frames']['minItems'],1)
        self.assertTrue(organization_schema(data,SCHEMA)['properties']['frames']['items']['properties']['related_ids']['uniqueItems'])
        self.assertEqual(payload['provider']['max_price'],{'prompt':0,'completion':0})
        self.assertEqual(payload['max_tokens'],2048)
        self.assertNotIn('maxLength',json.dumps(schema))
        self.assertIn('maxLength',json.dumps(SCHEMA))

    def test_output_limit_failure_retains_reported_token_counts_without_content(self):
        provider=OpenAICompatibleProvider('openrouter','fixture-private');provider.http=Mock()
        provider.http.request.return_value={'choices':[{'finish_reason':'length','message':{'content':'untrusted text'}}],'usage':{'prompt_tokens':12,'completion_tokens':2048,'total_tokens':2060,'completion_tokens_details':{'reasoning_tokens':2048}}}
        with self.assertRaises(ModelFailure) as caught:provider.analyze(ModelCapability('openrouter','fixture:free',65536,free=True),'fixture',{'messages':[{'id':'m0'}],'catalog':[]},SCHEMA)
        self.assertEqual(caught.exception.safe_context['reported_usage']['output_tokens'],2048)
        self.assertNotIn('untrusted text',json.dumps(caught.exception.diagnostic()))

    def test_duplicate_related_message_ids_are_still_rejected_locally(self):
        from email_agent.application.semantic_mail import validate_model
        frame=dict(id='m0',primary_intent='Receipt',message_type='Receipt',category_id='bills',status='paid',entity=None,sensitivities=['financial'],confidence=.95,evidence=[{'field':'subject','quote':'Receipt'}],attributes=[],related_ids=['m0','m0'])
        with self.assertRaisesRegex(ValueError,'Invalid relationship scope'):
            validate_model(json.dumps({'frames':[frame],'changes':[]}),[{'id':'m0','subject':'Receipt'}],{},['bills'])

    def test_groq_uses_vendor_schema_subset_without_relaxing_local_schema(self):
        p=OpenAICompatibleProvider('groq','fixture-private');p.http=Mock();p.http.request.return_value={'model':'exact','choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}
        p.analyze(ModelCapability('groq','exact',64000),'System',{'messages':[{'id':'m0'}],'catalog':[]},SCHEMA)
        payload=p.http.request.call_args.args[1]
        self.assertIn('max_completion_tokens',payload);self.assertNotIn('uniqueItems',json.dumps(payload['response_format']));self.assertNotIn('maxItems',json.dumps(payload['response_format']));self.assertIn('maxItems',json.dumps(SCHEMA))
    def test_error_diagnostics_never_echo_prompt_or_credentials(self):
        response=MagicMock();response.__enter__.return_value=response;response.status_code=400;response.headers={};response.iter_content.return_value=iter([json.dumps({'error':{'type':'invalid_request_error','param':'response_format','message':'Secret body fixture-private uniqueItems is unsupported'}}).encode()])
        session=MagicMock();session.__enter__.return_value=session;session.request.return_value=response
        with patch('requests.Session',return_value=session):
            with self.assertRaises(ModelFailure) as caught:JSONTransport('https://api.groq.com','fixture-private').request('/v1',{})
        d=json.dumps(caught.exception.diagnostic());self.assertIn('uniqueItems',d);self.assertNotIn('Secret body',d);self.assertNotIn('fixture-private',d)

    def test_synthetic_error_detail_is_retained_but_account_and_key_are_removed(self):
        response=MagicMock();response.__enter__.return_value=response;response.status_code=400;response.headers={}
        response.iter_content.return_value=iter([json.dumps({'error':{'code':400,'message':'Rejected fixture-private for user@example.test org_example: schema is unsupported'}}).encode()])
        session=MagicMock();session.__enter__.return_value=session;session.request.return_value=response
        transport=JSONTransport('https://api.example.invalid','fixture-private');transport.public_diagnostics=True
        with patch('requests.Session',return_value=session):
            with self.assertRaises(ModelFailure) as caught:transport.request('/v1',{})
        detail=json.dumps(caught.exception.diagnostic());self.assertIn('schema is unsupported',detail)
        for private in ('fixture-private','user@example.test','org_example'):self.assertNotIn(private,detail)

    def test_openrouter_nested_error_is_diagnostic_only_for_synthetic_requests(self):
        error={'error':{'code':400,'message':'Provider returned error','metadata':{'error_type':'invalid_request','provider_code':'bad_schema','raw':json.dumps({'error':{'message':'fixture-private user@example.test uniqueItems unsupported'}}),'flagged_input':'PRIVATE MAIL'}}}
        for synthetic in (False,True):
            response=MagicMock();response.__enter__.return_value=response;response.status_code=400;response.headers={};response.iter_content.return_value=[json.dumps(error).encode()]
            session=MagicMock();session.__enter__.return_value=session;session.request.return_value=response
            transport=JSONTransport('https://openrouter.ai/api/v1','fixture-private');transport.public_diagnostics=synthetic
            with patch('requests.Session',return_value=session),self.assertRaises(ModelFailure) as caught:transport.request('/chat/completions',{})
            diagnostic=caught.exception.diagnostic();text=json.dumps(diagnostic)
            self.assertEqual(diagnostic['context']['provider_code'],'bad_schema')
            self.assertEqual('synthetic_error' in diagnostic['context'],synthetic)
            if synthetic:self.assertIn('uniqueItems unsupported',diagnostic['context']['synthetic_error'])
            for private in ('fixture-private','user@example.test','PRIVATE MAIL'):self.assertNotIn(private,text)
