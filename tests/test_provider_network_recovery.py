"""Recovered transport must not clear quota, outage or authorization circuits."""
import time,unittest
from unittest.mock import patch,MagicMock
import requests
import test_hybrid_api as fixture
from email_agent.infrastructure.ai.hybrid_providers import JSONTransport,OpenAICompatibleProvider

class ProviderNetworkRecoveryTests(unittest.TestCase):
    setUp=fixture.HybridAPITests.setUp
    api=fixture.HybridAPITests.api
    add=fixture.HybridAPITests.add
    def ready(self):
        api=self.api();store=self.app.state.hybrid_store
        api.post('/api/hybrid/personal/providers/groq',headers=self.headers,json={'key':'synthetic-private-key','enabled':False})
        store.configure('groq',True);return api,store
    def test_recovery_clears_only_network_circuit_and_never_invokes_model(self):
        _,s=self.ready();future=time.time()+3600
        with s.connect() as d:
            d.execute("INSERT OR REPLACE INTO hybrid_health VALUES('groq','m',5,?,0,'network_unavailable')",(future,))
            d.execute("INSERT OR REPLACE INTO hybrid_health VALUES('groq','*',5,?,0,'provider_rate_limited')",(future,))
            d.execute("INSERT OR REPLACE INTO hybrid_health VALUES('groq','outage',5,?,0,'provider_unavailable')",(future,))
        with patch.object(JSONTransport,'reachable',return_value=True) as probe,patch.object(OpenAICompatibleProvider,'analyze') as infer:
            self.app.state.maintain_cloud_network();probe.assert_called_once();infer.assert_not_called()
        with s.connect() as d:
            self.assertEqual(d.execute("SELECT until FROM hybrid_health WHERE provider='groq' AND model='m'").fetchone()[0],0)
            self.assertEqual(d.execute("SELECT until FROM hybrid_health WHERE provider='groq' AND model='*'").fetchone()[0],future)
            self.assertEqual(d.execute("SELECT until FROM hybrid_health WHERE provider='groq' AND model='outage'").fetchone()[0],future)
        self.assertFalse(s.healthy('groq','m'))
    def test_unreachable_or_disabled_provider_retains_wait(self):
        _,s=self.ready();future=time.time()+3600
        with s.connect() as d:d.execute("INSERT OR REPLACE INTO hybrid_health VALUES('groq','m',5,?,0,'network_unavailable')",(future,))
        with patch.object(JSONTransport,'reachable',return_value=False):self.app.state.maintain_cloud_network()
        with s.connect() as d:self.assertEqual(d.execute("SELECT until FROM hybrid_health WHERE provider='groq' AND model='m'").fetchone()[0],future)
        s.configure('groq',False)
        with patch.object(JSONTransport,'reachable') as probe:self.app.state.maintain_cloud_network();probe.assert_not_called()
    def test_probe_sends_no_key_or_body_and_excludes_rate_limit_and_outage(self):
        transport=JSONTransport('https://api.groq.com/openai/v1','synthetic-private-key')
        session=MagicMock();response=MagicMock();session.__enter__.return_value=session;session.head.return_value.__enter__.return_value=response
        for status,expected in [(401,True),(404,True),(429,False),(503,False)]:
            response.status_code=status
            with patch('requests.Session',return_value=session):self.assertEqual(transport.reachable(),expected)
        kwargs=session.head.call_args.kwargs
        self.assertNotIn('headers',kwargs);self.assertNotIn('json',kwargs);self.assertFalse(session.trust_env)
        session.head.side_effect=requests.ConnectionError('fixture')
        with patch('requests.Session',return_value=session):self.assertFalse(transport.reachable())
    def test_shared_runtime_does_not_call_network_interruption_a_quota_limit(self):
        api,s=self.ready();self.add('net','Synthetic independent message')
        self.messages.record_search_content('personal','net','Complete synthetic message.',complete=True);s.reconcile_other('personal');future=time.time()+3600
        s.route_task('personal','net','fixture','waiting_cloud','Waiting',code='provider_cooldown',resume_at=future)
        with s.connect() as d:
            d.execute("INSERT INTO automation_accounts(account_id,enabled) VALUES('personal',1) ON CONFLICT(account_id) DO UPDATE SET enabled=1")
            d.execute("INSERT INTO local_organization_policy(account_id,enabled) VALUES('personal',1) ON CONFLICT(account_id) DO UPDATE SET enabled=1")
            d.execute("INSERT OR REPLACE INTO hybrid_account_providers VALUES('personal','groq',1,0)")
            d.execute("INSERT OR REPLACE INTO hybrid_health VALUES('groq','m',5,?,0,'network_unavailable')",(future,))
        result=api.get('/api/control/personal?activity_only=true').json()
        self.assertEqual(result['state'],'Waiting for provider')
        self.assertEqual(result['wait_detail']['code'],'network_unavailable')
        self.assertIn('connection',result['wait_detail']['summary'])
