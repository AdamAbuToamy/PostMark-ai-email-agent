"""Opt-in local mail previews, truthful phases, provenance and privacy boundaries."""
import unittest,json,time
import test_control_center as fixture
from email_agent.application.semantic_mail import local_frame,SEMANTIC_VERSION

class LiveMailTests(unittest.TestCase):
 setUp=fixture.ControlCenterTests.setUp
 api=fixture.ControlCenterTests.api
 add=fixture.ControlCenterTests.add
 def seed(self,account='personal',id='synthetic-mail'):
  self.add(id,'Synthetic receipt '+account,account)
  self.messages.record_search_content(account,id,'Payment received. Your order has shipped. '+'x'*900,complete=True)
  store=self.app.state.hybrid_store
  with store.connect() as db:
   attempt=db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,created_at,lease_until) VALUES(?,'mistral','synthetic-model',?,?,?)",(account,'mail:'+id,time.time()-10,time.time()+100)).lastrowid
   db.execute('INSERT INTO hybrid_attempt_messages VALUES(?,?,?)',(attempt,account,id))
  return attempt
 def feed(self,api,account='personal'):
  response=api.get(f'/api/control/{account}?activity_only=true&include_mail=true');self.assertEqual(response.status_code,200);self.assertEqual(response.headers['cache-control'],'no-store');return response.json()['mail_activity']
 def test_preview_is_opt_in_and_account_scoped(self):
  api=self.api();self.seed();self.seed('university','other-mail')
  normal=api.get('/api/control/personal?activity_only=true').json();self.assertNotIn('mail_activity',normal)
  rows=self.feed(api);self.assertTrue(all(r['account']=='personal' for r in rows));message=rows[0]['messages'][0]
  self.assertEqual(message['subject'],'Synthetic receipt personal');self.assertEqual(len(message['preview']),600);self.assertIsNone(message['summary']);self.assertEqual(rows[0]['phase'],'analyzing')
  self.assertNotIn('other-mail',json.dumps(rows));self.assertEqual(api.get('/api/control/missing?include_mail=true').status_code,400)
 def test_finished_response_is_not_a_saved_decision_and_raw_output_is_private(self):
  api=self.api();attempt=self.seed()
  with self.app.state.hybrid_store.connect() as db:
   db.execute("UPDATE hybrid_attempts SET status='done',finished_at=? WHERE id=?",(time.time(),attempt))
   db.execute('INSERT INTO hybrid_responses VALUES(?,?)',(attempt,'SECRET_UNACCEPTED_RESPONSE_AND_REASONING'))
  rows=self.feed(api);self.assertEqual(rows[0]['phase'],'validating');self.assertFalse(rows[0]['verified']);self.assertNotIn('SECRET_UNACCEPTED',json.dumps(rows))
  with self.app.state.hybrid_store.connect() as db:db.execute("INSERT INTO hybrid_events(account_id,event,detail) VALUES('personal','organization_verified',?)",(json.dumps(dict(attempt_id=attempt,verified=False,category_changes=0)),))
  row=self.feed(api)[0];self.assertEqual(row['phase'],'needs_evidence');self.assertIsNone(row['messages'][0]['decision'])
 def test_saved_decision_and_evidence_use_committed_result(self):
  api=self.api();attempt=self.seed();store=self.app.state.semantic_organizer.store
  with store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id='orders',source='automatic',status='classified' WHERE account_id='personal' AND message_id='synthetic-mail'")
  row=store.message_row('personal','synthetic-mail');frame=local_frame(row);frame.update(source='mistral',provider='mistral',model='synthetic-model',quality_verified=True,understood=True,analysis_reason=None,primary_intent='Paid purchase receipt',evidence=[dict(field='excerpt',quote='Payment received.')]);store.put_frame(row,frame,SEMANTIC_VERSION)
  with self.app.state.hybrid_store.connect() as db:
   db.execute("UPDATE hybrid_attempts SET status='done',finished_at=?,seconds=2 WHERE id=?",(time.time(),attempt))
   db.execute("INSERT INTO classification_audit(account_id,message_id,before_json,after_json) VALUES('personal','synthetic-mail',?,?)",(json.dumps({'category_id':'other'}),json.dumps({'category_id':'orders','source':'automatic'})))
   db.execute("INSERT INTO hybrid_events(account_id,event,detail) VALUES('personal','organization_verified',?)",(json.dumps(dict(attempt_id=attempt,verified=True,category_changes=1)),))
  result=self.feed(api)[0];self.assertEqual(result['phase'],'saved');self.assertEqual(result['messages'][0]['decision']['category_id'],'orders');self.assertTrue(result['messages'][0]['decision']['changed']);self.assertEqual(result['messages'][0]['summary'],'Paid purchase receipt');self.assertEqual(result['messages'][0]['evidence'][0]['quote'],'Payment received.')
 def test_expired_claim_is_not_analyzing(self):
  api=self.api();attempt=self.seed()
  with self.app.state.hybrid_store.connect() as db:db.execute('UPDATE hybrid_attempts SET lease_until=? WHERE id=?',(time.time()-1,attempt))
  self.assertEqual(self.feed(api)[0]['phase'],'interrupted')
 def test_foreign_account_link_is_not_followed(self):
  api=self.api();attempt=self.seed();self.add('private-university','University private synthetic','university')
  with self.app.state.hybrid_store.connect() as db:db.execute('INSERT INTO hybrid_attempt_messages VALUES(?,?,?)',(attempt,'university','private-university'))
  self.assertNotIn('University private synthetic',json.dumps(self.feed(api)))

 def test_context_witnesses_are_not_shown_as_primary_targets(self):
  api=self.api();attempt=self.seed();self.add('context-mail','Context only')
  with self.app.state.hybrid_store.connect() as db:
   db.execute("INSERT INTO hybrid_attempt_messages VALUES(?,'personal','context-mail')",(attempt,))
   db.execute("INSERT INTO hybrid_events(account_id,event,detail) VALUES('personal','routing_selected',?)",(json.dumps(dict(attempt_id=attempt,target_message_ids=['synthetic-mail'])),))
  self.assertEqual([m['id'] for m in self.feed(api)[0]['messages']],['synthetic-mail'])
 def test_collection_wait_is_distinct_from_failed_or_weak_evidence(self):
  api=self.api();attempt=self.seed()
  with self.app.state.hybrid_store.connect() as db:
   db.execute("UPDATE hybrid_attempts SET status='done',finished_at=? WHERE id=?",(time.time(),attempt))
   db.execute("INSERT INTO hybrid_events(account_id,event,detail) VALUES('personal','organization_verified',?)",(json.dumps(dict(attempt_id=attempt,verified=False,message_id='synthetic-mail',deferred_reason='collection_navigation_required')),))
  self.assertEqual(self.feed(api)[0]['phase'],'waiting_context')

 def test_legacy_failed_request_does_not_guess_target_from_context_witnesses(self):
  api=self.api();attempt=self.seed();self.add('context-mail','Context only')
  with self.app.state.hybrid_store.connect() as db:
   db.execute("INSERT INTO hybrid_attempt_messages VALUES(?,'personal','context-mail')",(attempt,))
   db.execute("UPDATE hybrid_attempts SET status='failed',error='network_unavailable' WHERE id=?",(attempt,))
   db.execute("INSERT INTO hybrid_events(account_id,event,detail) VALUES('personal','routing_selected',?)",(json.dumps(dict(attempt_id=attempt,task_role='review')),))
  result=self.feed(api)[0];self.assertEqual(result['messages'],[]);self.assertEqual(result['phase'],'failed')
