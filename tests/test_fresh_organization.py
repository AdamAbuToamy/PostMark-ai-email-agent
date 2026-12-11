"""Fresh local Inbox: archive, approve, reuse, reject, and recover without Gmail."""
import json,unittest
from copy import deepcopy
from unittest.mock import Mock,patch
import test_automatic_sections_policy as fixture
from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore
from email_agent.infrastructure.database.continuous_store import ContinuousStore
from email_agent.infrastructure.database.sqlite_history_store import SQLiteHistoryStore
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.semantic_mail import SEMANTIC_VERSION
from email_agent.application.local_organization_agent import LocalOrganizationAgent

class FreshInboxTests(unittest.TestCase):
 setUp=fixture.AutomaticSectionsTests.setUp
 add=fixture.AutomaticSectionsTests.add
 prepare=fixture.AutomaticSectionsTests.prepare
 seed=fixture.AutomaticSectionsTests.seed
 service=fixture.AutomaticSectionsTests.service
 evidence=fixture.AutomaticSectionsTests.evidence
 def start(self):
  self.evidence();SQLiteHistoryStore(self.path);ContinuousStore(self.path,self.messages).initialize()
  self.hybrid=SQLiteHybridStore(self.path);self.hybrid.initialize()
  self.fresh=FreshOrganizationStore(self.store)
  self.before_university=self.service().snapshot('university')
  return self.fresh.start('personal')
 def frames(self,name='Community projects'):
  for i in range(4):
   row=self.store.message_row('personal',f'personal-{i}');frame=deepcopy(row['semantic'])
   frame.update(review_decision_version='direct-review-1',understood=True,analysis_reason=None,category_hint='other',suggested_category_id=None,quality_verified=True,document_quality_verified=True,section_proposal_quality_verified=True,proposed_primary_missing=True,rebuild_id=self.store.rebuild('personal'),attributes=dict(category_domain='education',category_name=name,category_kind='domain',category_scope='Ongoing collaborative environmental research projects'))
   self.store.put_frame(row,frame,SEMANTIC_VERSION)
 def proposal(self):
  self.frames();rows=list(self.store.message_rows('personal',[f'personal-{i}' for i in range(4)]).values())
  id=self.engine.propose_change('personal',dict(action='create',name='Community projects',sources=[],message_ids=[r['message_id'] for r in rows],dimension=None,reason='Independent recurring community project purpose',publication_kind='category'),source='local',rows=rows)
  return next(p for p in self.store.proposals('personal') if p['id']==id)
 def test_repeated_fresh_review_removes_old_section_hints_but_keeps_their_history(self):
  self.start();self.frames()
  with self.store.connect() as db,db:
   row=db.execute("SELECT payload FROM semantic_frames WHERE account_id='personal' AND message_id='personal-0'").fetchone()
   frame=json.loads(row[0]);frame.update(proposed_section_name='Old discovered group',section_fit={'old':True},navigation_fits={'old':True},section_unresolved=True,structure_proof={'old':True},quality_feedback='Obsolete automatic critique',fit_rejection_count=2)
   db.execute("UPDATE semantic_frames SET payload=? WHERE account_id='personal' AND message_id='personal-0'",(json.dumps(frame),))
  result=self.fresh.start('personal',restart_from=self.store.rebuild('personal'))
  current=self.store.message_row('personal','personal-0')['semantic']
  for key in ('proposed_section_name','section_fit','navigation_fits','section_unresolved','structure_proof','quality_feedback','fit_rejection_count'):self.assertNotIn(key,current)
  self.assertEqual({c['id'] for c in self.store.catalog('personal')},{'other'})
  with self.store.connect() as db:
   history=db.execute("SELECT before_json FROM semantic_frame_history WHERE account_id='personal' AND message_id='personal-0' ORDER BY id DESC LIMIT 1").fetchone()
  self.assertIn('Old discovered group',history[0])

 def test_pending_fresh_feedback_cleanup_preserves_assignments_and_repeats_safely(self):
  self.start()
  before=[r['decision'] for r in self.store.snapshot('personal')]
  with self.store.connect() as db,db:
   raw=db.execute("SELECT payload FROM semantic_frames WHERE account_id='personal' AND message_id='personal-0'").fetchone()[0]
   frame=json.loads(raw);frame['quality_feedback']='Old automatic veto';frame['fit_rejection_count']=3
   db.execute("UPDATE semantic_frames SET payload=? WHERE account_id='personal' AND message_id='personal-0'",(json.dumps(frame),))
  review=self.store.rebuild('personal')
  self.assertEqual(self.fresh.clear_pending_automatic_feedback('personal',review),1)
  self.assertEqual(self.fresh.clear_pending_automatic_feedback('personal',review),0)
  self.assertEqual(before,[r['decision'] for r in self.store.snapshot('personal')])
  with self.assertRaises(ValueError):self.fresh.clear_pending_automatic_feedback('personal','Wrong review')

 def test_restart_is_local_idempotent_and_account_scoped(self):
  result=self.start();self.assertEqual(result['reset'],4)
  self.assertEqual({c['id'] for c in self.store.catalog('personal')},{'other'})
  self.assertEqual({c['id'] for c in self.management.categories('personal')},{'other'})
  self.assertEqual(self.service().snapshot('university'),self.before_university)
  self.assertTrue(all(self.store.message_row('personal',f'personal-{i}')['decision']['category_id']=='other' for i in range(4)))
  with patch('email_agent.application.dynamic_sections.discover_sections',side_effect=AssertionError('Fresh Inbox must not rescan all old bodies')):
   inbox=self.management.mailbox('personal','other','all');self.assertEqual(inbox['total'],4);self.assertTrue(all(item['semantic'] is None for item in inbox['items']))
  self.assertTrue(self.fresh.start('personal')['already_started'])
  agent=HybridOrganizer(self.hybrid,self.engine,Mock());row=self.store.message_row('personal','personal-0')
  _,public,schema,_,_=agent.inputs('personal',row,self.store.model_catalog('personal'))
  self.assertEqual({c['id'] for c in public['catalog']},set())
  self.assertNotIn('message_type',schema['properties']['frames']['items']['properties']);self.assertIn('category_name',schema['properties']['frames']['items']['properties'])
 def test_approve_publishes_once_and_new_matching_mail_reuses_the_category(self):
  self.start();p=self.proposal()
  self.assertEqual(LocalOrganizationAgent(self.engine,self.store).step('personal')['applied'],0)
  self.hybrid.reconcile_other('personal');self.assertEqual(self.hybrid.select('personal',10),[])
  self.assertFalse(self.hybrid.claim_messages('personal',['personal-0']))
  self.engine.decide('personal',p['id'],p['fingerprint'],True)
  target=self.store.message_row('personal','personal-0')['decision']['category_id']
  self.assertNotEqual(target,'other');self.assertIn(target,{c['id'] for c in self.management.categories('personal')})
  self.assertEqual(self.management.mailbox('personal',target,'all')['total'],4)
  self.assertEqual(self.store.apply('personal',p['id'])['affected'],0)
  self.add('new','Another project observation');self.messages.record_search_content('personal','new','Habitat sampling report from this expedition.',complete=True)
  row=self.store.message_row('personal','new');frame=deepcopy(self.store.message_row('personal','personal-0')['semantic'])
  self.store.put_frame(row,frame,SEMANTIC_VERSION);self.classifier.classify(self.messages.get('personal','new'))
  self.assertEqual(self.store.message_row('personal','new')['decision']['category_id'],target)
 def test_rejection_returns_messages_to_queue_with_persisted_negative_context(self):
  self.start();p=self.proposal();self.engine.decide('personal',p['id'],p['fingerprint'],False)
  row=self.store.message_row('personal','personal-0');self.assertFalse(row['semantic']['understood'])
  self.assertEqual(row['decision']['category_id'],'other');self.assertEqual(row['rejected_categories'][0]['name'],'Community projects')
  self.assertIn('personal-0',self.hybrid.select('personal',10))
  self.engine.propose_categories('personal')
  self.assertEqual(len([p for p in self.store.proposals('personal') if p['status']=='suggested']),0)
 def test_publication_failure_rolls_back_and_the_same_approval_can_resume(self):
  self.start();p=self.proposal();self.store.decide('personal',p['id'],p['fingerprint'],True)
  with self.store.connect() as db,db:db.execute("CREATE TRIGGER taxonomy.fail_fresh BEFORE INSERT ON categories WHEN NEW.id LIKE 'sem_%' BEGIN SELECT RAISE(ABORT,'forced failure'); END")
  with self.assertRaises(Exception):self.store.apply('personal',p['id'])
  self.assertTrue(all(self.store.message_row('personal',f'personal-{i}')['decision']['category_id']=='other' for i in range(4)))
  with self.store.connect() as db,db:db.execute('DROP TRIGGER taxonomy.fail_fresh')
  self.assertEqual(self.store.apply('personal',p['id'])['affected'],4)

 def test_reset_failure_rolls_back_category_archival_and_assignments(self):
  self.evidence();SQLiteHistoryStore(self.path);ContinuousStore(self.path,self.messages).initialize()
  self.hybrid=SQLiteHybridStore(self.path);self.hybrid.initialize();fresh=FreshOrganizationStore(self.store)
  from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
  original=SQLiteMessageCategoryRepository._put_in_transaction;calls=[]
  def fail(db,value):
   calls.append(value.message_id)
   if len(calls)==2:raise RuntimeError('forced reset interruption')
   return original(db,value)
  with patch.object(SQLiteMessageCategoryRepository,'_put_in_transaction',side_effect=fail):
   with self.assertRaises(RuntimeError):fresh.start('personal')
  self.assertIn('finance',{c['id'] for c in self.store.catalog('personal')})
  self.assertIsNone(self.store.rebuild('personal'))
  self.assertTrue(all(self.store.message_row('personal',f'personal-{i}')['decision']['category_id']=='finance' for i in range(4)))
 def test_reset_preserves_manual_and_trash_decisions_and_gmail_labels(self):
  self.evidence();SQLiteHistoryStore(self.path);ContinuousStore(self.path,self.messages).initialize();self.hybrid=SQLiteHybridStore(self.path);self.hybrid.initialize()
  with self.store.connect() as db,db:
   db.execute("UPDATE message_category_assignments SET source='manual' WHERE message_id='personal-0'")
   db.execute("UPDATE messages SET label_ids='[\"TRASH\"]' WHERE message_id='personal-1'")
   before=list(map(tuple,db.execute('SELECT account_id,message_id,label_ids FROM messages ORDER BY account_id,message_id')))
  self.assertEqual(FreshOrganizationStore(self.store).start('personal')['reset'],2)
  self.assertEqual(self.store.message_row('personal','personal-0')['decision']['source'],'manual')
  self.assertEqual(self.store.message_row('personal','personal-1')['decision']['category_id'],'finance')
  with self.store.connect() as db:self.assertEqual(list(map(tuple,db.execute('SELECT account_id,message_id,label_ids FROM messages ORDER BY account_id,message_id'))),before)
 def test_fresh_model_calls_read_different_messages_without_the_old_catalog(self):
  self.start()
  from email_agent.application.hybrid_ai import ModelCapability,InferenceResult
  import time
  model=ModelCapability('mistral','fresh-synthetic',64000,structured=True,free=True,validated=True,quality={'en':1},workflow_quality={'en':1},task_quality={'en':{'document':1,'section_proposal':1}},fingerprint='fixture')
  self.hybrid.register(model,time.time()+86400);self.hybrid.configure('mistral',True);self.hybrid.record_model_check('personal',model,{'passed':True,'source':'fixture'},'fixture');self.hybrid.grant('personal','mistral',[model.model],10,200000,30000,50,'Synthetic test consent')
  provider=Mock();seen=[]
  def answer(model,system,data,schema,**kwargs):
   self.assertEqual({c['id'] for c in data['catalog']},set());self.assertNotIn('review_policy',data);self.assertIn('Compare it with ALL approved catalog purposes',system);self.assertIn('category_name',system);seen.append(data['messages'][0]['subject'])
   value=dict(frames=[dict(id='m0',category_id=None,primary_intent='Community projects',category_name='Community projects',category_scope='Ongoing shared environmental research projects',needs_review=False,category_domain=None,compared_category=next((p['name'] for p in data.get('pending_categories',[])),None),category_relation='equivalent' if data.get('pending_categories') else 'unrelated',category_reason='Recurring shared research projects are distinct from other purposes',confidence=.99,evidence=[{'source_id':'m0:excerpt:0'}])],changes=[])
   return InferenceResult(json.dumps(value),model.provider,model.model,{},.01)
  provider.analyze.side_effect=answer;agent=HybridOrganizer(self.hybrid,self.engine,lambda _:provider)
  for _ in range(4):self.assertIn(agent.step('personal',provider='mistral',preflight=False)['status'],('analyzed_other','awaiting_category_approval'))
  self.assertEqual(provider.analyze.call_count,4);self.assertEqual(len(set(seen)),4)
  self.engine.propose_categories('personal')
  proposals=[p for p in self.store.proposals('personal') if p['status']=='suggested']
  self.assertEqual(len(proposals),1);self.assertTrue(proposals[0]['payload']['requires_approval'])
  self.assertEqual(proposals[0]['payload']['affected'],4)

 def test_user_rejected_scope_gets_bounded_priority_before_old_unchecked_mail(self):
  self.start();p=self.proposal();self.engine.decide('personal',p['id'],p['fingerprint'],False)
  self.add('older','Synthetic older message');self.messages.record_search_content('personal','older','Unresolved synthetic message body.',complete=True);self.hybrid.reconcile_other('personal')
  with self.store.connect() as db,db:
   db.execute("UPDATE hybrid_tasks SET updated_at='2000-01-01 00:00:00',reason='Awaiting model eligibility check' WHERE message_id='older'")
   db.execute("INSERT INTO hybrid_scan_cursors VALUES('personal','zai',500)")
  selected=self.hybrid.routing_items('personal','fixture',1);self.assertEqual(len(selected),1);self.assertNotEqual(selected[0],'older')
  self.hybrid.route_tasks('personal',[(selected[0],'fixture','waiting_cloud','Ready for eligible provider','ready',None)])
  with self.store.connect() as db:self.assertEqual(db.execute("SELECT reason FROM hybrid_tasks WHERE message_id=?",(selected[0],)).fetchone()[0],'User rejected proposed category; reassess another purpose')
  self.assertNotEqual(self.hybrid.select('personal',1,provider='zai'),['older'])
  self.assertTrue(self.hybrid.claim_messages('personal',[selected[0]]))
  self.hybrid.task('personal',selected[0],'analyzed_other','Reviewed; requires a different supported purpose')
  with self.store.connect() as db:self.assertNotEqual(db.execute('SELECT reason FROM hybrid_tasks WHERE message_id=?',(selected[0],)).fetchone()[0],'User rejected proposed category; reassess another purpose')

 def test_early_general_proposal_accepts_different_supported_scope_wording(self):
  self.start();self.frames('Subscriptions')
  for i in range(4):
   row=self.store.message_row('personal',f'personal-{i}');frame=deepcopy(row['semantic']);frame['attributes']['category_scope']=f'Recurring subscriptions and supported lifecycle context {i}';self.store.put_frame(row,frame,SEMANTIC_VERSION)
  self.engine.propose_categories('personal')
  proposals=[p for p in self.store.proposals('personal') if p['status']=='suggested']
  self.assertEqual(len(proposals),1);self.assertEqual(proposals[0]['payload']['name'],'Subscriptions');self.assertEqual(proposals[0]['payload']['affected'],4)
  self.assertEqual({c['id'] for c in self.store.catalog('personal')},{'other'})


 def test_message_intent_code_is_not_promoted_to_a_root(self):
  self.start();self.frames('post_stay_feedback');self.engine.propose_categories('personal')
  self.assertFalse([p for p in self.store.proposals('personal') if p['status']=='suggested'])
  self.assertEqual({c['id'] for c in self.store.catalog('personal')},{'other'})

 def test_structured_group_scope_does_not_require_duplicate_frame_metadata(self):
  self.start();self.frames('Legacy narrow name')
  from email_agent.application.hybrid_group_organizer import root_scope_frames
  rows=[self.store.message_row('personal',f'personal-{i}') for i in range(4)]
  frames=[dict(row['semantic'],account_id='personal',message_id=row['message_id'],attributes={}) for row in rows]
  change=dict(action='create',name='Community projects',category_scope='Collaborative research and community projects',parent_id=None)
  normalized=root_scope_frames(frames,change,self.store.catalog('personal'))
  self.assertIsNotNone(normalized);self.assertEqual(frames[0]['attributes'],{})
  self.assertTrue(all(f['attributes']['category_kind']=='domain' for f in normalized))
  vendor=[dict(f,entity='Example Shop') for f in frames]
  self.assertIsNone(root_scope_frames(vendor,dict(change,name='Example Shop projects'),self.store.catalog('personal')))

 def test_initial_category_planning_does_not_wait_for_twenty_classifications(self):
  self.start()
  with self.hybrid.connect() as db:
   for key in ('group:fixture','one','two','three'):
    db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,status,created_at) VALUES('personal','mistral','fixture',?,'done',0)",(key,))
  self.assertTrue(self.hybrid.taxonomy_turn('personal','mistral',bootstrap=True))
  self.assertFalse(self.hybrid.taxonomy_turn('personal','mistral'))

 def test_archived_same_name_does_not_block_first_approval_and_active_duplicate_does(self):
  self.start();p=self.proposal()
  with self.store.connect() as db,db:
   db.execute("INSERT INTO taxonomy.categories(id,name,source,icon_key) VALUES('archived-community','Community projects','approved','folder-open')")
   db.execute("INSERT INTO taxonomy.category_hierarchy VALUES('archived-community',NULL,'root','published','old')")
   db.execute("INSERT INTO taxonomy.account_category_archive VALUES('personal','archived-community',?)",(self.store.rebuild('personal'),))
  revision=self.store.revise_proposal('personal',p['id'],p['fingerprint'],p['payload']['name'],'__root__')
  result=self.engine.decide('personal',p['id'],revision['fingerprint'],True)
  self.assertEqual(result['affected'],4)
  target=result['category_ids'][0]
  self.assertNotEqual(target,'archived-community')
  self.assertIn(target,{c['id'] for c in self.management.categories('personal')})
  self.assertNotIn('archived-community',{c['id'] for c in self.management.categories('personal')})
  self.assertEqual(self.management.mailbox('personal',target,'all')['total'],4)
  self.assertEqual(self.store.apply('personal',p['id'])['affected'],0)

 def test_custom_root_rename_is_a_reviewed_operation_not_a_new_category(self):
  self.start();p=self.proposal();result=self.engine.decide('personal',p['id'],p['fingerprint'],True);target=result['category_ids'][0]
  rows=list(self.store.message_rows('personal',[f'personal-{i}' for i in range(4)]).values())
  id=self.engine.propose_change('personal',dict(action='rename',name='Community research',sources=[target],message_ids=[r['message_id'] for r in rows],dimension=None,reason='Clearer description of supported research purpose'),source='mistral',rows=rows)
  proposal=next(p for p in self.store.proposals('personal') if p['id']==id)
  self.assertTrue(proposal['payload']['requires_approval'])
  self.assertEqual(next(c for c in self.management.categories('personal') if c['id']==target)['name'],'Community projects')
  revised=self.store.revise_proposal('personal',id,proposal['fingerprint'],'Community research','__root__')
  self.engine.decide('personal',id,revised['fingerprint'],True)
  self.assertEqual(next(c for c in self.management.categories('personal') if c['id']==target)['name'],'Community research')
  self.assertEqual(self.management.mailbox('personal',target,'all')['total'],4)

 def test_group_planning_rotates_members_instead_of_repeating_first_three(self):
  self.start();self.frames()
  first=self.hybrid.group_candidates('personal')[0]
  with self.hybrid.connect() as db,db:
   db.execute("INSERT INTO hybrid_attempts(account_id,task_key,provider,model,status,created_at) VALUES('personal','group:fixture','mistral','fixture','done',1)")
   attempt=db.execute('SELECT last_insert_rowid()').fetchone()[0]
   db.executemany("INSERT INTO hybrid_attempt_messages VALUES(?,'personal',?)",[(attempt,id) for id in first])
  following=self.hybrid.group_candidates('personal')[0]
  self.assertIn('personal-3',following)
  self.assertNotEqual(first,following)

 def test_first_direct_review_can_propose_a_category_without_publishing_it(self):
  from email_agent.application.taxonomy_fit import novel_scope
  self.start();self.frames()
  frame=self.store.message_row('personal','personal-0')['semantic']
  self.assertEqual(novel_scope([dict(frame,account_id='personal',message_id='personal-0')],self.store.catalog('personal'))['name'],'Community projects')

 def test_visible_duplicate_still_blocks_a_new_category(self):
  self.start();p=self.proposal()
  with self.store.connect() as db,db:
   db.execute("INSERT INTO taxonomy.categories(id,name,source,icon_key) VALUES('visible-community','Community projects','approved','folder-open')")
   db.execute("INSERT INTO taxonomy.category_hierarchy VALUES('visible-community',NULL,'root','published','current')")
  with self.assertRaisesRegex(ValueError,'already exists'):
   self.store.revise_proposal('personal',p['id'],p['fingerprint'],p['payload']['name'],'__root__')

 def test_api_does_not_show_other_profile_updates_as_new_category_approvals(self):
  from fastapi import FastAPI
  from email_agent.api.canonical_taxonomy import register_canonical_taxonomy
  self.start();proposal=self.proposal()
  payload=deepcopy(proposal['payload']);payload.update(name='Planning profile only',operations=[dict(kind='profile',id='other',definition={})],assignments=[],affected=0,requires_approval=True)
  with self.store.connect() as db,db:
   db.execute("INSERT INTO semantic_taxonomy_proposals(id,account_id,proposal_key,payload,fingerprint) VALUES('profile-only-fixture','personal','profile-only-fixture',?,'fixture')",(json.dumps(payload),))
  app=FastAPI();app.state.semantic_organizer=self.engine
  register_canonical_taxonomy(app,self.messages,self.store.categories)
  snapshot=next(r.endpoint for r in app.routes if getattr(r,'path',None)=='/api/taxonomy/{account}')('personal')
  plans={p['name']:p for p in snapshot['proposals']}
  self.assertFalse(plans['Planning profile only']['requires_approval'])
  self.assertTrue(plans['Community projects']['requires_approval'])

 def test_explicit_restart_invalidates_old_analysis_and_is_compare_and_swap_safe(self):
  first=self.start();p=self.proposal();self.engine.decide('personal',p['id'],p['fingerprint'],True)
  again=self.fresh.start('personal',restart_from=first['id']);self.assertNotEqual(again['id'],first['id'])
  self.assertEqual(again['reset'],4)
  self.assertTrue(all(self.store.message_row('personal',f'personal-{i}')['decision']['category_id']=='other' for i in range(4)))
  self.assertTrue(all(not self.store.message_row('personal',f'personal-{i}')['semantic']['understood'] for i in range(4)))
  self.assertEqual(self.before_university,self.service().snapshot('university'))
  with self.assertRaisesRegex(ValueError,'Review changed'):self.fresh.start('personal',restart_from=first['id'])
  self.assertEqual(self.fresh.start('personal')['id'],again['id'])

 def test_unread_message_cannot_be_classified_by_a_reused_policy_during_review(self):
  from email_agent.domain.message_category import MessageCategoryAssignment
  self.start()
  value=MessageCategoryAssignment('personal','personal-0','finance','automatic','classified','approved_semantic_policy','fixture')
  self.assertFalse(self.classifier.assignments.put(value))
  self.assertEqual(self.store.message_row('personal','personal-0')['decision']['category_id'],'other')
  self.frames()
  self.assertFalse(self.classifier.assignments.put(value))
  row=self.store.message_row('personal','personal-0');frame=deepcopy(row['semantic']);frame['suggested_category_id']='finance';self.store.put_frame(row,frame,SEMANTIC_VERSION)
  self.assertTrue(self.classifier.assignments.put(value))
  self.messages.record_search_content('personal','personal-0','Changed current body invalidates the previous review.',complete=True)
  self.assertFalse(self.classifier.assignments.put(MessageCategoryAssignment('personal','personal-0','security','automatic','classified','fixture','fixture')))

 def test_unread_publication_fails_atomically_and_can_resume_after_analysis(self):
  self.start();p=self.proposal();self.store.decide('personal',p['id'],p['fingerprint'],True)
  row=self.store.message_row('personal','personal-0');frame=deepcopy(row['semantic']);frame['understood']=False;self.store.put_frame(row,frame,SEMANTIC_VERSION)
  with self.assertRaisesRegex(ValueError,'current verified analysis|verified general category'):
   self.store.apply('personal',p['id'])
  self.assertEqual({c['id'] for c in self.store.catalog('personal')},{'other'})
  self.assertTrue(all(self.store.message_row('personal',f'personal-{i}')['decision']['category_id']=='other' for i in range(4)))
  self.frames();self.assertEqual(self.store.apply('personal',p['id'])['affected'],4)

 def test_read_counts_partition_into_classified_approval_and_category_pending(self):
  from email_agent.infrastructure.database.control_center_store import SQLiteControlCenterStore
  self.start();control=SQLiteControlCenterStore(ContinuousStore(self.path,self.messages))
  self.assertEqual(control.progress('personal')['review']['analyzed'],0)
  self.frames()
  row=self.store.message_row('personal','personal-0');frame=deepcopy(row['semantic']);frame['workflow_needs_escalation']=True;self.store.put_frame(row,frame,SEMANTIC_VERSION)
  progress=control.progress('personal')['review'];self.assertEqual(progress['analyzed'],4);self.assertEqual(progress['assigned'],0);self.assertEqual(progress['awaiting_category'],4)
  p=self.proposal();progress=control.progress('personal')['review'];self.assertEqual(progress['awaiting_approval'],4)
  self.engine.decide('personal',p['id'],p['fingerprint'],True);progress=control.progress('personal')['review']
  self.assertEqual(progress['assigned'],4)
  self.assertEqual(progress['analyzed'],progress['assigned']+progress['awaiting_approval']+progress['awaiting_category'])

 def test_proposal_evidence_is_account_scoped_bounded_and_uses_real_saved_quotes(self):
  self.start();p=self.proposal();result=self.engine.proposal_evidence('personal',p['id'])
  self.assertEqual(result['total'],4);self.assertEqual(len(result['messages']),4)
  for message in result['messages']:
   self.assertTrue(message['subject']);self.assertTrue(message['sender']);self.assertTrue(message['evidence'])
   self.assertNotIn('body',message);self.assertFalse(message['changed'])
   row=self.store.message_row('personal',message['id'])
   for evidence in message['evidence']:self.assertIn(evidence['quote'],row['body'] if evidence['field']=='excerpt' else row['subject'])
  with self.assertRaisesRegex(ValueError,'Unknown proposal'):self.engine.proposal_evidence('university',p['id'])
  payload=deepcopy(p['payload']);payload.pop('review_policy',None);payload['evidence_fingerprints'].update({f'missing-{i}':'missing' for i in range(10)})
  payload['preview'].append(dict(message_id='not-a-member',subject='Must never escape the membership boundary'))
  with self.store.connect() as db,db:db.execute('UPDATE semantic_taxonomy_proposals SET payload=? WHERE id=?',(json.dumps(payload),p['id']))
  result=self.engine.proposal_evidence('personal',p['id']);self.assertEqual(result['total'],14);self.assertEqual(len(result['messages']),8)
  self.assertNotIn('not-a-member',[m['id'] for m in result['messages']])

 def test_changed_message_does_not_display_current_quotes_as_original_proposal_evidence(self):
  self.start();p=self.proposal();self.messages.record_search_content('personal','personal-0','Different current content after the proposal.',complete=True)
  result=self.engine.proposal_evidence('personal',p['id']);changed=next(m for m in result['messages'] if m['id']=='personal-0')
  self.assertTrue(changed['changed']);self.assertEqual(changed['evidence'],[])
  self.assertEqual(next(saved for saved in self.store.proposals('personal') if saved['id']==p['id'])['status'],'suggested')

class ExplicitFullResetTests(unittest.TestCase):
 setUp=FreshInboxTests.setUp
 evidence=FreshInboxTests.evidence
 prepare=FreshInboxTests.prepare
 seed=FreshInboxTests.seed
 add=FreshInboxTests.add
 service=FreshInboxTests.service
 def test_explicit_full_reset_removes_a_manual_assignment_too(self):
  self.evidence();SQLiteHistoryStore(self.path);ContinuousStore(self.path,self.messages).initialize()
  self.hybrid=SQLiteHybridStore(self.path);self.hybrid.initialize()
  with self.store.connect() as db,db:
   db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id='personal-0'")
  result=FreshOrganizationStore(self.store).start('personal',include_manual=True)
  self.assertEqual(result['reset'],4)
  row=self.store.message_row('personal','personal-0')
  self.assertEqual(row['decision']['category_id'],'other')
  self.assertEqual(row['decision']['source'],'automatic')
