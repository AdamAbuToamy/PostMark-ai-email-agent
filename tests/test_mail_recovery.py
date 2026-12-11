"""Real persistence, fake Gmail and AI: no external messages or model requests."""
import json,time,unittest
from unittest.mock import Mock
import test_excluded_mail_review as fixture
from email_agent.application.mail_recovery import MailRecovery
from email_agent.infrastructure.database.mail_recovery_store import MailRecoveryStore
from email_agent.infrastructure.gmail.capabilities import GmailActionAdapter


class MailRecoveryTests(unittest.TestCase):
 def setUp(self):
  self.f=fixture.ExcludedReviewTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.store=MailRecoveryStore(self.f.semantic);self.store.initialize()
  self.store.configure('personal',True,'Synthetic recovery authorization')
  self.f.service.step('personal',provider='mistral')
  self.remote=Mock();self.remote.labels.side_effect=lambda id:self.f.messages.get('personal',id).label_ids
  self.remote.apply.return_value=('INBOX','UNREAD')
  self.protect=Mock();self.runner=MailRecovery(self.store,self.f.messages,self.f.assignments,lambda _:self.remote,self.protect)
 def attempt(self):
  with self.f.semantic.connect() as db:return dict(db.execute('SELECT * FROM mail_recovery_attempts').fetchone())
 def set_review(self,**changes):
  candidate=self.store.candidate('personal');self.id=candidate['message_id']
  with self.f.semantic.connect() as db,db:
   value=json.loads(db.execute('SELECT result FROM excluded_mail_reviews WHERE message_id=?',(self.id,)).fetchone()[0]);value.update(changes)
   db.execute('UPDATE excluded_mail_reviews SET result=? WHERE message_id=?',(json.dumps(value),self.id))
  return self.id
 def test_verified_real_inbox_path_preserves_assignments_and_is_idempotent(self):
  before=self.f.assignments_snapshot();candidate=self.store.candidate('personal');id=candidate['message_id']
  self.assertEqual(self.runner.step('personal')['status'],'mailbox_restored')
  self.remote.apply.assert_called_once_with('restore_inbox',id,tuple(candidate['labels']))
  self.assertEqual(self.f.messages.get('personal',id).label_ids,('INBOX','UNREAD'))
  self.assertEqual(self.attempt()['status'],'restored');self.assertEqual(before,self.f.assignments_snapshot())
  self.protect.assert_called_once_with('personal',id);self.assertIsNone(self.runner.step('personal'))
  self.assertEqual(self.remote.apply.call_count,1)
 def test_risky_uncertain_or_unproven_ai_output_never_moves_mail(self):
  id=self.store.candidate('personal')['message_id']
  with self.f.semantic.connect() as db:original=json.loads(db.execute('SELECT result FROM excluded_mail_reviews WHERE message_id=?',(id,)).fetchone()[0])
  for changes in [dict(risk='uncertain'),dict(risk='suspicious'),dict(auto_restore_eligible=False),dict(evidence=[]),dict(restore_recommended=False)]:
   with self.subTest(changes=changes):
    with self.f.semantic.connect() as db,db:db.execute('UPDATE excluded_mail_reviews SET result=? WHERE message_id=?',(json.dumps(dict(original,**changes)),id))
    self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_stale_advice_requires_a_fresh_current_contract_review(self):
  with self.f.semantic.connect() as db,db:db.execute('UPDATE excluded_mail_reviews SET updated_at=0')
  self.assertIsNone(self.store.candidate('personal'));self.assertEqual(len(self.f.store.select('personal',6)),4)
 def test_missing_policy_and_other_account_are_protected(self):
  self.assertIsNone(self.runner.step('university'));self.store.configure('personal',False,'Synthetic pause')
  self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_user_dismissal_remains_authoritative(self):
  id=self.f.assignments.reviews('personal')[0]['id'];self.f.assignments.review('personal',id,'dismissed','Leave in Spam/Trash')
  self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_policy_revocation_during_remote_read_prevents_mutation(self):
  def labels(id):
   self.store.configure('personal',False,'Revoked during read');return self.f.messages.get('personal',id).label_ids
  self.remote.labels.side_effect=labels
  self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called();self.assertEqual(self.attempt()['status'],'needs_review')
 def test_changed_body_or_remote_labels_prevents_mutation(self):
  def labels(id):
   self.f.messages.record_search_content('personal',id,'Changed evidence.',complete=True);return self.f.messages.get('personal',id).label_ids
  self.remote.labels.side_effect=labels
  self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_changed_remote_location_prevents_mutation(self):
  self.remote.labels.side_effect=None;self.remote.labels.return_value=('INBOX',)
  self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_global_daily_limit_counts_reserved_and_uncertain_attempts(self):
  self.store.DAILY_LIMIT=0;self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_continuous_recovery_does_not_stop_after_twenty_verified_attempts(self):
  now=time.time()
  with self.f.semantic.connect() as db,db:
   for i in range(20):db.execute("INSERT INTO mail_recovery_attempts VALUES(?,?,?,?,?,'restored','{}',?,?,?)",('personal','old-'+str(i),'fingerprint',1,'prior authorization',now,now,0))
  self.assertIsNotNone(self.store.candidate('personal'))
  self.assertEqual(self.runner.step('personal')['status'],'mailbox_restored')
  self.assertEqual(self.remote.apply.call_count,1)
 def test_claim_is_single_use_across_store_instances(self):
  row=self.store.candidate('personal');self.assertTrue(self.store.claim('personal',row))
  self.assertFalse(MailRecoveryStore(self.f.semantic).claim('personal',row))
 def test_gmail_read_failure_before_mutation_is_queued_and_can_safely_resume(self):
  self.remote.labels.side_effect=TimeoutError('Synthetic read failure')
  self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
  self.assertEqual(self.attempt()['status'],'retry');self.assertIsNone(self.store.candidate('personal'))
  with self.f.semantic.connect() as db,db:db.execute('UPDATE mail_recovery_attempts SET next_check=0')
  self.remote.labels.side_effect=lambda id:self.f.messages.get('personal',id).label_ids
  self.assertEqual(self.runner.step('personal')['status'],'mailbox_restored');self.assertEqual(self.remote.apply.call_count,1)
 def test_interrupted_write_reconciles_read_only_without_repeating_mutation(self):
  id=self.store.candidate('personal')['message_id'];self.remote.apply.side_effect=TimeoutError('Unknown result')
  self.assertIsNone(self.runner.step('personal'));self.assertEqual(self.attempt()['status'],'uncertain')
  with self.f.semantic.connect() as db,db:db.execute('UPDATE mail_recovery_attempts SET next_check=0')
  self.remote.labels.side_effect=None;self.remote.labels.return_value=('INBOX','UNREAD')
  self.assertEqual(self.runner.step('personal')['status'],'mailbox_restored');self.assertEqual(self.remote.apply.call_count,1)
  self.assertEqual(self.f.messages.get('personal',id).label_ids,('INBOX','UNREAD'))
 def test_unconfirmed_interrupted_write_stays_for_human_review(self):
  row=self.store.candidate('personal');self.store.claim('personal',row)
  with self.f.semantic.connect() as db,db:db.execute('UPDATE mail_recovery_attempts SET next_check=0')
  self.assertIsNone(self.runner.step('personal'));self.assertEqual(self.attempt()['status'],'needs_review');self.remote.apply.assert_not_called()
 def test_recovered_mail_enters_existing_ai_classification_queue_first(self):
  from email_agent.infrastructure.database.tag_store import SQLiteTagStore
  tags=SQLiteTagStore(self.f.semantic,self.f.base.work);tags.activate('personal','Synthetic classification test')
  id=self.store.candidate('personal')['message_id']
  backlog='personal-0' if id!='personal-0' else 'personal-1'
  self.f.messages.update_labels('personal',backlog,('INBOX',))
  with self.f.semantic.connect() as db,db:db.execute('UPDATE messages SET internal_date_ms=0 WHERE message_id=?',(id,))
  self.assertEqual(self.runner.step('personal')['status'],'mailbox_restored')
  self.assertEqual(tags.select('personal',1)[0]['message_id'],id)
  with self.f.semantic.connect() as db,db:
   db.execute("UPDATE hybrid_tasks SET reason='Tag pipeline: waiting for retry',due=0 WHERE account_id='personal' AND message_id=?",(id,))
  self.assertEqual(tags.select('personal',1)[0]['message_id'],id)
  with self.f.semantic.connect() as db,db:
   db.execute("UPDATE hybrid_tasks SET due=? WHERE account_id='personal' AND message_id=?",(time.time()+600,id))
  self.assertNotEqual(tags.select('personal',1)[0]['message_id'],id)
 def test_missing_write_authorization_does_not_block_classification(self):
  def missing(_):raise PermissionError('readonly')
  self.runner.provider=missing;self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_gateway_transport_failure_does_not_halt_the_pipeline(self):
  def unavailable(_):raise RuntimeError('Vendor transport failed')
  self.runner.provider=unavailable;self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_adapter_requires_inbox_and_removal_of_both_excluded_labels(self):
  client=Mock();adapter=GmailActionAdapter(client)
  for labels in [('TRASH',),('SPAM','INBOX'),()]:
   client.get_message.return_value={'label_ids':labels}
   with self.assertRaises(ValueError):adapter.apply('restore_inbox','id',('SPAM','TRASH'))
  client.get_message.return_value={'label_ids':('INBOX','UNREAD','custom-label')}
  self.assertEqual(adapter.apply('restore_inbox','id',('SPAM','TRASH')),('INBOX','UNREAD','custom-label'))
  client.delete_permanently.assert_not_called()
 def test_gmail_client_untrashes_then_explicitly_returns_to_inbox_without_delete(self):
  from email_agent.infrastructure.gmail.client import GmailClient
  client=object.__new__(GmailClient);client._service=Mock();client._execute=Mock()
  client.restore_to_inbox('id',('SPAM','TRASH','UNREAD','custom-label'))
  client._service.users().messages().untrash.assert_called_once_with(userId='me',id='id')
  client._service.users().messages().modify.assert_called_once_with(userId='me',id='id',body={'removeLabelIds':['SPAM'],'addLabelIds':['INBOX']})
  self.assertTrue(all(call.kwargs['attempts']==1 for call in client._execute.call_args_list))
  client._service.users().messages().delete.assert_not_called()
 def test_recovery_routes_require_explicit_confirmation_and_existing_write_grant(self):
  from fastapi import FastAPI
  from fastapi.testclient import TestClient
  from email_agent.api.mail_recovery import register_mail_recovery
  app=FastAPI();register_mail_recovery(app,self.store,lambda a:dict(gmail_modify=a=='personal'))
  with TestClient(app,client=('127.0.0.1',123)) as client:
   headers={'X-Email-Agent-Action':'message-management'}
   self.assertEqual(client.get('/api/mail-recovery/university').json()['write_available'],False)
   self.assertEqual(client.post('/api/mail-recovery/personal/policy',json=dict(enabled=True,confirmed=True)).status_code,403)
   self.assertEqual(client.post('/api/mail-recovery/personal/policy',headers=headers,json=dict(enabled=True,confirmed=False)).status_code,400)
   self.assertEqual(client.post('/api/mail-recovery/university/policy',headers=headers,json=dict(enabled=True,confirmed=True)).status_code,409)
   self.assertEqual(client.post('/api/mail-recovery/personal/policy',headers=headers,json=dict(enabled=False,confirmed=True)).status_code,200)
   self.assertFalse(self.store.policy('personal')['enabled'])
 def test_ambiguous_advisory_recommendation_without_automatic_clearance_stays_put(self):
  id=self.store.candidate('personal')['message_id']
  with self.f.semantic.connect() as db,db:
   result=json.loads(db.execute('SELECT result FROM excluded_mail_reviews WHERE message_id=?',(id,)).fetchone()[0]);result.pop('auto_restore_eligible')
   db.execute('UPDATE excluded_mail_reviews SET result=? WHERE message_id=?',(json.dumps(result),id))
  self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
 def test_inconsistent_automatic_clearance_cannot_pass_the_model_contract(self):
  from email_agent.application.excluded_mail_review import request,validate
  with self.f.semantic.connect() as db,db:db.execute('DELETE FROM excluded_mail_reviews')
  rows=self.f.store.select('personal',1);summaries,data,schema=request('personal',rows)
  result=json.loads(self.f.answer(self.f.base.cap,'',data,schema).text);result['reviews'][0]['risk']='uncertain'
  with self.assertRaises(ValueError):validate(json.dumps(result),rows,summaries)
 def test_revoked_grant_blocks_activation_without_enabling_policy(self):
  from fastapi import FastAPI
  from fastapi.testclient import TestClient
  from email_agent.api.mail_recovery import register_mail_recovery
  self.store.configure('personal',False,'Synthetic pause')
  def revoked(_):raise PermissionError('invalid_grant')
  app=FastAPI();register_mail_recovery(app,self.store,lambda _:dict(gmail_modify=True),revoked)
  with TestClient(app,client=('127.0.0.1',123)) as client:
   response=client.post('/api/mail-recovery/personal/policy',headers={'X-Email-Agent-Action':'message-management'},json=dict(enabled=True,confirmed=True))
   self.assertEqual(response.status_code,409);self.assertFalse(self.store.policy('personal')['enabled'])
 def test_revoked_modify_token_stops_claiming_write_capability_until_token_changes(self):
  import tempfile
  from pathlib import Path
  from unittest.mock import patch
  from google.auth.exceptions import RefreshError
  from email_agent.infrastructure.gmail.capabilities import AccountGmail
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);(root/'tokens').mkdir();token=root/'tokens/personal.modify.json';token.write_text('{}');readonly=root/'tokens/personal.json';readonly.write_text('untouched readonly')
   credentials=Mock();credentials.valid=False;credentials.expired=True;credentials.refresh_token='synthetic';credentials.has_scopes.return_value=True
   credentials.refresh.side_effect=RefreshError('invalid_grant',{'error':'invalid_grant'})
   gateway=AccountGmail(root)
   with patch('email_agent.infrastructure.gmail.capabilities.Credentials.from_authorized_user_file',return_value=credentials):
    self.assertTrue(gateway.capabilities('personal')['gmail_modify'])
    with self.assertRaises(PermissionError):gateway.client('personal',write=True)
    self.assertFalse(gateway.capabilities('personal')['gmail_modify']);self.assertEqual(gateway.capabilities('personal')['write_blocking_reason'],'reauthorization_required')
    with self.assertRaises(PermissionError):gateway.client('personal',write=True)
    self.assertEqual(credentials.refresh.call_count,1)
    token.write_text('{"renewed":true}');self.assertTrue(gateway.capabilities('personal')['gmail_modify'])
    self.assertEqual(readonly.read_text(),'untouched readonly')
 def test_reconnecting_or_toggling_does_not_reanalyze_unchanged_current_evidence(self):
  row=self.store.candidate('personal')
  self.store.configure('personal',False,'Synthetic pause');self.store.configure('personal',True,'Synthetic reconnect')
  self.assertEqual(self.store.candidate('personal')['message_id'],row['message_id'])
  self.assertEqual(self.f.store.select('personal',6),[])
 def test_explicit_user_trash_choice_prevents_automatic_recovery_of_that_message(self):
  from email_agent.infrastructure.database.retention_store import record_feedback
  row=self.store.candidate('personal');self.assertIsNotNone(row)
  with self.f.semantic.connect() as db,db:record_feedback(db,'personal',row['message_id'],'trash','user')
  self.assertIsNone(self.runner.step('personal'));self.remote.apply.assert_not_called()
