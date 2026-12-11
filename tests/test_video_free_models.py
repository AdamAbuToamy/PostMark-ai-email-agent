"""Video claims never turn unknown or untested endpoints into mailbox authority."""
import time,unittest
from unittest.mock import Mock
from email_agent.application.hybrid_ai import ModelCapability,ACTIVE_PROVIDERS
from email_agent.infrastructure.ai.hybrid_providers import OpenAICompatibleProvider
import test_hybrid_api as fixture

class VideoFreeCatalogTests(unittest.TestCase):
 def test_pricing_is_required_and_random_router_is_not_a_qualified_model(self):
  adapter=OpenAICompatibleProvider('openrouter','synthetic-key');adapter.http=Mock();adapter.http.request.side_effect=[{'data':{'is_free_tier':True}},{'data':[
   {'id':'synthetic/free:free','pricing':{'prompt':'0','completion':'0'},'supported_parameters':['response_format']},
   {'id':'synthetic/paid:free','pricing':{'prompt':'0','completion':'0','request':'1'}},
   {'id':'synthetic/unknown:free'},
   {'id':'openrouter/free','pricing':{'prompt':'0','completion':'0'}}]}]
  models=adapter.discover();self.assertEqual([m['model'] for m in models if m['free']],['synthetic/free:free'])
  self.assertNotIn('nvidia',ACTIVE_PROVIDERS);self.assertNotIn('bytez',ACTIVE_PROVIDERS)

 def test_metadata_authentication_and_request_ceiling_are_enforced(self):
  adapter=OpenAICompatibleProvider('openrouter','synthetic-key');adapter.http=Mock();adapter.http.request.return_value={'data':[]}
  with self.assertRaisesRegex(ValueError,'authenticated'):adapter.discover()
  adapter.http.request.assert_called_once_with('/key')
  adapter.http.reset_mock();adapter.http.request.return_value={'data':{'is_free_tier':True}}
  adapter.metadata_reserve=Mock(side_effect=[True,False])
  with self.assertRaisesRegex(ValueError,'scope exhausted'):adapter.discover()
  adapter.http.request.assert_called_once_with('/key')

class VideoFreeAPITests(unittest.TestCase):
 setUp=fixture.HybridAPITests.setUp
 api=fixture.HybridAPITests.api
 add=fixture.HybridAPITests.add
 def test_only_current_free_models_are_exposed_and_discovery_does_not_qualify(self):
  api=self.api();store=self.app.state.hybrid_store
  for name,free,until in [('current:free',True,time.time()+3600),('expired:free',True,0),('paid',False,time.time()+3600)]:store.register(ModelCapability('openrouter',name,8192,structured=True,free=free),until)
  models=api.get('/api/hybrid/personal').json()['models'];self.assertEqual([m['model'] for m in models if m['provider']=='openrouter'],[])
  self.assertEqual(store.candidates('personal'),[]);self.assertEqual(len([m for m in store.models() if m['provider']=='openrouter']),3)
  self.assertFalse(store.provider('openrouter')['enabled'])
