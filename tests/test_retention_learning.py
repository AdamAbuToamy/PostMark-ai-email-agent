"""Independent retention, account-bound learning and verified Gmail operations."""
import json
import time
import unittest
from dataclasses import replace
from unittest.mock import Mock
import test_tag_pipeline as fixture
from email_agent.application.retention_review import request, validate, InboxRetentionReview
from email_agent.application.promotional_cleanup import PromotionalCleanup
from email_agent.infrastructure.database.retention_store import RetentionStore, record_feedback, current_receipt
from email_agent.infrastructure.database.cleanup_store import SQLiteCleanupStore


class RetentionLearningTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture.TagPipelineTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.semantic=self.fixture.base.store
        self.messages=self.fixture.base.base.messages
        self.assignments=self.fixture.base.base.classifier.assignments
        self.cleanup=SQLiteCleanupStore(self.messages.database_path,self.messages.database_path.parent/'events.db')
        self.cleanup.configure('personal',True,'automatic',[],True,include_existing=True)
        self.store=RetentionStore(self.semantic);self.store.initialize()
        from email_agent.infrastructure.database.action_store import SQLiteActionStore
        self.actions_store=SQLiteActionStore(self.messages.database_path)

    def rows(self): return self.store.select('personal',2)

    def test_review_batches_balance_campaign_metadata_and_unlabelled_inbox(self):
        with self.semantic.connect() as db:ids=[r[0] for r in db.execute("SELECT message_id FROM messages WHERE account_id='personal' ORDER BY message_id")]
        self.assertGreaterEqual(len(ids),4)
        for n,id in enumerate(ids):self.messages.update_labels('personal',id,('INBOX','CATEGORY_PROMOTIONS') if n<3 else ('INBOX',))
        rows=self.rows();self.assertEqual(len(rows),2)
        self.assertEqual({'CATEGORY_PROMOTIONS' in self.messages.get('personal',r['message_id']).label_ids for r in rows},{True,False})
        for id in ids:self.messages.update_labels('personal',id,('INBOX','CATEGORY_PROMOTIONS'))
        self.assertEqual(len(self.rows()),2)

    def verdict(self,rows=None,examples=None,**changes):
        rows=rows or self.rows();examples=examples or []
        summaries,data,schema=request('personal',rows,examples)
        values=[]
        for m in data['messages']:
            value=dict(id=m['id'],action='trash',confidence=.99,advertising=True,protected_value=False,
                reason='Optional campaign without an actual obligation',matching_trash_examples=[],evidence=[m['source_ids'][0]])
            value.update(changes);values.append(value)
        return validate(json.dumps(dict(reviews=values)),rows,summaries,examples)

    def record(self,message,action,account='personal'):
        with self.semantic.connect() as db,db:record_feedback(db,account,message,action,'user')

    def test_review_saves_without_changing_classifications_and_queues_only_verified_trash(self):
        rows=self.rows();self.assertTrue(rows)
        before=[self.assignments.message_details('personal',r['message_id'])['category_id'] for r in rows]
        for row,v in self.verdict(rows):self.assertTrue(self.store.save('personal',row,v,123))
        self.assertEqual(before,[self.assignments.message_details('personal',r['message_id'])['category_id'] for r in rows])
        self.assertEqual(len(self.cleanup.pending('personal',10)),len(rows))
        with self.semantic.connect() as db:
            self.assertEqual(current_receipt(db,'personal',rows[0]['message_id'])['action'],'trash')

    def test_corrected_guard_rechecks_current_skips_once_without_refreshing_evidence(self):
        from email_agent.application.promotional_cleanup import RETENTION_GUARD_VERSION
        row,v=self.verdict()[0];self.assertTrue(self.store.save('personal',row,v,123))
        id=row['message_id']
        with self.semantic.connect() as db:
            stamp=db.execute('SELECT updated_at FROM inbox_retention_reviews WHERE account_id=? AND message_id=?',('personal',id)).fetchone()[0]
        self.cleanup.finish('personal',id,'skipped',dict(reason='Old guard',retention_verified_at=stamp))
        self.cleanup.ingest('personal');item=self.cleanup.item('personal',id)
        self.assertEqual(item['status'],'queued')
        # SQLite versions can round a JSON numeric audit field by one ULP;
        # de-duplication uses the exact source token, not this presentation value.
        self.assertAlmostEqual(item['detail']['queued_evidence_at'],stamp,delta=0.000001)
        with self.semantic.connect() as db:
            token=db.execute("SELECT ? || ':' || printf('%!.17g',updated_at) FROM inbox_retention_reviews WHERE account_id=? AND message_id=?",(RETENTION_GUARD_VERSION,'personal',id)).fetchone()[0]
        self.assertEqual(item['detail']['queued_review_at'],token)
        self.cleanup.finish('personal',id,'skipped',dict(reason='Protected record',retention_verified_at=stamp,retention_guard_version=RETENTION_GUARD_VERSION,retention_review_at=item['detail']['queued_review_at']))
        self.cleanup.ingest('personal');self.assertEqual(self.cleanup.item('personal',id)['status'],'skipped')
        with self.semantic.connect() as db:
            self.assertEqual(db.execute('SELECT updated_at FROM inbox_retention_reviews WHERE account_id=? AND message_id=?',('personal',id)).fetchone()[0],stamp)

    def test_guard_upgrade_does_not_requeue_expired_or_changed_evidence(self):
        row,v=self.verdict()[0];self.assertTrue(self.store.save('personal',row,v,123));id=row['message_id']
        self.cleanup.finish('personal',id,'skipped',dict(reason='Old guard'))
        with self.semantic.connect() as db,db:db.execute('UPDATE inbox_retention_reviews SET updated_at=? WHERE account_id=? AND message_id=?',(time.time()-90000,'personal',id))
        self.cleanup.ingest('personal');self.assertEqual(self.cleanup.item('personal',id)['status'],'skipped')
        with self.semantic.connect() as db,db:db.execute("UPDATE inbox_retention_reviews SET updated_at=?,labels='[]' WHERE account_id=? AND message_id=?",(time.time(),'personal',id))
        self.cleanup.ingest('personal');self.assertEqual(self.cleanup.item('personal',id)['status'],'skipped')

    def test_protected_record_with_both_proof_sources_does_not_loop(self):
        row=self.rows()[0];id=row['message_id'];message=self.messages.get('personal',id)
        self.messages.save(replace(message,subject='Your invoice is ready'))
        row=next(r for r in self.rows() if r['message_id']==id)
        for current,v in self.verdict([row]):self.assertTrue(self.store.save('personal',current,v,123))
        with self.semantic.connect() as db,db:
            db.execute("UPDATE semantic_frames SET payload=json_set(payload,'$.retention.action','trash','$.retention.confidence',0.99,'$.retention.verified_at',?) WHERE account_id=? AND message_id=?",(time.time(),'personal',id))
        provider=Mock();provider.labels.return_value=('INBOX',)
        service=PromotionalCleanup(self.messages,self.assignments,self.cleanup,lambda _:provider,lambda _:True)
        for _ in range(4):service.run('personal')
        provider.apply.assert_not_called()
        self.assertEqual(self.cleanup.item('personal',id)['status'],'skipped')
        with self.semantic.connect() as db:
            n=db.execute("SELECT count(*) FROM cleanup_audit WHERE account_id=? AND message_id=? AND event='skipped'",('personal',id)).fetchone()[0]
        self.assertLessEqual(n,3)

    def test_stale_body_labels_and_feedback_cannot_authorize_cleanup(self):
        row,v=self.verdict()[0];message=self.messages.get('personal',row['message_id'])
        self.messages.save(replace(message,subject='Changed input'))
        self.assertFalse(self.store.save('personal',row,v,123))
        self.assertEqual(self.cleanup.pending('personal',10),[])
        row,v=self.verdict()[0];self.record(row['message_id'],'keep')
        self.assertFalse(self.store.save('personal',row,v,123))

    def test_receipt_invalidated_by_later_keep_and_metadata_change(self):
        row,v=self.verdict()[0];self.assertTrue(self.store.save('personal',row,v,123))
        self.record(row['message_id'],'keep')
        with self.semantic.connect() as db:self.assertIsNone(current_receipt(db,'personal',row['message_id']))
        row,v=self.verdict()[0];self.assertTrue(self.store.save('personal',row,v,124))
        self.messages.update_labels('personal',row['message_id'],('INBOX','IMPORTANT'))
        with self.semantic.connect() as db:self.assertIsNone(current_receipt(db,'personal',row['message_id']))

    def test_manual_feedback_is_account_local_idempotent_and_keep_supersedes_trash(self):
        row=self.rows()[0];id=row['message_id']
        self.record(id,'trash');self.record(id,'trash')
        self.assertEqual(len(self.store.examples('personal',[row])),1)
        self.assertEqual(self.store.examples('university',[row]),[])
        self.record(id,'keep')
        self.assertEqual([v['action'] for v in self.store.examples('personal',[row])],['keep'])
        self.assertEqual(self.cleanup.pending('personal',10),[])

    def test_external_sync_learns_transitions_not_existing_trash_or_automatic_writes(self):
        row=self.rows()[0];id=row['message_id'];message=self.messages.get('personal',id)
        self.messages.save(replace(message,label_ids=('TRASH',)))
        self.assertEqual(self.store.examples('personal',[row])[0]['action'],'trash')
        self.messages.save(replace(message,label_ids=('INBOX',)))
        self.assertEqual(self.store.examples('personal',[row])[0]['action'],'keep')
        self.messages.update_labels('personal',id,('TRASH',))
        self.assertEqual(self.store.examples('personal',[row])[0]['action'],'keep')
        self.messages.save(replace(message,id='never-seen-trash',label_ids=('TRASH',)))
        self.assertEqual(len(self.store.examples('personal',[row])),1)

    def test_external_ambiguous_app_write_is_not_learned(self):
        row=self.rows()[0];id=row['message_id'];message=self.messages.get('personal',id)
        with self.semantic.connect() as db,db:
            db.execute("INSERT INTO cleanup_items(account_id,message_id,revision,status) VALUES(?,?,?,'uncertain')",('personal',id,'x'))
        self.messages.save(replace(message,label_ids=('TRASH',)))
        self.assertEqual(self.store.examples('personal',[row]),[])

    def test_foreign_examples_and_proof_cannot_authorize_a_decision(self):
        for changes in (dict(matching_trash_examples=[999]),dict(evidence=['foreign:excerpt:0']),dict(protected_value=True),dict(confidence=.97),dict(advertising=False)):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.verdict(**changes)

    def test_non_advertising_disposable_mail_needs_a_real_current_user_example(self):
        row=self.rows()[0];self.record(row['message_id'],'trash');examples=self.store.examples('personal',[row])
        self.assertTrue(self.verdict([row],examples,advertising=False,matching_trash_examples=[examples[0]['id']]))
        self.record(row['message_id'],'keep')
        with self.assertRaises(ValueError):self.verdict([row],self.store.examples('personal',[row]),advertising=False,matching_trash_examples=[examples[0]['id']])

    def test_retry_backoff_and_disabled_policy_are_respected(self):
        rows=self.rows();self.store.defer('personal',rows)
        self.assertFalse(set(r['message_id'] for r in rows)&set(r['message_id'] for r in self.rows()))
        self.cleanup.configure('personal',False,'automatic',[],False,include_existing=True)
        self.assertEqual(self.rows(),[])

    def test_no_eligible_model_does_not_submit_or_move_mail(self):
        inference=Mock();inference.options.return_value=[]
        self.assertIsNone(InboxRetentionReview(self.store,Mock(),inference).step('personal'))
        inference.run.assert_not_called();self.assertEqual(self.cleanup.pending('personal',10),[])

    def test_independent_retention_moves_real_provider_labels_even_before_category_approval(self):
        rows=self.rows()
        for row,v in self.verdict(rows):self.assertTrue(self.store.save('personal',row,v,123))
        provider=Mock();provider.labels.return_value=('INBOX',);provider.apply.return_value=('TRASH',)
        service=PromotionalCleanup(self.messages,self.assignments,self.cleanup,lambda _:provider,lambda _:True)
        service.run('personal')
        self.assertEqual(provider.apply.call_count,len(rows))
        for row in rows:
            self.assertIn('TRASH',self.messages.get('personal',row['message_id']).label_ids)
        service.run('personal');self.assertEqual(provider.apply.call_count,len(rows))
        self.assertEqual(self.store.examples('personal',rows),[])

    def test_starred_and_manual_decisions_are_still_protected(self):
        row,v=self.verdict()[0];self.assertTrue(self.store.save('personal',row,v,123))
        self.messages.update_labels('personal',row['message_id'],('INBOX','STARRED'))
        provider=Mock()
        service=PromotionalCleanup(self.messages,self.assignments,self.cleanup,lambda _:provider,lambda _:True)
        service.run('personal');provider.apply.assert_not_called()

    def test_manual_gmail_operation_records_only_verified_outcome(self):
        from email_agent.application.gmail_actions import GmailActions
        row=self.rows()[0];id=row['message_id']
        provider=Mock();provider.labels.return_value=('INBOX',);provider.apply.return_value=('TRASH',)
        def remember(account,message,operation):self.record(message,'trash' if operation=='trash' else 'keep',account)
        actions=GmailActions(self.messages,self.assignments,self.actions_store,lambda _:provider,on_decided=remember)
        preview=actions.preview('personal','trash',[id])
        actions.confirm('personal',preview['id'],True)
        self.assertEqual(self.store.examples('personal',[row])[0]['action'],'trash')
        actions.confirm('personal',preview['id'],True)
        self.assertEqual(len(self.store.examples('personal',[row])),1)

    def test_content_read_observes_external_changes_but_default_updates_do_not_train(self):
        row=self.rows()[0];id=row['message_id']
        self.messages.update_labels('personal',id,('TRASH',),external=True)
        self.assertEqual(self.store.examples('personal',[row])[0]['action'],'trash')
        self.messages.update_labels('personal',id,('INBOX',),external=True)
        self.assertEqual(self.store.examples('personal',[row])[0]['action'],'keep')

    def test_external_restore_protects_exact_message_even_against_old_advertising_proof(self):
        row=self.rows()[0];id=row['message_id'];message=self.messages.get('personal',id)
        self.messages.save(replace(message,label_ids=('TRASH',)))
        self.messages.save(replace(message,label_ids=('INBOX',)))
        self.assertIn('restored by user',self.cleanup.protection('personal',message))
        self.assertNotIn(id,[r['message_id'] for r in self.rows()])

    def test_automatic_recovery_protection_never_becomes_user_training(self):
        row=self.rows()[0]
        self.cleanup.keep_message('personal',row['message_id'],learn=False)
        self.assertEqual(self.store.examples('personal',[row]),[])
        self.assertIn('AI recovery',self.cleanup.protection('personal',self.messages.get('personal',row['message_id'])))

    def test_smaller_authorized_model_can_review_one_message_without_a_larger_batch(self):
        from email_agent.application.hybrid_ai import InferenceResult
        inference=Mock();cap=self.fixture.base.cap
        inference.options.side_effect=[[],[cap]]
        def answer(account,key,ids,system,data,schema,*args,**kwargs):
            m=data['messages'][0]
            v=dict(id=m['id'],action='keep',confidence=.99,advertising=False,protected_value=True,reason='Retained record',matching_trash_examples=[],evidence=[m['source_ids'][0]])
            return InferenceResult(json.dumps(dict(reviews=[v])),cap.provider,cap.model,{},.01),cap
        inference.run.side_effect=answer
        self.assertEqual(InboxRetentionReview(self.store,Mock(),inference).step('personal')['status'],'retention_reviewed')
        self.assertEqual(len(inference.run.call_args.args[2]),1)

    def test_renewed_policy_requeues_prewrite_auth_failure_but_never_an_uncertain_write(self):
        rows=self.rows()
        for row,v in self.verdict(rows):self.assertTrue(self.store.save('personal',row,v,123))
        self.cleanup.finish('personal',rows[0]['message_id'],'failed',dict(reason='Gmail authorization required before any mutation'))
        self.cleanup.finish('personal',rows[1]['message_id'],'uncertain',dict(reason='Provider result requires reconciliation'))
        self.cleanup.pause('personal','Gmail authorization required; reconnect before enabling cleanup')
        self.cleanup.configure('personal',True,'automatic',[],True,include_existing=True)
        self.cleanup.ingest('personal')
        self.assertEqual(self.cleanup.item('personal',rows[0]['message_id'])['status'],'queued')
        self.assertEqual(self.cleanup.item('personal',rows[1]['message_id'])['status'],'uncertain')
