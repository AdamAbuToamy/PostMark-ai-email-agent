import json,unittest
from unittest.mock import Mock
from email_agent.application.excluded_mail_review import ExcludedMailReview,request,validate
from email_agent.application.hybrid_ai import HybridInference,InferenceResult
from email_agent.infrastructure.database.excluded_review_store import ExcludedReviewStore
from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
import test_direct_review as fixture

class ExcludedReviewTests(unittest.TestCase):
 def setUp(self):
  self.base=fixture.DirectReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
  self.messages=self.base.base.messages;self.semantic=self.base.store
  self.assignments=SQLiteMessageCategoryRepository(self.base.base.path)
  self.store=ExcludedReviewStore(self.semantic,self.assignments);self.store.initialize()
  for i in range(4):self.messages.update_labels('personal','personal-'+str(i),('SPAM',) if i%2 else ('TRASH',))
  self.store.configure('personal',True,'Explicit synthetic advisory review');self.store.configure('university',True,'Explicit synthetic advisory review')
  self.provider=Mock();self.provider.analyze.side_effect=self.answer
  self.service=ExcludedMailReview(self.store,self.base.work,HybridInference(self.base.work,lambda _:self.provider))
 def answer(self,model,system,data,schema,**kwargs):
  self.assertNotIn('tools',data)
  reviews=[dict(id=m['id'],restore_recommended=i==0,auto_restore_eligible=i==0,risk='none',reason='Current correspondence requires a decision; review the original sender.',evidence=m['source_ids'][:1]) for i,m in enumerate(data['messages'])]
  return InferenceResult(json.dumps(dict(reviews=reviews)),model.provider,model.model,{},.01)
 def assignments_snapshot(self):
  with self.semantic.connect() as db:return [tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
 def test_all_selected_mail_is_reviewed_once_without_assigning_moving_or_deleting_it(self):
  before=self.assignments_snapshot();result=self.service.step('personal',provider='mistral')
  self.assertEqual(result['reviewed'],4);self.assertEqual(result['accepted'],0)
  self.assertEqual(before,self.assignments_snapshot())
  self.assertEqual(len(self.assignments.reviews('personal')),1)
  self.assertEqual(len(self.store.select('personal',4)),0)
  self.assertIsNone(self.service.step('personal',provider='mistral'))
  self.assertEqual(self.provider.analyze.call_count,1)
 def test_cross_message_or_history_reference_is_rejected(self):
  rows=self.store.select('personal',2);summaries,data,schema=request('personal',rows)
  reply=json.loads(self.answer(self.base.cap,'',data,schema).text)
  for handle in ['m1:excerpt:0','m0:history_context:0','m0:subject:0']:
   reply['reviews'][0]['evidence']=[handle]
   with self.assertRaises(ValueError):validate(json.dumps(reply),rows,summaries)
 def test_changed_content_or_labels_cannot_create_a_stale_restoration_proposal(self):
  row=self.store.select('personal',1)[0]
  self.messages.record_search_content('personal',row['message_id'],'Changed current evidence.',complete=True)
  self.assertFalse(self.store.save('personal',row,dict(restore_recommended=True,risk='none',reason='Test',evidence=[])))
  row=self.semantic.message_row('personal',row['message_id']);self.messages.update_labels('personal',row['message_id'],('INBOX',))
  self.assertFalse(self.store.save('personal',row,dict(restore_recommended=True,risk='none',reason='Test',evidence=[])))
  self.assertFalse(self.assignments.reviews('personal'))
 def test_dismissed_manual_placement_decision_is_preserved(self):
  row=self.store.select('personal',1)[0];message=self.messages.get('personal',row['message_id'])
  self.assignments.propose_review(message,'Existing recommendation');id=self.assignments.reviews('personal')[0]['id']
  self.assignments.review('personal',id,'dismissed','User already chose to leave this message')
  self.store.save('personal',row,dict(restore_recommended=True,risk='none',reason='Test',evidence=[]))
  self.assertEqual(self.assignments.reviews('personal')[0]['status'],'dismissed')
 def test_daily_limit_is_shared_across_accounts_and_does_not_expand_consent(self):
  self.store.daily_limit=32
  import time
  with self.semantic.connect() as db,db:db.execute('INSERT INTO excluded_review_budget VALUES(?,31)',(int(time.time()//86400),))
  self.assertTrue(self.store.reserve('personal'))
  self.assertFalse(self.store.reserve('university'));self.assertFalse(self.store.due('university'))
 def test_unknown_labels_and_incomplete_content_are_not_reviewed_as_complete_mail(self):
  with self.semantic.connect() as db,db:
   db.execute("UPDATE messages SET labels_known=0 WHERE message_id='personal-0'")
   db.execute("UPDATE message_content_state SET status='unverified' WHERE message_id='personal-1'")
  self.assertEqual(len(self.store.select('personal',4)),2)
 def test_account_isolation_and_input_change_invalidate_only_the_matching_cache(self):
  self.service.step('personal',provider='mistral')
  self.assertEqual(self.store.select('personal',4),[])
  self.messages.record_search_content('personal','personal-0','A new current body requiring fresh analysis.',complete=True)
  self.assertEqual([r['message_id'] for r in self.store.select('personal',4)],['personal-0'])
  self.assertFalse(self.store.select('university',4))

 def test_revoked_review_policy_cannot_publish_an_inflight_recommendation(self):
  row=self.store.select('personal',1)[0]
  self.store.configure('personal',False,'Explicit synthetic pause')
  self.assertFalse(self.store.save('personal',row,dict(restore_recommended=True,risk='none',reason='Test',evidence=[])))
  self.assertFalse(self.assignments.reviews('personal'))

 def test_one_bad_message_does_not_discard_its_verified_batch_peer(self):
  from email_agent.application.excluded_mail_review import validate_members
  rows=self.store.select('personal',2);summaries,data,schema=request('personal',rows)
  value=json.loads(self.answer(self.base.cap,'',data,schema).text)
  value['reviews'][0]['evidence']=['m1:excerpt:0']
  accepted,rejected=validate_members(json.dumps(value),rows,summaries)
  self.assertEqual([r['message_id'] for r,item in accepted],[rows[1]['message_id']])
  self.assertEqual([r['message_id'] for r in rejected],[rows[0]['message_id']])

 def test_legacy_unknown_classification_cannot_erase_current_ai_review(self):
  row=self.store.select('personal',1)[0]
  self.store.save('personal',row,dict(restore_recommended=True,risk='none',reason='Verified current need',evidence=[]))
  self.assignments.propose_review(self.messages.get('personal',row['message_id']),None)
  self.assertEqual(self.assignments.reviews('personal')[0]['status'],'proposed')
  self.messages.record_search_content('personal',row['message_id'],'New evidence establishes no current need.',complete=True)
  row=self.semantic.message_row('personal',row['message_id'])
  self.store.save('personal',row,dict(restore_recommended=False,risk='none',reason='No current need',evidence=[]))
  self.assertEqual(self.assignments.reviews('personal')[0]['status'],'superseded')

 def test_unseen_mail_precedes_a_stale_previously_reviewed_message(self):
  row=self.store.select('personal',1)[0]
  self.store.save('personal',row,dict(restore_recommended=False,risk='none',reason='No present need',evidence=[]))
  with self.semantic.connect() as db,db:
   db.execute("UPDATE excluded_mail_reviews SET version='older-contract',updated_at=0 WHERE message_id=?",(row['message_id'],))
  selected=self.store.select('personal',1)
  self.assertNotEqual(selected[0]['message_id'],row['message_id'])

 def test_continuous_review_has_no_artificial_daily_32_request_ceiling(self):
  import time
  with self.semantic.connect() as db,db:db.execute('INSERT INTO excluded_review_budget VALUES(?,320)',(int(time.time()//86400),))
  self.assertTrue(self.store.reserve('personal'));self.assertFalse(self.store.reserve('personal'))
  self.assertTrue(self.store.reserve('university'))

 def test_failed_head_message_waits_without_blocking_other_unseen_mail(self):
  row=self.store.select('personal',1)[0];due=self.store.defer('personal',row,'synthetic rejected reply')
  self.assertGreater(due,__import__('time').time())
  self.assertNotIn(row['message_id'],[v['message_id'] for v in self.store.select('personal',6)])
  self.assertTrue(self.store.select('personal',6))
  with self.semantic.connect() as db,db:db.execute('UPDATE excluded_review_retries SET retry_at=0')
  returned=next(v for v in self.store.select('personal',6) if v['message_id']==row['message_id'])
  self.assertEqual(returned['mailbox_retry_generation'],1)

 def test_old_restoration_recommendation_is_rechecked_before_old_negative_advice(self):
  self.service.step('personal',provider='mistral')
  with self.semantic.connect() as db,db:
   db.execute("UPDATE excluded_mail_reviews SET version='older-contract',updated_at=1")
   target=db.execute("SELECT message_id FROM excluded_mail_reviews WHERE json_extract(result,'$.restore_recommended')=1").fetchone()[0]
   db.execute('UPDATE excluded_mail_reviews SET updated_at=2 WHERE message_id=?',(target,))
  self.assertEqual(self.store.select('personal',1)[0]['message_id'],target)
  self.assertEqual(self.provider.analyze.call_count,1)
 def test_rejected_model_is_not_retried_on_unchanged_body_after_wait_generation_changes(self):
  original=self.answer
  def invalid(model,system,data,schema,**kwargs):
   result=original(model,system,data,schema,**kwargs);value=json.loads(result.text)
   value['reviews'][0]['evidence']=['foreign:excerpt:0']
   return InferenceResult(json.dumps(value),model.provider,model.model,{},.01)
  self.provider.analyze.side_effect=invalid
  self.service.step('personal',provider='mistral');self.assertEqual(self.provider.analyze.call_count,1)
  with self.semantic.connect() as db,db:
   db.execute('UPDATE excluded_review_policy SET due=0');db.execute('UPDATE excluded_review_retries SET retry_at=0')
  self.service.step('personal',provider='mistral')
  self.assertEqual(self.provider.analyze.call_count,1)
 def test_prompt_correction_can_retry_previously_rejected_evidence(self):
  from unittest.mock import patch
  from email_agent.application import excluded_mail_review as module
  self.provider.analyze.side_effect=lambda model,*args,**kwargs:InferenceResult('{"reviews":[]}',model.provider,model.model,{},.01)
  self.service.step('personal',provider='mistral')
  with self.semantic.connect() as db,db:
   db.execute('UPDATE excluded_review_policy SET due=0');db.execute('UPDATE excluded_review_retries SET retry_at=0')
  self.provider.analyze.side_effect=self.answer
  with patch.object(module,'SYSTEM',module.SYSTEM+' Explicit corrected contract.'):
   result=self.service.step('personal',provider='mistral')
  self.assertEqual(self.provider.analyze.call_count,2);self.assertGreater(result['reviewed'],0)