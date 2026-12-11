"""A Cloudflare cooldown neither pauses other providers nor explains every task."""
import time
import unittest
from email_agent.application.control_center import organization_state,waiting_detail
from email_agent.application.hybrid_ai import ModelRouter
import test_hybrid_ai as fixture


class WaitSummaryTests(unittest.TestCase):
    def test_mixed_rejections_are_not_reported_as_an_account_wide_rate_limit(self):
        reasons={'blocked':195,'no_qualified_model':235,'provider_cooldown':179,'quality_escalation':47}
        state=organization_state(True,[],656,reasons)
        self.assertEqual(state,'Waiting for eligible model')
        detail=waiting_detail(state,reasons,[123],[])
        self.assertEqual(detail['code'],'mixed_wait')
        self.assertEqual(detail['reasons'],reasons)
        self.assertEqual(detail['retry_at'],123)

    def test_ready_and_active_work_keep_priority_over_other_provider_limits(self):
        reasons={'provider_cooldown':99,'quality_escalation':20,'ready':1}
        self.assertEqual(organization_state(True,[],120,reasons),'Queued')
        self.assertEqual(organization_state(True,[{'provider':'mistral'}],120,reasons),'Processing')

    def test_quota_only_work_still_shows_real_rate_limiting(self):
        self.assertEqual(organization_state(True,[],5,{'provider_cooldown':4,'blocked':1}),'Rate limited')


class IndependentProviderTests(unittest.TestCase):
    setUp=fixture.HybridTests.setUp
    cap=fixture.HybridTests.cap

    def test_available_rejected_model_is_not_itself_reported_as_rate_limited(self):
        from email_agent.application.routing_reason import explain
        mistral=self.cap('mistral');groq=self.cap('groq')
        states={(mistral.provider,mistral.model):dict(reason='ready',resume_at=None),(groq.provider,groq.model):dict(reason='provider_cooldown',resume_at=12345)}
        code,reason,resume=explain([mistral,groq],[mistral,groq],('en',),100,[(mistral.provider,mistral.model)],states)
        self.assertEqual(code,'quality_escalation');self.assertEqual(resume,12345)
        self.assertIn('could not verify',reason)
        self.assertEqual(organization_state(True,[],1,{code:1}),'Needs stronger evidence')

    def test_cloudflare_429_does_not_block_mistral_or_zai(self):
        self.cap('mistral');self.cap('zai',model='glm-4.5-flash')
        with self.hybrid.connect() as db:
            for model in ('*','cloudflare-fixture'):
                db.execute("INSERT OR REPLACE INTO hybrid_health VALUES('cloudflare',?,1,?,0,'provider_rate_limited')",(model,time.time()+3600))
        self.assertTrue(self.hybrid.healthy('mistral','evaluated-fixture'))
        self.assertTrue(self.hybrid.healthy('zai','glm-4.5-flash'))
        self.assertEqual({m.provider for m in ModelRouter(self.hybrid).select('personal','en',1000)},{'mistral','zai'})
