import time,unittest
from dataclasses import replace
from unittest.mock import Mock,patch
from email_agent.application.hybrid_ai import HybridInference,InferenceResult
from email_agent.application.model_errors import ModelFailure
from email_agent.application.semantic_mail import SCHEMA
import test_hybrid_ai as fixture

class RequestAdmissionTests(unittest.TestCase):
 setUp=fixture.HybridTests.setUp
 cap=fixture.HybridTests.cap
 add=fixture.HybridTests.add
 seed=fixture.HybridTests.seed
 def capacity_failure(self,model):
  attempt=self.hybrid.reserve('personal',model,'oversized',['m'],40000,2048)
  failure=ModelFailure('provider_rate_limited','Safe fixture',413,413)
  failure.safe_context=dict(type='tokens',code='rate_limit_exceeded',limit_window='minute',quota_headers={'x-ratelimit-limit-tokens':'8000'})
  self.hybrid.finish(attempt,'failed',error=failure)
  return attempt
 def test_reported_413_capacity_prevents_oversized_retries_but_permits_small_requests(self):
  model=self.cap('groq');self.capacity_failure(model)
  self.assertFalse(self.hybrid.request_capacity(model,20000));self.assertTrue(self.hybrid.request_capacity(model,1000))
  self.assertTrue(self.hybrid.request_capacity(replace(model,model='different-model'),20000))
 def test_capacity_fact_is_bound_to_credential_and_model_revision(self):
  model=self.cap('groq');self.capacity_failure(model)
  self.assertTrue(self.hybrid.request_capacity(replace(model,fingerprint='changed'),20000))
  self.hybrid.credential_changed('groq');self.assertTrue(self.hybrid.request_capacity(model,20000))
 def test_missing_or_corrupt_diagnostic_never_crashes_or_invents_a_limit(self):
  model=self.cap('groq');attempt=self.capacity_failure(model)
  with self.hybrid.connect() as db:db.execute("UPDATE hybrid_attempt_diagnostics SET payload='not-json' WHERE attempt_id=?",(attempt,))
  self.assertTrue(self.hybrid.request_capacity(model,20000))
 def test_invalid_configuration_is_not_repeated_and_other_authorized_model_continues(self):
  first=self.cap('gemini',.99);second=self.cap('groq',.98)
  a,b=Mock(),Mock();a.analyze.side_effect=ModelFailure('provider_request_rejected','Invalid argument',400,400)
  b.analyze.side_effect=lambda m,*args,**kw:InferenceResult('{}',m.provider,m.model,{},.01)
  run=HybridInference(self.hybrid,{'gemini':a,'groq':b}.__getitem__)
  for key in ('one','two'):
   if key=='two':
    with self.hybrid.connect() as db:db.execute("UPDATE hybrid_health SET until=0 WHERE provider='gemini'")
   result,_=run.run('personal',key,['m'],'Same request contract',{},SCHEMA,'en','cloud',preferred=[('gemini',first.model)])
   self.assertEqual(result.provider,'groq')
  self.assertEqual(a.analyze.call_count,1);self.assertEqual(b.analyze.call_count,2)
  self.assertTrue(self.hybrid.request_admitted(first,'changed-contract'))
 def test_invalid_contract_guard_expires_without_changing_provider_permissions(self):
  model=self.cap('gemini');before={a:self.hybrid.account_allows(a,'gemini') for a in ('personal','university')}
  attempt=self.hybrid.reserve('personal',model,'bad',['m'],100,100)
  failure=ModelFailure('provider_request_rejected','Invalid argument',400);failure.safe_context={'request_contract':'contract'}
  self.hybrid.finish(attempt,'failed',error=failure)
  self.assertFalse(self.hybrid.request_admitted(model,'contract'))
  with patch('email_agent.infrastructure.database.request_admission.time.time',return_value=time.time()+3601):self.assertTrue(self.hybrid.request_admitted(model,'contract'))
  self.assertEqual({a:self.hybrid.account_allows(a,'gemini') for a in before},before)

 def test_a_valid_saved_result_remains_replayable_during_request_contract_wait(self):
  from email_agent.application.hybrid_ai import organization_schema
  from email_agent.application.semantic_mail import digest
  model=self.cap('gemini');schema=organization_schema({},SCHEMA);contract=digest(['Same system',schema])
  attempt=self.hybrid.reserve('personal',model,'cached',['m'],100,100)
  self.hybrid.finish(attempt,'done',InferenceResult('{}',model.provider,model.model,{},.01))
  bad=self.hybrid.reserve('personal',model,'bad',['m'],100,100)
  failure=ModelFailure('provider_request_rejected','Invalid argument',400);failure.safe_context={'request_contract':contract}
  self.hybrid.finish(bad,'failed',error=failure);self.assertFalse(self.hybrid.request_admitted(model,contract))
  provider=Mock();result,_=HybridInference(self.hybrid,lambda _:provider).run('personal','cached',['m'],'Same system',{},SCHEMA,'en','cloud')
  self.assertEqual(result.text,'{}');provider.analyze.assert_not_called()

 def test_different_failure_classes_do_not_inflate_outage_backoff(self):
  model=self.cap('gemini')
  with self.hybrid.connect() as db:db.execute("INSERT OR REPLACE INTO hybrid_health VALUES(?,?,20,0,0,'provider_request_rejected')",(model.provider,model.model))
  attempt=self.hybrid.reserve('personal',model,'new-outage',['m'],100,100)
  self.hybrid.finish(attempt,'failed',error=ModelFailure('provider_unavailable','Temporary outage',503))
  with self.hybrid.connect() as db:row=db.execute('SELECT failures,until FROM hybrid_health WHERE provider=? AND model=?',(model.provider,model.model)).fetchone()
  self.assertEqual(row['failures'],1);self.assertLess(row['until'],time.time()+90)
 def test_historical_mixed_outage_repair_preserves_explicit_quota_and_retry_after(self):
  from email_agent.infrastructure.database.request_admission import repair_mixed_streaks
  model=self.cap('gemini')
  first=self.hybrid.reserve('personal',model,'invalid-before-outage',['m'],100,100)
  self.hybrid.finish(first,'failed',error=ModelFailure('provider_request_rejected','Invalid configuration',400))
  with self.hybrid.connect() as db:db.execute('UPDATE hybrid_health SET until=0 WHERE provider=?',(model.provider,))
  second=self.hybrid.reserve('personal',model,'outage-after-invalid',['m'],100,100)
  failure=ModelFailure('provider_unavailable','Outage',503);failure.retry_after=180
  self.hybrid.finish(second,'failed',error=failure);quota=time.time()+7200
  with self.hybrid.connect() as db:
   db.execute("UPDATE hybrid_health SET failures=20,until=? WHERE provider=? AND model=?",(time.time()+3600,model.provider,model.model))
   db.execute("INSERT OR REPLACE INTO hybrid_health VALUES(?,'*',9,?,0,'provider_rate_limited')",(model.provider,quota))
  for _ in range(2):repair_mixed_streaks(self.hybrid)
  with self.hybrid.connect() as db:
   row=db.execute('SELECT failures,until FROM hybrid_health WHERE provider=? AND model=?',(model.provider,model.model)).fetchone()
   explicit=db.execute("SELECT until FROM hybrid_health WHERE provider=? AND model='*'",(model.provider,)).fetchone()[0]
  self.assertEqual(row['failures'],1);self.assertGreater(row['until'],time.time()+150);self.assertLess(row['until'],time.time()+200);self.assertEqual(explicit,quota)
  with self.hybrid.connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM hybrid_events WHERE event='failure_streak_repaired'").fetchone()[0],1)
