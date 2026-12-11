"""Cloudflare needs fresh cost proof and scoped conditional consent."""
import json,time,unittest
from dataclasses import asdict
from unittest.mock import patch
import test_hybrid_ai as fixture
from email_agent.infrastructure.database.qualification_store import SQLiteQualificationStore
from test_connected_qualification import CASES
from email_agent.application.model_errors import ModelFailure

class CloudflareActivationTests(unittest.TestCase):
    setUp=fixture.HybridTests.setUp
    cap=fixture.HybridTests.cap
    def proof(self,verified=True,age=0,revision=None):
        with self.hybrid.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS hybrid_discovery(id TEXT PRIMARY KEY,provider TEXT,status TEXT,credential_revision INTEGER,result TEXT)')
            db.execute("INSERT INTO hybrid_discovery VALUES(?,'cloudflare','done',?,?)",(str(time.time_ns()),self.hybrid.credential_revision('cloudflare') if revision is None else revision,json.dumps({'provider_info':{'account_free_verified':verified,'verified_at':time.time()-age,'free_verification_source':'provider_subscriptions_default_free'}})))
    def test_payment_policy_requires_fresh_current_credential_free_plan(self):
        cap=self.cap('cloudflare');self.assertFalse(self.hybrid.payment_allowed('personal',cap))
        self.proof();self.assertTrue(self.hybrid.payment_allowed('personal',cap))
        self.proof(age=86401);self.assertFalse(self.hybrid.payment_allowed('personal',cap))
        self.proof(False);self.assertFalse(self.hybrid.payment_allowed('personal',cap))
        self.proof(revision=99);self.assertFalse(self.hybrid.payment_allowed('personal',cap))
        self.proof();self.hybrid.credential_changed('cloudflare');self.assertFalse(self.hybrid.payment_allowed('personal',cap))
    def test_no_retry_approval_stops_after_a_failed_attempt(self):
        cap=self.cap('groq');q=SQLiteQualificationStore(self.hybrid,CASES,lambda _:True);q.initialize()
        plan=q.preview(['groq']);q.approve(plan['id'],plan['gold_hash'],['groq'],20)
        with self.hybrid.connect() as db:
            payload=json.loads(db.execute('SELECT payload FROM qualification_plans WHERE id=?',(plan['id'],)).fetchone()[0]);payload['allow_retries']=False
            db.execute('UPDATE qualification_plans SET payload=? WHERE id=?',(json.dumps(payload),plan['id']))
            for part in (0,1):db.execute("INSERT INTO qualification_jobs(plan_id,provider,model,candidate,part,case_indexes,capability) VALUES(?,'groq',?,0,?,'[0]',?)",(plan['id'],cap.model,part,json.dumps(asdict(cap))))
            id=db.execute('SELECT MIN(id) FROM qualification_jobs').fetchone()[0]
        q.fail_job({'id':id,'plan_id':plan['id'],'provider':'groq','model':cap.model,'candidate':0,'capability':asdict(cap)},ModelFailure('provider_rate_limited','fixture',429),1)
        with self.hybrid.connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM qualification_jobs WHERE status IN ('pending','retry')").fetchone()[0],0)
    def test_passing_quality_activates_only_explicit_personal_cloudflare_receipt(self):
        cap=self.cap('cloudflare');self.proof();self.hybrid.revoke('personal','cloudflare')
        q=SQLiteQualificationStore(self.hybrid,CASES,lambda _:True);q.initialize();plan=q.preview(['cloudflare'],{'cloudflare':cap.model})
        job={'plan_id':plan['id'],'provider':'cloudflare','model':cap.model,'capability':asdict(cap)}
        summary={'completed':True,'quality_qualified':True,'category_quality':{'en':.95},'workflow_quality':{'en':.95},'task_quality':{'en':{}},'mean_seconds':1,'languages':{'en':{'qualified':True}}}
        with patch('email_agent.infrastructure.database.qualification_store.summarize',return_value=summary):q.certify(plan,job)
        self.assertFalse(self.hybrid.standing('personal','cloudflare'))
        activation={'account':'personal','provider':'cloudflare','model':cap.model,'reference':'explicit-fixture-user-approval','credential_revision':self.hybrid.credential_revision('cloudflare')}
        plan['activation_after_pass']=dict(activation,account='university')
        with patch('email_agent.infrastructure.database.qualification_store.summarize',return_value=summary):q.certify(plan,job)
        self.assertFalse(self.hybrid.standing('university','cloudflare'))
        plan['activation_after_pass']=activation
        with patch('email_agent.infrastructure.database.qualification_store.summarize',return_value=summary):q.certify(plan,job)
        self.assertTrue(self.hybrid.standing('personal','cloudflare'));self.assertFalse(self.hybrid.standing('university','cloudflare'))
        self.assertTrue(self.hybrid.provider('cloudflare')['enabled'])
    def test_inference_does_not_postpone_cloudflare_free_plan_reverification(self):
        from email_agent.application.hybrid_ai import InferenceResult
        cap=self.cap('cloudflare');self.proof();checked=time.time()-100
        with self.hybrid.connect() as db:db.execute("UPDATE hybrid_providers SET last_checked=? WHERE provider='cloudflare'",(checked,))
        attempt=self.hybrid.reserve('personal',cap,'fixture-production',['fixture-mail'],100,100)
        self.hybrid.finish(attempt,'done',InferenceResult('{}','cloudflare',cap.model,{},.1))
        self.assertEqual(self.hybrid.provider('cloudflare')['last_checked'],checked)
