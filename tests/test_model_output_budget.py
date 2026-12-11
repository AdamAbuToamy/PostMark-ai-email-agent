"""Explicit model output budgets retain old defaults and finite approval bounds."""
import json,time,unittest
from dataclasses import replace
from unittest.mock import Mock
from email_agent.application.hybrid_ai import ModelCapability,ModelRouter
from email_agent.application.semantic_mail import SCHEMA
from email_agent.application.model_errors import ModelFailure
from email_agent.infrastructure.ai.hybrid_providers import OpenAICompatibleProvider
from email_agent.infrastructure.database.qualification_store import SQLiteQualificationStore
import test_hybrid_ai as fixture
from test_connected_qualification import CASES

class OutputBudgetTests(unittest.TestCase):
    setUp=fixture.HybridTests.setUp
    def cap(self):return ModelCapability('mistral','fixture-free',8192,structured=True,free=True,validated=True,quality={'en':.95},output_limit=4096)
    def test_model_limit_is_bounded_and_legacy_default_is_unchanged(self):
        self.assertEqual(ModelCapability('groq','fixture',8192).output_limit,2048)
        for invalid in (True,0,8193,'4096'):
            with self.assertRaises(ValueError):replace(self.cap(),output_limit=invalid)
    def test_cloud_request_uses_exact_model_output_limit(self):
        adapter=OpenAICompatibleProvider('openrouter','synthetic');adapter.http=Mock()
        adapter.http.request.return_value={'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}
        adapter.analyze(self.cap(),'fixture',{'messages':[{'id':'m0'}],'catalog':[]},SCHEMA)
        self.assertEqual(adapter.http.request.call_args.args[1]['max_tokens'],4096)
    def test_router_reserves_context_for_actual_output(self):
        store=Mock();store.candidates.return_value=[self.cap()];store.healthy.return_value=True;store.capacity.return_value=True
        router=ModelRouter(store)
        self.assertEqual(router.select('personal','en',5000),[])
        self.assertEqual(router.select('personal','en',4000),[self.cap()])
    def test_synthetic_scope_cannot_silently_expand_or_send_mail(self):
        cap=self.cap();self.hybrid.register(cap,time.time()+3600)
        self.hybrid.synthetic_scope('old','personal',cap)
        with self.assertRaises(ValueError):self.hybrid.reserve('personal',cap,'old',[],1000,4096,synthetic_scope='old')
        self.hybrid.synthetic_scope('explicit','personal',cap,output_bound=4096)
        with self.assertRaises(ValueError):self.hybrid.reserve('personal',cap,'mail',['private-id'],1000,4096,synthetic_scope='explicit')
        self.assertIsInstance(self.hybrid.reserve('personal',cap,'explicit',[],1000,4096,synthetic_scope='explicit'),int)
    def test_qualification_requires_exact_approved_output_amendment(self):
        cap=self.cap();self.hybrid.register(cap,time.time()+3600)
        q=SQLiteQualificationStore(self.hybrid,CASES,lambda _:True);q.initialize()
        p=q.preview(['mistral'],{'mistral':cap.model})
        job={'plan_id':p['id'],'provider':cap.provider,'model':cap.model,'candidate':0,'capability':dict(self.hybrid.models()[0]['payload']),'case_indexes':[18,19,20]}
        with self.assertRaises(ModelFailure):q.admit(job,1000)
        p['approved_output_amendment']={'provider':cap.provider,'model':cap.model,'per_request_output':4096,'case_indexes':list(range(18,33)),'combined_requests_max':5,'combined_input_max':81920,'combined_output_max':20480}
        with self.hybrid.connect() as db:db.execute('UPDATE qualification_plans SET payload=? WHERE id=?',(json.dumps(p),p['id']))
        q.admit(job,1000)
        with self.assertRaises(ModelFailure):q.admit(dict(job,case_indexes=[0,1,2]),1000)
        with self.assertRaises(ModelFailure):q.admit(dict(job,capability=dict(job['capability'],output_limit=2048)),1000)

    def test_json_mode_recovery_preserves_each_jobs_approved_output_limit(self):
        cap=self.cap();self.hybrid.register(cap,time.time()+3600)
        q=SQLiteQualificationStore(self.hybrid,CASES,lambda _:True);q.initialize()
        p=q.preview(['mistral'],{'mistral':cap.model});q.approve(p['id'],p['gold_hash'],['mistral'],20)
        from email_agent.application.provider_qualification import ProviderQualification
        adapter=Mock();adapter.discover.return_value=[dict(model=cap.model,context=8192,free=True)]
        service=ProviderQualification(q,lambda _:adapter,CASES);service.step()
        with self.hybrid.connect() as db:
            rows=db.execute('SELECT id,capability FROM qualification_jobs WHERE plan_id=? ORDER BY part',(p['id'],)).fetchall()
            old=dict(json.loads(rows[0]['capability']),output_mode='json_object',output_limit=2048)
            db.execute("UPDATE qualification_jobs SET capability=?,status='skipped' WHERE id=?",(json.dumps(old),rows[0]['id']))
            new=dict(json.loads(rows[1]['capability']),output_mode='json_schema',output_limit=4096)
            db.execute('UPDATE qualification_jobs SET capability=? WHERE id=?',(json.dumps(new),rows[1]['id']))
        claimed=q.claim(q.runnable())
        self.assertEqual(claimed['capability']['output_mode'],'json_object')
        self.assertEqual(claimed['capability']['output_limit'],4096)
