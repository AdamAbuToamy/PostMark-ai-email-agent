"""Current-review activity must not consume obsolete queue state or counters."""
import json,time,unittest
import test_tag_pipeline as fixture
from email_agent.application.tag_analysis import SYSTEM
from email_agent.application.semantic_mail import digest
from email_agent.infrastructure.database.activity_store import SQLiteActivityStore
from email_agent.infrastructure.database.continuous_store import ContinuousStore
from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
from email_agent.infrastructure.database.usage_report import report

class TagActivityTests(unittest.TestCase):
 setUp=fixture.TagPipelineTests.setUp
 answer=fixture.TagPipelineTests.answer
 step=fixture.TagPipelineTests.step
 def activity(self,**kwargs):
  work=ContinuousStore(self.base.base.path,self.base.base.messages)
  return SQLiteActivityStore(work,self.base.work).activity('personal',**kwargs)
 def enable(self):
  with self.base.work.connect() as db:db.execute("INSERT INTO automation_accounts(account_id,enabled) VALUES('personal',1) ON CONFLICT(account_id) DO UPDATE SET enabled=1")
 def test_missing_body_and_poisoned_legacy_queue_cannot_hide_readable_mail(self):
  self.enable();self.base.base.add('missing-body','No readable body')
  with self.base.work.connect() as db:
   db.execute("UPDATE hybrid_tasks SET status='waiting_body',reason='Old stage'")
   db.execute("INSERT INTO hybrid_tasks(account_id,message_id,content_key,status,reason) VALUES('personal','orphan','missing','blocked','Obsolete review')")
  result=self.activity(light=True)
  self.assertEqual(result['state'],'Queued');self.assertEqual(result['message_counts']['ready'],4)
  self.assertGreater(result['message_counts']['waiting_body'],0)
  self.assertEqual(result['wait_detail']['code'],'ready')
 def test_current_running_model_and_real_batch_size_are_visible(self):
  self.enable();model=self.base.cap
  ids=[r['message_id'] for r in self.evidence.select('personal',2)]
  id=self.base.work.reserve('personal',model,'live-tag-fixture',ids,100,100)
  self.base.work.record_route(id,'personal',model,'en',100,[],role='tag_analysis',prompt_digest=digest(SYSTEM),review_id=self.base.store.rebuild('personal'))
  result=self.activity(light=True)
  self.assertEqual(result['state'],'Processing');self.assertEqual(len(result['active']),1)
  self.assertEqual(result['active'][0]['id'],id);self.assertEqual(result['active'][0]['model'],model.model)
  self.assertEqual(result['active'][0]['message_count'],2)
  self.assertEqual(result['active'][0]['task'],'Analyzing mail and tags')
 def test_reset_starts_counters_and_feed_at_zero_without_deleting_request_history(self):
  self.enable();self.step();self.step()
  old=self.activity(light=False,include_mail=True)
  self.assertEqual(old['message_counts']['analyzed'],4);self.assertEqual(old['completed_1h'],2)
  self.assertEqual(len(old['history']),2)
  previous=old['review_id']
  FreshOrganizationStore(self.base.store).start('personal',restart_from=previous,keep_recent_days=3)
  fresh=self.activity(light=False,include_mail=True)
  self.assertNotEqual(fresh['review_id'],previous)
  self.assertEqual(fresh['message_counts']['analyzed'],0);self.assertEqual(fresh['message_counts']['assigned'],0)
  self.assertEqual(fresh['completed_1h'],0);self.assertEqual(fresh['history'],[]);self.assertEqual(fresh['mail_activity'],[])
  self.assertEqual(report(self.base.work,current_review=True)['summary']['requests'],0)
  self.assertEqual(report(self.base.work)['summary']['requests'],2)
 def test_request_count_is_distinct_from_saved_message_count(self):
  self.step();r=self.activity(light=True)
  self.assertEqual(r['completed_1h'],1);self.assertEqual(r['message_counts']['analyzed'],2)
  self.assertEqual(r['message_counts']['assigned'],0)
 def test_fresh_review_deletes_obsolete_queue_entries_and_exclusions(self):
  with self.base.work.connect() as db:
   db.execute("INSERT INTO hybrid_tasks(account_id,message_id,content_key,status,reason) VALUES('personal','orphan','missing','blocked','Old task')")
  FreshOrganizationStore(self.base.store).start('personal',restart_from=self.base.store.rebuild('personal'))
  with self.base.work.connect() as db:self.assertFalse(db.execute("SELECT 1 FROM hybrid_tasks WHERE message_id='orphan'").fetchone())
 def test_legacy_reconcile_does_not_reinterpret_saved_tags(self):
  self.step()
  with self.base.work.connect() as db:before=[tuple(r) for r in db.execute("SELECT message_id,status,reason FROM hybrid_tasks WHERE account_id='personal' ORDER BY message_id")]
  self.base.work.reconcile_other('personal')
  with self.base.work.connect() as db:after=[tuple(r) for r in db.execute("SELECT message_id,status,reason FROM hybrid_tasks WHERE account_id='personal' ORDER BY message_id")]
  self.assertEqual(before,after)

 def test_provider_recovery_wait_is_not_reported_as_missing_email_content(self):
  self.enable();self.base.base.add('missing-body','No readable body')
  with self.base.work.connect() as db:db.execute('INSERT OR REPLACE INTO hybrid_health VALUES(?,?,?,?,?,?)',('mistral',self.base.cap.model,1,time.time()+100,0,'provider_unavailable'))
  result=self.activity(light=True)
  self.assertEqual(result['state'],'Waiting for provider')
  self.assertEqual(result['wait_detail']['code'],'provider_cooldown')
  self.assertEqual(result['model_availability'],'cooldown')
  self.assertEqual(result['message_counts']['ready'],4)
  self.assertTrue(result['provider_waits'])

 def test_fresh_review_has_new_request_identity_and_cannot_reuse_previous_reply(self):
  self.step();self.step();calls=self.provider.analyze.call_count
  previous=self.base.store.rebuild('personal')
  FreshOrganizationStore(self.base.store).start('personal',restart_from=previous)
  self.step()
  self.assertEqual(self.provider.analyze.call_count,calls+1)
  result=self.activity(light=True)
  self.assertEqual(result['completed_1h'],1)
  self.assertEqual(result['message_counts']['analyzed'],2)

 def test_failed_request_retains_new_task_and_review_provenance(self):
  from email_agent.application.hybrid_ai import ModelFailure
  self.provider.analyze.side_effect=ModelFailure('provider_unavailable','Synthetic outage')
  self.step()
  result=report(self.base.work,current_review=True,task='tag_analysis')
  self.assertEqual(result['summary']['requests'],1);self.assertEqual(result['summary']['failed'],1)
  self.assertEqual(result['records'][0]['task'],'tag_analysis')

 def test_saved_analysis_is_not_misreported_as_a_classification_into_other(self):
  self.step();feed=self.activity(light=True,include_mail=True)['mail_activity']
  self.assertEqual(feed[0]['phase'],'saved')
  self.assertTrue(all(message['summary'] for message in feed[0]['messages']))
  self.assertTrue(all(message['decision'] is None for message in feed[0]['messages']))

 def test_current_scope_uses_indexed_candidate_sets_instead_of_scanning_history(self):
  from email_agent.infrastructure.database.activity_scope import review_scope
  with self.base.work.connect() as db:
   clause,args,_=review_scope(db,'personal')
   plan=db.execute('EXPLAIN QUERY PLAN SELECT id FROM hybrid_attempts a WHERE a.account_id=? AND ('+clause+') ORDER BY id DESC LIMIT 25',('personal',*args)).fetchall()
  text=' '.join(str(tuple(r)) for r in plan)
  self.assertIn('hybrid_review_attempt_window',text)
  self.assertIn('hybrid_review_route_window',text)
 def test_recorded_413_is_displayed_as_capacity_without_rewriting_failure_history(self):
  from email_agent.application.model_errors import ModelFailure
  failure=ModelFailure('provider_rate_limited','Safe fixture',413,413)
  failure.safe_context=dict(type='tokens',code='rate_limit_exceeded',limit_window='minute',quota_headers={'x-ratelimit-limit-tokens':'8000'})
  self.provider.analyze.side_effect=failure;self.step()
  feed=self.activity(light=True,include_mail=True)['mail_activity']
  self.assertEqual(feed[0]['phase'],'failed');self.assertEqual(feed[0]['error_code'],'context_exceeded')
  with self.base.work.connect() as db:self.assertEqual(db.execute('SELECT error FROM hybrid_attempts ORDER BY id DESC LIMIT 1').fetchone()[0],'provider_rate_limited')