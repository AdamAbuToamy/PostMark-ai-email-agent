"""Cloudflare credential/metadata setup cannot grant inference or mailbox access."""
import json
import unittest
from unittest.mock import patch
import test_hybrid_api as fixture
from email_agent.application.hybrid_ai import ACTIVE_PROVIDERS,SETUP_PROVIDERS
from email_agent.infrastructure.ai.hybrid_providers import OpenAICompatibleProvider,JSONTransport

class CloudflareSetupOnlyTests(unittest.TestCase):
    setUp=fixture.HybridAPITests.setUp
    api=fixture.HybridAPITests.api
    add=fixture.HybridAPITests.add
    def test_metadata_connection_preserves_private_key_and_blocks_inference(self):
        api=self.api();store=self.app.state.hybrid_store
        self.assertIn('cloudflare',SETUP_PROVIDERS);self.assertIn('cloudflare',ACTIVE_PROVIDERS)
        def metadata(adapter):
            self.assertTrue(adapter.metadata_reserve())
            adapter.discovery_info={'account_free_verified':False,'free_verification_reason':'Account plan verification HTTP 403'}
            self.assertEqual(adapter.http.origin,'https://api.cloudflare.com/client/v4/accounts/'+'a'*32+'/ai/v1')
            self.assertEqual(adapter.http.key,'private-fixture-token')
            return [dict(model='@cf/vendor/text-model',context=8192,free=True,structured=False)]
        url='/api/hybrid/personal/providers/cloudflare'
        with patch.object(OpenAICompatibleProvider,'discover',metadata),patch.object(OpenAICompatibleProvider,'analyze') as inference:
            first=api.post(url,headers=self.headers,json={'enabled':False,'key':'private-fixture-token','cloudflare_account_id':'a'*32,'connect_metadata':True})
            self.assertEqual(first.status_code,200,first.text)
            second=api.post(url,headers=self.headers,json={'enabled':False,'cloudflare_account_id':'a'*32,'connect_metadata':True})
            self.assertEqual(second.status_code,200,second.text)
            for action,payload in [('',{'enabled':True}),('/probe',{'approved':True,'free_account_confirmed':True,'model':'@cf/vendor/text-model','request_id':'unapproved'})]:
                self.assertEqual(api.post(url+action,headers=self.headers,json=payload).status_code,400)
            inference.assert_not_called()
        state=api.get('/api/hybrid/personal').json();item=next(p for p in state['providers'] if p['provider']=='cloudflare')
        self.assertEqual(item['setup_status'],'Needs free-tier verification');self.assertIn('403',item['next_action'])
        self.assertNotIn('private-fixture-token',json.dumps(state))
        self.assertFalse(item['enabled']);self.assertFalse(item['routing_active'])
        self.assertFalse(store.standing('personal','cloudflare'));self.assertFalse(store.standing('university','cloudflare'))
        self.assertFalse(any(m.provider=='cloudflare' for m in store.candidates('personal')))
    def test_missing_or_invalid_account_rejected_before_saving_token_or_network(self):
        api=self.api();url='/api/hybrid/personal/providers/cloudflare'
        with patch.object(JSONTransport,'request') as transport:
            for fields,status in [({},400),({'cloudflare_account_id':'bad'},422),({'endpoint':'https://evil.invalid'},400)]:
                response=api.post(url,headers=self.headers,json={'enabled':False,'key':'private-fixture-token',**fields})
                self.assertEqual(response.status_code,status,response.text)
            transport.assert_not_called()
        self.assertFalse((self.root/'data/hybrid-secrets/cloudflare').exists())
