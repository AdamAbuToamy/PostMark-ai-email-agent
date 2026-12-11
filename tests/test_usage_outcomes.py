"""Request delivery, validation coverage and reliable routing are distinct."""
import unittest
from types import SimpleNamespace
from email_agent.application.hybrid_ai import InferenceResult,ModelCapability,ModelRouter,ModelFailure
from email_agent.infrastructure.database.usage_report import report
import test_performance_usage as fixture
class UsageOutcomeTests(unittest.TestCase):
 def setUp(self):
  self.f=fixture.PerformanceTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
 def test_returned_rejected_unrecorded_and_failed_partition_without_inventing_checks(self):
  cap=self.f.cap('ollama');ids={}
  for key in ('accepted','rejected','unrecorded','failed'):
   id=self.f.hybrid.reserve('personal',cap,key,['m'],100,100);ids[key]=id
   if key=='failed':self.f.hybrid.finish(id,'failed',error=ModelFailure('network_unavailable','Synthetic timeout'))
   else:self.f.hybrid.finish(id,'done',InferenceResult('{}',cap.provider,cap.model,{'purpose':'tag_catalog_route'},.1))
   if key in ('accepted','rejected'):self.f.hybrid.record_organization_result('personal',key,cap,key=='accepted',0,newly_organized=0,validation_scope='catalog_routing')
  result=report(self.f.hybrid);s=result['summary']
  self.assertEqual((s['requests'],s['completed'],s['failed']),(4,3,1))
  self.assertEqual((s['verified'],s['validation_checked'],s['validation_rejected'],s['validation_unrecorded']),(1,2,1,1))
  self.assertEqual(s['completed'],s['verified']+s['validation_rejected']+s['validation_unrecorded'])
  self.assertEqual(s['unchanged_confirmations'],0);self.assertEqual(s['saved_changes'],0);self.assertEqual(s['newly_organized'],0)
  self.assertEqual(s['failure_reasons'],{'network_unavailable':1})
  records={r['id']:r for r in result['records']};self.assertEqual(records[ids['unrecorded']]['validation_status'],'not_recorded');self.assertEqual(records[ids['rejected']]['validation_status'],'rejected')
 def test_load_includes_failed_time_and_counts_instead_of_only_fast_success(self):
  cap=self.f.cap('ollama')
  for key,status,seconds in [('success','done',2),('timeout','failed',40)]:
   id=self.f.hybrid.reserve('personal',cap,key,[],100,100)
   if status=='done':self.f.hybrid.finish(id,status,InferenceResult('{}',cap.provider,cap.model,{'task_role':'tag_analysis'},seconds))
   else:
    with self.f.hybrid.connect() as db:db.execute("UPDATE hybrid_attempts SET usage=?,created_at=strftime('%s','now')-40 WHERE id=?",('{"task_role":"tag_analysis"}',id))
    self.f.hybrid.finish(id,status,error=ModelFailure('network_unavailable','Synthetic timeout'))
  load=self.f.hybrid.role_load('personal','tag_analysis')[(cap.provider,cap.model)]
  self.assertEqual((load['completed_requests'],load['failed_requests']),(1,1));self.assertGreater(load['mean_seconds'],20)
 def test_router_prefers_reliable_eligible_model_and_does_not_expand_permissions(self):
  fast=ModelCapability('zai','fast',10000,structured=True,validated=True,free=True,latency=1)
  stable=ModelCapability('groq','steady',10000,structured=True,validated=True,free=True,latency=3)
  forbidden=ModelCapability('mistral','not-authorized',10000,structured=True,validated=True,latency=.01)
  registry=SimpleNamespace(candidates=lambda account:[fast,stable,forbidden],healthy=lambda *args:True,role_load=lambda *args:{('zai','fast'):{'mean_seconds':1,'completed_requests':1,'failed_requests':20},('groq','steady'):{'mean_seconds':3,'completed_requests':20,'failed_requests':0}})
  chosen=ModelRouter(registry).select('personal','en',100,complexity='tag_analysis')
  self.assertEqual([m.model for m in chosen],['steady','fast'])
 def test_latest_rejected_verdict_supersedes_earlier_acceptance(self):
  cap=self.f.cap('ollama');id=self.f.hybrid.reserve('personal',cap,'rechecked',[],100,100)
  self.f.hybrid.finish(id,'done',InferenceResult('{}',cap.provider,cap.model,{},.1))
  self.f.hybrid.record_organization_result('personal','rechecked',cap,True,0,newly_organized=0)
  self.f.hybrid.record_organization_result('personal','rechecked',cap,False,0,newly_organized=0,issues=[dict(code='stale_evidence')])
  r=report(self.f.hybrid)
  self.assertEqual(r['summary']['verified'],0);self.assertEqual(r['summary']['validation_rejected'],1)
  self.assertEqual(r['records'][0]['validation_status'],'rejected')

 def test_exact_attempt_receipt_survives_credential_rotation_without_cross_binding(self):
  cap=self.f.cap('ollama');id=self.f.hybrid.reserve('personal',cap,'exact',[],100,100)
  self.f.hybrid.finish(id,'done',InferenceResult('{}',cap.provider,cap.model,{},.1))
  with self.f.hybrid.connect() as db:db.execute("INSERT INTO hybrid_credential_revisions VALUES('ollama',1)")
  self.f.hybrid.record_organization_result('personal','exact',cap,True,0,attempt_id=id,newly_organized=0)
  self.assertEqual(report(self.f.hybrid)['summary']['verified'],1)
  self.f.hybrid.record_organization_result('personal','exact',None,True,0,attempt_id=id,validation_scope='merge_review')
  for account,key in [('university','exact'),('personal','different-input')]:
   with self.assertRaises(ValueError):
    self.f.hybrid.record_organization_result(account,key,cap,True,0,attempt_id=id)

 def test_rejection_diagnostics_expose_codes_without_email_text(self):
  cap=self.f.cap('ollama');id=self.f.hybrid.reserve('personal',cap,'diagnostic',[],100,100)
  self.f.hybrid.finish(id,'done',InferenceResult('{}',cap.provider,cap.model,{},.1))
  self.f.hybrid.record_organization_result('personal','diagnostic',cap,False,0,issues=[dict(code='tag_analysis_semantic_binding',reason='missing_primary_purpose'),dict(code='unsafe body text',reason='private email paragraph')])
  record=report(self.f.hybrid)['records'][0]
  self.assertEqual(record['validation_scope'],'classification')
  self.assertEqual(record['validation_issues'][0]['reason'],'missing_primary_purpose')
  self.assertNotIn('private email',str(record));self.assertNotIn('unsafe body text',str(record))
