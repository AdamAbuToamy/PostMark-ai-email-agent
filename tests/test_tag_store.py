import json,unittest
from dataclasses import replace
from email_agent.application.tag_analysis import Analysis,VERSION
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application.semantic_mail import public_summary
from email_agent.application.evidence_references import spans
from email_agent.infrastructure.database.tag_store import SQLiteTagStore
import test_direct_review as fixture

class TagStoreTests(unittest.TestCase):
 def setUp(self):
  self.base=fixture.DirectReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
  self.store=SQLiteTagStore(self.base.store,self.base.work);self.store.activate('personal','explicit synthetic test')
  self.rows=list(self.base.store.message_rows('personal',[r['message_id'] for r in self.base.store.snapshot('personal')]).values())
 def analysis(self,row):
  summary=public_summary(row,'m0','full');id,_,text=next((id,f,t) for id,f,t in spans(summary) if f=='excerpt' and t.strip())
  evidence=dict(source_id=id,quote=text[:60])
  return Analysis(row['message_id'],row_fingerprint(row),None,dict(name='Shared research',scope='Recurring collaborative research and its records'),None,'A current research communication',.8,False,(evidence,),tuple())
 def save(self,rows):return self.store.save('personal',rows,[self.analysis(r) for r in rows],'fixture','reader')
 def test_support_is_unique_per_message_and_survives_store_recreation(self):
  self.save(self.rows[:2]);self.save(self.rows[:2])
  self.assertEqual(len(self.store.current_records('personal')),2)
  self.save(self.rows[2:3]);self.assertEqual(len(self.store.current_records('personal')),3)
  rebuilt=SQLiteTagStore(self.base.store,self.base.work)
  self.assertEqual(len(rebuilt.context('personal')['roots']),1)
  with self.base.store.connect() as db:self.assertEqual(db.execute('select count(*) from tag_analyses').fetchone()[0],3)
 def test_changed_body_is_not_current_support_and_is_selected_again(self):
  self.save(self.rows[:2]);id=self.rows[0]['message_id']
  self.base.base.messages.record_search_content('personal',id,'Different current message content',complete=True)
  self.assertEqual(len(self.store.current_records('personal')),1)
  self.assertIn(id,{r['message_id'] for r in self.store.select('personal',3)})
 def test_manual_decision_and_review_race_abort_the_whole_batch(self):
  with self.base.store.connect() as db,db:db.execute("update message_category_assignments set source='manual' where message_id=?",(self.rows[1]['message_id'],))
  with self.assertRaises(ValueError):self.save(self.rows[:2])
  self.assertEqual(self.store.current_records('personal'),[])
  wrong=[dict(self.rows[0],rebuild_id='old-review')]
  with self.assertRaises(ValueError):self.save(wrong)
 def test_one_account_batch_lease_prevents_racing_root_drafts(self):
  owner=self.store.claim('personal');self.assertIsNotNone(owner)
  self.assertIsNone(self.store.claim('personal'));other=self.store.claim('university');self.assertIsNotNone(other)
  self.store.release('personal',owner);self.assertIsNotNone(self.store.claim('personal'))
 def test_tag_mode_does_not_enable_or_expand_provider_permissions(self):
  with self.base.work.connect() as db:before=[tuple(r) for r in db.execute('select provider,enabled from hybrid_providers')]
  self.store.context('personal')
  with self.base.work.connect() as db:self.assertEqual(before,[tuple(r) for r in db.execute('select provider,enabled from hybrid_providers')])

 def test_incomplete_or_duplicate_batch_cannot_persist_partial_evidence(self):
  rows=self.rows[:2]
  with self.assertRaises(ValueError):self.store.save('personal',rows,[self.analysis(rows[0])],'fixture','reader')
  with self.assertRaises(ValueError):self.store.save('personal',rows,[self.analysis(rows[0])]*2,'fixture','reader')
  self.assertEqual(self.store.current_records('personal'),[])

 def test_root_needs_three_unique_messages_and_human_approval(self):
  self.save(self.rows[:2]);root=self.store.current_records('personal')[0]['root_id']
  with self.assertRaises(ValueError):self.store.propose_node('personal',[root],[r['message_id'] for r in self.rows[:2]])
  self.save(self.rows[2:3]);ids=[r['message_id'] for r in self.rows[:3]]
  proposal=self.store.propose_node('personal',[root],ids)
  self.assertEqual(self.store.apply_automatic('personal',proposal)['status'],'awaiting_approval')
  p=next(p for p in self.base.store.proposals('personal') if p['id']==proposal)
  result=self.base.engine.decide('personal',proposal,p['fingerprint'],True)
  self.assertEqual(result['affected'],3)
  self.assertIn((root,),self.store.published_paths('personal'))
  for message in ids:self.assertEqual(self.base.store.message_row('personal',message)['decision']['category_id'],result['category_ids'][0])
 def test_pending_publication_preserves_user_correction_atomically(self):
  self.save(self.rows[:3]);root=self.store.current_records('personal')[0]['root_id'];ids=[r['message_id'] for r in self.rows[:3]]
  proposal=self.store.propose_node('personal',[root],ids)
  with self.base.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id=?",(ids[0],))
  p=next(p for p in self.base.store.proposals('personal') if p['id']==proposal)
  with self.assertRaises(ValueError):self.base.engine.decide('personal',proposal,p['fingerprint'],True)
  self.assertNotIn((root,),self.store.published_paths('personal'))

 def test_repeated_invalid_contract_has_a_temporary_model_scoped_circuit(self):
  model=self.base.cap
  self.store.record_contract_result(model,False)
  self.assertNotIn((model.provider,model.model),self.store.contract_exclusions('personal'))
  self.store.record_contract_result(model,False)
  self.assertIn((model.provider,model.model),self.store.contract_exclusions('personal'))
  self.store.record_contract_result(model,True)
  self.assertNotIn((model.provider,model.model),self.store.contract_exclusions('personal'))
  self.assertTrue(self.base.work.provider(model.provider)['enabled'])

 def test_new_reading_for_an_unapproved_root_is_not_counted_as_old_assignment_success(self):
  from email_agent.infrastructure.database.tag_store import tag_progress
  self.save(self.rows[:3]);root=self.store.current_records('personal')[0]['root_id'];ids=[r['message_id'] for r in self.rows[:3]]
  id=self.store.propose_node('personal',[root],ids);p=next(p for p in self.base.store.proposals('personal') if p['id']==id)
  self.base.engine.decide('personal',id,p['fingerprint'],True)
  row=self.base.store.message_row('personal',ids[0]);analysis=replace(self.analysis(row),new_root=dict(name='Community Programs',scope='Recurring participation in independent community activities'))
  self.store.save('personal',[row],[analysis],'fixture','reader')
  with self.base.store.connect() as db:progress=tag_progress(db,'personal')['review']
  self.assertEqual(progress['assigned'],2);self.assertEqual(progress['analyzed'],3)
  from email_agent.infrastructure.database.continuous_store import ContinuousStore
  self.assertEqual(ContinuousStore(self.base.base.path,self.base.base.messages).progress('personal')['organized'],2)

 def test_approval_survives_only_operational_reason_and_rule_version_updates(self):
  self.save(self.rows[:3]);root=self.store.current_records('personal')[0]['root_id'];ids=[r['message_id'] for r in self.rows[:3]]
  id=self.store.propose_node('personal',[root],ids);p=next(p for p in self.base.store.proposals('personal') if p['id']==id)
  with self.base.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET reason='Refreshed local metadata',rule_version='current-local-metadata' WHERE account_id='personal'")
  result=self.base.engine.decide('personal',id,p['fingerprint'],True)
  self.assertEqual(result['affected'],3)
  self.assertEqual(self.base.store.apply('personal',id)['affected'],0)
 def test_growing_support_does_not_invalidate_unchanged_approval_preview(self):
  self.save(self.rows[:3]);root=self.store.current_records('personal')[0]['root_id'];ids=[r['message_id'] for r in self.rows[:3]]
  id=self.store.propose_node('personal',[root],ids);old=next(p for p in self.base.store.proposals('personal') if p['id']==id)
  self.save(self.rows[3:4]);ids.append(self.rows[3]['message_id'])
  self.assertEqual(self.store.propose_node('personal',[root],ids),id)
  self.assertEqual(self.base.engine.decide('personal',id,old['fingerprint'],True)['affected'],4)
 def test_published_proposals_from_previous_review_are_not_current_or_actionable(self):
  from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
  self.save(self.rows[:3]);root=self.store.current_records('personal')[0]['root_id'];ids=[r['message_id'] for r in self.rows[:3]]
  id=self.store.propose_node('personal',[root],ids);p=next(p for p in self.base.store.proposals('personal') if p['id']==id)
  self.base.engine.decide('personal',id,p['fingerprint'],True)
  FreshOrganizationStore(self.base.store).start('personal',restart_from=self.base.store.rebuild('personal'))
  self.assertTrue(self.base.store.proposals('personal'))
  self.assertEqual(self.base.store.proposals('personal',current_only=True),[])
  with self.assertRaises(ValueError):self.base.engine.decide('personal',id,p['fingerprint'],True)

 def test_matching_new_mail_reuses_an_approved_root_without_requesting_approval_again(self):
  self.save(self.rows[:3]);root=self.store.current_records('personal')[0]['root_id'];ids=[r['message_id'] for r in self.rows[:3]]
  id=self.store.propose_node('personal',[root],ids);p=next(p for p in self.base.store.proposals('personal') if p['id']==id)
  target=self.base.engine.decide('personal',id,p['fingerprint'],True)['category_ids'][0]
  row=self.base.store.message_row('personal',self.rows[3]['message_id'])
  self.store.save('personal',[row],[replace(self.analysis(row),root_id=root,new_root=None)],'fixture','reader')
  member=self.store.propose_node('personal',[root],[row['message_id']])
  result=self.store.apply_automatic('personal',member)
  self.assertEqual(result['affected'],1)
  self.assertEqual(self.base.store.message_row('personal',row['message_id'])['decision']['category_id'],target)

 def test_progress_concurrent_reads_preserve_exact_counts_and_account_isolation(self):
  from concurrent.futures import ThreadPoolExecutor
  from email_agent.infrastructure.database.tag_store import tag_progress
  self.save(self.rows[:3])
  def read(account):
   with self.base.store.connect() as db:return tag_progress(db,account)
  expected=read('personal')
  self.assertEqual(expected['review']['analyzed'],3)
  with ThreadPoolExecutor(max_workers=6) as pool:
   results=list(pool.map(read,['personal']*12))
  self.assertTrue(all(result==expected for result in results))
  self.assertEqual(read('university')['review']['analyzed'],0)
  self.assertEqual(expected['review']['needs_ai'],expected['review']['total']-3)
  self.assertEqual(expected['review']['needs_organization'],expected['review']['total']-expected['review']['assigned'])

 def test_unreadable_input_hold_is_versioned_and_does_not_inflate_analysis_counts(self):
  from email_agent.infrastructure.database.tag_store import tag_progress
  from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
  row=self.store.select('personal',1)[0];id=row['message_id']
  self.assertTrue(self.store.hold_unreadable('personal',row))
  self.assertNotIn(id,{r['message_id'] for r in self.store.select('personal',10)})
  with self.base.store.connect() as db:progress=tag_progress(db,'personal')
  self.assertEqual(progress['review']['analyzed'],0)
  self.assertEqual(progress['review']['needs_review'],1)
  repo=SQLiteMessageCategoryRepository(self.base.base.path)
  self.assertIn(id,{r['message_id'] for r in repo.classification_queue('personal')})
  self.base.base.messages.record_search_content('personal',id,'Readable new current body.',complete=True)
  self.assertIn(id,{r['message_id'] for r in self.store.select('personal',10)})
  with self.base.store.connect() as db:self.assertEqual(tag_progress(db,'personal')['review']['needs_review'],0)
 def test_stale_input_or_manual_decision_cannot_be_held(self):
  row=self.rows[0]
  self.base.base.messages.record_search_content('personal',row['message_id'],'Changed before hold.',complete=True)
  self.assertFalse(self.store.hold_unreadable('personal',row))
  current=self.base.store.message_row('personal',row['message_id'])
  with self.base.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id=?",(row['message_id'],))
  self.assertFalse(self.store.hold_unreadable('personal',current))
 def test_rejection_survives_batch_partner_and_context_change_but_not_changed_input(self):
  from unittest.mock import patch
  row=self.rows[0];cap=self.base.cap
  with patch('email_agent.infrastructure.database.tag_retry_store.time.time',return_value=1000):
   self.store.reject_analysis('personal',row,cap,'invalid_source_reference')
   self.store.context('personal')
   state=self.store.retry_state('personal',[self.rows[1],row])[row['message_id']]
   self.assertIn((cap.provider,cap.model),state['excluded'])
   self.assertEqual(state['failures'],1)
  with patch('email_agent.infrastructure.database.tag_retry_store.time.time',return_value=1061):
   self.assertFalse(self.store.retry_state('personal',[row])[row['message_id']]['excluded'])
  changed=dict(row,body='Different current content')
  self.assertFalse(self.store.retry_state('personal',[changed])[row['message_id']]['excluded'])

 def test_rejection_is_invalidated_by_changed_model_fingerprint_or_credentials(self):
  row=self.rows[0];cap=self.base.cap
  self.store.reject_analysis('personal',row,cap,'invalid_source_reference')
  self.assertTrue(self.store.retry_state('personal',[row])[row['message_id']]['excluded'])
  self.base.work.register(replace(cap,fingerprint='updated-fixture'),9999999999)
  self.assertFalse(self.store.retry_state('personal',[row])[row['message_id']]['excluded'])
  self.base.work.register(cap,9999999999)
  with self.base.work.connect() as db:
   db.execute("INSERT INTO hybrid_credential_revisions VALUES(?,1) ON CONFLICT(provider) DO UPDATE SET revision=revision+1",(cap.provider,))
  self.assertFalse(self.store.retry_state('personal',[row])[row['message_id']]['excluded'])

 def test_input_hold_cannot_resurface_after_user_manually_places_message(self):
  from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
  row=self.rows[0];id=row['message_id']
  self.assertTrue(self.store.hold_unreadable('personal',row))
  with self.base.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual',status='classified' WHERE account_id='personal' AND message_id=?",(id,))
  repo=SQLiteMessageCategoryRepository(self.base.base.path)
  self.assertNotIn(id,{r['message_id'] for r in repo.classification_queue('personal')})

 def test_response_timeout_reduces_batch_temporarily_without_clipping_input(self):
  import time
  self.assertEqual(len(self.store.select('personal',2)),2)
  with self.base.work.connect() as db:
   attempt=db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,status,usage,error,created_at) VALUES('university','mistral','fixture','timeout-fixture','failed',?,'network_unavailable',?)",(json.dumps(dict(task_role='tag_analysis')),time.time())).lastrowid
   db.execute('INSERT INTO hybrid_attempt_diagnostics VALUES(?,?)',(attempt,json.dumps(dict(context=dict(transport_error='ReadTimeout')))))
  self.assertEqual(len(self.store.select('personal',2)),2)
  with self.base.work.connect() as db:db.execute("UPDATE hybrid_attempts SET account_id='personal' WHERE id=?",(attempt,))
  selected=self.store.select('personal',2)
  self.assertEqual(len(selected),1)
  self.assertEqual(selected[0]['body'],self.base.store.message_row('personal',selected[0]['message_id'])['body'])
  with self.base.work.connect() as db:db.execute('UPDATE hybrid_attempts SET created_at=? WHERE id=?',(time.time()-301,attempt))
  self.assertEqual(len(self.store.select('personal',2)),2)

 def test_rejected_head_does_not_starve_untouched_input_after_cooldown(self):
  import time
  row=self.store.select('personal',1)[0]
  self.store.reject_analysis('personal',row,self.base.cap,'semantic_binding_rejected')
  with self.base.store.connect() as db,db:db.execute('UPDATE tag_model_rejections SET until=?',(time.time()-1,))
  next_rows=self.store.select('personal',1)
  self.assertTrue(next_rows);self.assertNotEqual(next_rows[0]['message_id'],row['message_id'])

 def test_corrected_input_is_not_deprioritized_by_its_old_rejection(self):
  import time
  row=self.store.select('personal',1)[0]
  self.store.reject_analysis('personal',row,self.base.cap,'semantic_binding_rejected')
  self.base.base.messages.record_search_content('personal',row['message_id'],row['body']+' A new independent current-body fact.',complete=True)
  next_rows=self.store.select('personal',1)
  self.assertEqual(next_rows[0]['message_id'],row['message_id'])

 def test_corrected_prompt_can_retry_without_resetting_accepted_readings(self):
  from unittest.mock import patch
  from email_agent.application import tag_analysis
  self.save(self.rows[:1]);row=self.rows[1]
  self.store.reject_analysis('personal',row,self.base.cap,'invalid_text_field')
  before=[r['message_id'] for r in self.store.current_records('personal')]
  self.assertTrue(self.store.retry_state('personal',[row])[row['message_id']]['excluded'])
  with patch.object(tag_analysis,'SYSTEM',tag_analysis.SYSTEM+' Explicit corrected wire guidance.'):
   self.assertFalse(self.store.retry_state('personal',[row])[row['message_id']]['excluded'])
   self.assertEqual([r['message_id'] for r in self.store.current_records('personal')],before)
  self.assertTrue(self.store.retry_state('personal',[row])[row['message_id']]['excluded'])

 def test_approval_busy_is_saved_and_resumed_without_another_user_click(self):
  from unittest.mock import patch
  from email_agent.application.organization_contract import PublicationBusy
  self.save(self.rows[:3]);root=self.store.current_records('personal')[0]['root_id'];ids=[r['message_id'] for r in self.rows[:3]]
  id=self.store.propose_node('personal',[root],ids);p=next(p for p in self.base.store.proposals('personal') if p['id']==id)
  with patch.object(self.base.store,'apply',side_effect=PublicationBusy('Synthetic reader is busy')):
   result=self.base.engine.decide('personal',id,p['fingerprint'],True)
  self.assertEqual(result['status'],'approved');self.assertTrue(result['publication_pending']);self.assertFalse(result['publication_verified'])
  self.assertTrue(self.base.store.user_approved('personal',id));self.assertNotIn((root,),self.store.published_paths('personal'))
  self.store.resume_root_merges('personal');self.assertIn((root,),self.store.published_paths('personal'))
  self.store.resume_root_merges('personal')
  with self.base.store.connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='approved'",(id,)).fetchone()[0],1)

 def test_saved_approval_recovery_preserves_a_later_manual_correction(self):
  self.save(self.rows[:3]);root=self.store.current_records('personal')[0]['root_id'];ids=[r['message_id'] for r in self.rows[:3]]
  id=self.store.propose_node('personal',[root],ids);p=next(p for p in self.base.store.proposals('personal') if p['id']==id)
  self.base.store.decide('personal',id,p['fingerprint'],True)
  with self.base.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id=?",(ids[0],))
  self.store.resume_root_merges('personal');self.assertNotIn((root,),self.store.published_paths('personal'))
  with self.base.store.connect() as db:
   self.assertEqual(db.execute("SELECT source FROM message_category_assignments WHERE account_id='personal' AND message_id=?",(ids[0],)).fetchone()[0],'manual')
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(id,)).fetchone()[0],'superseded')

 def test_worker_selection_does_not_require_a_browser_status_get(self):
  with self.base.work.connect() as db:db.execute("DELETE FROM hybrid_tasks WHERE account_id='personal'")
  self.assertTrue(self.store.select('personal',2))
