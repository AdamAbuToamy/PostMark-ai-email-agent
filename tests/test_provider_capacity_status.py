"""Connection/qualification does not imply currently available inference capacity."""
import unittest
from unittest.mock import patch
from email_agent.application.hybrid_ai import ModelCapability
import test_hybrid_api as fixture

class ProviderCapacityStatusTests(unittest.TestCase):
    setUp=fixture.HybridAPITests.setUp
    api=fixture.HybridAPITests.api
    add=fixture.HybridAPITests.add
    def test_memory_block_is_visible_without_calling_a_provider(self):
        api=self.api();store=self.app.state.hybrid_store
        store.register(ModelCapability('ollama','fixture-local',16384,structured=True,free=True,validated=True,quality={'he':1},fingerprint='fixture'))
        store.configure('ollama',True)
        with patch.object(store,'resource_admission',return_value=False):
            result=api.get('/api/hybrid/personal')
        self.assertEqual(result.status_code,200)
        local=next(p for p in result.json()['providers'] if p['provider']=='ollama')
        self.assertEqual(local['capacity_reason'],'local_resource_pressure')
        self.assertEqual(local['readiness'],'Memory constrained')
        self.assertFalse(local['routing_active'])
        self.assertEqual(local['setup_status'],'Memory constrained')
        self.assertIn('measured host memory',local['next_action'])

    def test_provider_billing_block_is_not_setup_or_a_bad_key(self):
        import time
        api=self.api();store=self.app.state.hybrid_store
        response=api.post('/api/hybrid/personal/providers/mistral',headers=self.headers,json={'enabled':False,'key':'fixture-private-key'})
        self.assertEqual(response.status_code,200)
        with store.connect() as db:
            db.execute("INSERT OR REPLACE INTO hybrid_health VALUES('mistral','*',1,?,0,'provider_budget_exhausted')",(time.time()+3600,))
        result=api.get('/api/hybrid/personal');self.assertEqual(result.status_code,200)
        mistral=next(p for p in result.json()['providers'] if p['provider']=='mistral')
        # A configured provider must report its actual billing block regardless
        # of whether its current free-model catalog needs refreshing.
        self.assertTrue(mistral['configured'])
        self.assertEqual(mistral['setup_status'],'Provider budget exhausted')
        self.assertEqual(mistral['readiness'],'Provider budget exhausted')
        self.assertIn('402',mistral['next_action'])

if __name__=='__main__':unittest.main()
