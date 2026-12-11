import json,re,unittest
from unittest.mock import Mock
from email_agent.application.hybrid_ai import HybridInference,InferenceResult
from email_agent.application.tag_pipeline import TagPipeline
from email_agent.infrastructure.database.tag_store import SQLiteTagStore
import test_direct_review as fixture

class TagPipelineTests(unittest.TestCase):
 def setUp(self):
  self.base=fixture.DirectReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
  self.evidence=SQLiteTagStore(self.base.store,self.base.work);self.evidence.activate('personal','Synthetic tag pipeline verification')
  self.provider=Mock();self.provider.analyze.side_effect=self.answer
  self.pipeline=TagPipeline(self.evidence,self.base.work,HybridInference(self.base.work,lambda _:self.provider))
 def answer(self,model,system,data,schema,**kwargs):
  roots=data['roots'];root=roots[0]['id'] if roots else None
  tags={t['kind']:t['id'] for t in data['tags'] if t['root_id']==root}
  analyses=[]
  for m in data['messages']:
   match=re.match(r'\[([^]]+)\](.*)',m['excerpt'],re.S)
   proof=[dict(source_id=match[1])]
   labels=[('relationship','Project Meridian','The recurring underlying research collaboration'),('purpose','Review requested','Current request to review a deliverable')]
   analyses.append(dict(relationship_name='Project Meridian',id=m['id'],root_id=root,new_root=None if root else dict(name='Collaborative research',scope='Recurring research participation and its project correspondence'),rename_root=None,intent='A current project communication requiring review',confidence=.8,uncertain=False,evidence=proof,tags=[dict(id=tags.get(kind),kind=kind,label=None if kind in tags else name,definition=None if kind in tags else scope,primary=True,evidence=proof) for kind,name,scope in labels]))
  icons=[dict(concept_id=id,icon_key='flask-conical') for id in data.get('icon_review_targets',[])]
  return InferenceResult(json.dumps(dict(analyses=analyses,icon_choices=icons)),model.provider,model.model,{},.01)
 def step(self):return self.pipeline.step('personal',provider='mistral')
 def test_batch_then_approval_then_three_levels_without_reanalyzing_saved_mail(self):
  first=self.step();self.assertEqual(first['accepted'],2)
  self.assertFalse([p for p in self.base.store.proposals('personal') if p['status']=='suggested'])
  second=self.step();self.assertEqual(second['accepted'],2)
  proposals=[p for p in self.base.store.proposals('personal') if p['status']=='suggested']
  self.assertEqual(len(proposals),1);p=proposals[0]
  self.assertEqual(p['payload']['supporting_count'],4)
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.step()
  paths=self.evidence.published_paths('personal')
  self.assertEqual(sorted(len(p) for p in paths),[1,2,3])
  leaf=next(value for p,value in paths.items() if len(p)==3)
  for r in self.evidence.current_records('personal'):self.assertEqual(self.base.store.message_row('personal',r['message_id'])['decision']['category_id'],leaf)
  self.assertEqual(self.provider.analyze.call_count,2)
  self.step();self.assertEqual(self.provider.analyze.call_count,2)
 def test_rejection_requeues_support_and_is_in_next_prompt(self):
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],False)
  self.assertEqual(self.evidence.current_records('personal'),[])
  self.assertTrue(self.evidence.select('personal',2))
  self.assertEqual(self.evidence.context('personal')['rejections'][0]['name'],'Collaborative research')
 def test_account_lease_excludes_concurrent_inference_and_releases_on_exception(self):
  owner=self.evidence.claim('personal');self.assertEqual(self.step()['status'],'batch_in_progress')
  self.evidence.release('personal',owner)
  with self.assertRaises(RuntimeError):
   with unittest.mock.patch.object(self.evidence,'context',side_effect=RuntimeError('fixture')):self.step()
  self.assertIsNotNone(self.evidence.claim('personal'))

 def test_progress_counts_saved_messages_not_model_calls_or_duplicate_evidence(self):
  from email_agent.infrastructure.database.control_center_store import SQLiteControlCenterStore
  from email_agent.infrastructure.database.continuous_store import ContinuousStore
  self.step();self.step()
  progress=SQLiteControlCenterStore(ContinuousStore(self.base.base.path,self.base.base.messages)).progress('personal')['review']
  self.assertEqual(progress['analyzed'],4);self.assertEqual(progress['assigned'],0);self.assertEqual(progress['awaiting_approval'],4)
  p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True);self.step()
  progress=SQLiteControlCenterStore(ContinuousStore(self.base.base.path,self.base.base.messages)).progress('personal')['review']
  self.assertEqual(progress['complete'],4);self.assertEqual(progress['assigned'],4)
 def test_undo_new_root_restores_assignments_and_requeues_with_feedback(self):
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.base.store.undo_local_change('personal',p['id'])
  self.assertFalse(self.evidence.published_paths('personal'))
  self.assertFalse(self.evidence.current_records('personal'))
  for row in self.base.store.snapshot('personal'):self.assertEqual(row['decision']['category_id'],'other')

 def test_fresh_review_supersedes_old_tags_without_deleting_their_evidence(self):
  from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True);self.step()
  previous=self.base.store.rebuild('personal')
  FreshOrganizationStore(self.base.store).start('personal',restart_from=previous,keep_recent_days=3)
  self.assertEqual(self.evidence.context('personal')['roots'],[])
  self.assertEqual(self.evidence.current_records('personal'),[])
  self.assertEqual(self.evidence.published_paths('personal'),{})
  self.assertEqual(self.step()['accepted'],2)
  with self.base.store.connect() as db:
   self.assertGreater(db.execute("SELECT COUNT(*) FROM tag_concepts WHERE state='superseded'").fetchone()[0],0)
   self.assertGreater(db.execute('SELECT COUNT(*) FROM tag_analysis_history').fetchone()[0],4)

 def test_quota_falls_back_to_an_authorized_idle_model_without_specialist_scores(self):
  from dataclasses import replace
  from email_agent.application.hybrid_ai import ModelFailure
  import time
  cap=replace(self.base.cap,provider='groq',model='tag-fallback-fixture',latency=1,quality={'en':0},task_quality={})
  work=self.base.work;work.register(cap,time.time()+86400);work.configure('groq',True)
  work.record_model_check('personal',cap,dict(passed=True),'Synthetic technical check')
  work.grant('personal','groq',[cap.model],10,900000,100000,10,'Synthetic fallback test')
  failed=Mock();failed.analyze.side_effect=ModelFailure('provider_rate_limited','Synthetic quota')
  self.pipeline.inference=HybridInference(work,lambda provider:failed if provider=='groq' else self.provider)
  result=self.pipeline.step('personal')
  self.assertEqual(result['accepted'],2);self.assertEqual(result['provider'],'mistral')
  self.assertEqual(failed.analyze.call_count,1);self.assertEqual(self.provider.analyze.call_count,1)
 def test_unchanged_organization_uses_checkpoint_without_rescanning_messages(self):
  self.step();self.step()
  self.pipeline.organize('personal')
  with unittest.mock.patch.object(self.evidence,'current_records',side_effect=AssertionError('Unchanged evidence must not be rescanned')):
   self.pipeline.organize('personal')

 def test_legacy_local_fallback_cannot_erase_a_saved_ai_destination(self):
  from email_agent.domain.message_category import MessageCategoryAssignment
  from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True)
  row=self.evidence.current_records('personal')[0]
  fallback=MessageCategoryAssignment('personal',row['message_id'],'other','automatic','needs_review','Local rules have no match','local-rule')
  with self.base.store.connect() as db,db:self.assertFalse(SQLiteMessageCategoryRepository._put_in_transaction(db,fallback))
  self.assertEqual(self.base.store.message_row('personal',row['message_id'])['decision']['category_id'],row['current_category'])

 def test_reset_cannot_race_a_claimed_batch_before_its_network_request(self):
  from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
  previous=self.base.store.rebuild('personal');owner=self.evidence.claim('personal')
  with self.assertRaises(ValueError):FreshOrganizationStore(self.base.store).start('personal',restart_from=previous)
  self.assertEqual(self.base.store.rebuild('personal'),previous)
  self.evidence.release('personal',owner)

 def test_old_completed_mail_becomes_done_but_recent_mail_remains_new(self):
  import time
  from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
  from email_agent.infrastructure.database.mail_lifecycle_store import MailLifecycleStore
  with self.base.store.connect() as db,db:db.execute("UPDATE messages SET internal_date_ms=? WHERE account_id='personal' AND message_id='personal-0'",(int((time.time()-7*86400)*1000),))
  FreshOrganizationStore(self.base.store).start('personal',restart_from=self.base.store.rebuild('personal'),keep_recent_days=3)
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True);self.step()
  MailLifecycleStore(self.base.store).tick('personal')
  with self.base.store.connect() as db:
   self.assertEqual(db.execute("SELECT state FROM local_message_state WHERE account_id='personal' AND message_id='personal-0'").fetchone()[0],'done')
   recent=db.execute("SELECT state FROM local_message_state WHERE account_id='personal' AND message_id='personal-1'").fetchone()
   self.assertEqual(recent[0] if recent else 'new','new')

 def test_recorded_human_approval_resumes_publication_without_another_ai_request(self):
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.store.decide('personal',p['id'],p['fingerprint'],True)
  self.step()
  self.assertTrue(self.evidence.published_paths('personal'))
  self.assertEqual(self.provider.analyze.call_count,2)
  self.assertEqual(next(saved for saved in self.base.store.proposals('personal') if saved['id']==p['id'])['status'],'applied')

 def test_semantic_rejection_keeps_model_available_for_other_messages(self):
  from email_agent.application import tag_analysis
  with unittest.mock.patch.object(tag_analysis,'validate',side_effect=ValueError('Tag identity belongs to a different context')):
   for _ in range(2):self.assertEqual(self.step()['status'],'invalid_analysis')
  self.assertEqual(self.evidence.contract_exclusions('personal'),[])
  self.assertEqual(self.evidence.contract_exclusions('university'),[])
  self.assertEqual(self.evidence.current_records('personal'),[])
 def test_repeated_malformed_wire_replies_still_protect_all_mailboxes(self):
  from email_agent.application import tag_analysis
  with unittest.mock.patch.object(tag_analysis,'validate',side_effect=tag_analysis.InvalidAnalysisContract('Invalid analysis JSON')):
   for _ in range(2):self.assertEqual(self.step()['status'],'invalid_analysis')
  self.assertTrue(self.evidence.contract_exclusions('personal'))
  self.assertEqual(self.evidence.contract_exclusions('personal'),self.evidence.contract_exclusions('university'))
  self.assertEqual(self.evidence.current_records('personal'),[])

 def test_empty_current_body_never_reaches_model_and_is_not_selected_again(self):
  for row in self.base.store.snapshot('personal'):
   self.base.base.messages.record_search_content('personal',row['message_id'],'> \n> \n>',complete=True)
  self.assertEqual(self.step()['status'],'input_requires_review')
  self.assertEqual(self.step()['status'],'input_requires_review')
  self.assertFalse(self.evidence.select('personal',2))
  self.provider.analyze.assert_not_called()
 def test_bad_peer_does_not_discard_valid_message_or_block_fresh_neighbor(self):
  def mixed(*args,**kwargs):
   result=self.answer(*args,**kwargs);value=json.loads(result.text)
   value['analyses'][0]['evidence']=[dict(source_id='m1:excerpt:0')]
   from dataclasses import replace
   return replace(result,text=json.dumps(value))
  self.provider.analyze.side_effect=mixed
  first=self.step()
  self.assertEqual(first['status'],'partially_analyzed');self.assertEqual(first['accepted'],1)
  self.assertEqual(len(self.evidence.current_records('personal')),1)
  self.provider.analyze.side_effect=self.answer
  second=self.step()
  self.assertGreater(second['accepted'],0)

 def test_member_cooldown_cannot_deprive_fresh_peer_of_available_model(self):
  rows=self.evidence.select('personal',2)
  self.evidence.reject_analysis('personal',rows[0],self.base.cap,'invalid_source_reference')
  with unittest.mock.patch.object(self.evidence,'select',return_value=rows):result=self.step()
  self.assertEqual(result['accepted'],1)
  sent=self.provider.analyze.call_args.args[2]['messages']
  self.assertEqual(len(sent),1)
  self.assertEqual(self.evidence.current_records('personal')[0]['message_id'],rows[1]['message_id'])

 def test_repeated_root_approval_accepts_verified_child_reflow_but_not_unrelated_assignment(self):
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True);self.step()
  result=self.base.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertEqual(result['status'],'applied');self.assertEqual(result['affected'],0)
  self.assertTrue(result['publication_verified'])
  id=p['payload']['assignments'][0]['message_id']
  with self.base.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id='other' WHERE account_id='personal' AND message_id=?",(id,))
  with self.assertRaisesRegex(ValueError,'Persisted message assignment failed'):self.base.engine.decide('personal',p['id'],p['fingerprint'],True)

 def prepare_icon_backlog(self):
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.pipeline.organize('personal')
  with self.base.store.connect() as db,db:
   db.execute('DELETE FROM tag_icon_choices')
   db.execute("UPDATE taxonomy.categories SET icon_key='folder-open' WHERE id=?",(p['payload']['operations'][0]['id'],))
  def icons(model,system,data,schema,**kwargs):
   self.assertNotIn('messages',data)
   return InferenceResult(json.dumps(dict(icon_choices=[dict(concept_id=c['concept_id'],icon_key='flask-conical') for c in data['categories']])),model.provider,model.model,{},.01)
  self.provider.analyze.side_effect=icons
  return p

 def test_oversized_mail_request_does_not_block_small_metadata_only_icon_review(self):
  self.prepare_icon_backlog()
  before=self.evidence.current_records('personal')
  options=self.pipeline.inference.options
  def eligible(account,key,*args,**kwargs):return options(account,key,*args,**kwargs) if key.startswith('icons:') else []
  row=self.base.store.message_row('personal',before[0]['message_id'])
  with unittest.mock.patch.object(self.evidence,'select',return_value=[row]),unittest.mock.patch.object(self.pipeline.inference,'options',side_effect=eligible):
   result=self.step()
  self.assertEqual(result['status'],'icons_updated');self.assertEqual(result['accepted'],0)
  self.assertEqual(self.evidence.current_records('personal'),before)
  self.assertEqual(self.evidence.context('personal')['roots'][0]['icon_key'],'flask-conical')
  self.assertEqual(self.provider.analyze.call_args.args[2]['account_id'],'personal')

 def test_icon_review_also_runs_after_mail_queue_is_complete(self):
  self.prepare_icon_backlog()
  self.assertFalse(self.evidence.select('personal',2))
  self.assertEqual(self.step()['status'],'icons_updated')

 def test_invalid_icon_review_is_bounded_and_never_reclassifies_mail(self):
  self.prepare_icon_backlog();before=self.evidence.current_records('personal');self.provider.analyze.reset_mock()
  def invalid(model,*args,**kwargs):return InferenceResult(json.dumps(dict(icon_choices=[dict(concept_id='foreign',icon_key='shield')])),model.provider,model.model,{},.01)
  self.provider.analyze.side_effect=invalid
  self.assertEqual(self.pipeline.review_icons('personal',45,'mistral')['status'],'icon_review_waiting')
  self.assertIsNone(self.pipeline.review_icons('personal',45,'mistral'))
  with self.base.store.connect() as db,db:db.execute('UPDATE tag_icon_review_schedule SET due=0')
  self.assertEqual(self.pipeline.review_icons('personal',45,'mistral')['status'],'icon_review_waiting')
  with self.base.store.connect() as db,db:db.execute('UPDATE tag_icon_review_schedule SET due=0')
  self.assertIsNone(self.pipeline.review_icons('personal',45,'mistral'))
  self.assertEqual(self.provider.analyze.call_count,2)
  self.assertEqual(self.evidence.current_records('personal'),before)

 def test_relationship_recheck_never_submits_to_gemini_or_cosmetic_requests(self):
  from unittest.mock import patch
  from email_agent.application.hybrid_ai import ModelCapability
  rows=self.evidence.select('personal',2)
  for row in rows:row['relationship_identity_recheck']=True
  blocked=ModelCapability('gemini','not-for-this-recheck',64000,free=True,structured=True)
  with patch.object(self.evidence,'select',return_value=rows),patch.object(self.pipeline.inference,'options',return_value=[blocked]),patch.object(self.pipeline,'review_icons',side_effect=AssertionError('Cosmetics must not bypass recheck restrictions')):
   result=self.step()
  self.assertEqual(result['accepted'],0);self.provider.analyze.assert_not_called()

 def test_explicit_new_model_meaning_does_not_relabel_an_existing_relationship(self):
  self.assertEqual(self.step()['accepted'],2)
  before=next(t for t in self.evidence.context('personal')['tags'] if t['kind']=='relationship')
  original=self.answer
  def with_reference_error(model,system,data,schema,**kwargs):
   result=original(model,system,data,schema,**kwargs);value=json.loads(result.text)
   a=value['analyses'][0];a['relationship_name']='Project Beacon'
   a['tags'][0].update(id=before['id'],label='Project Beacon',definition='A distinct recurring project named by the current reading')
   from dataclasses import replace
   return replace(result,text=json.dumps(value))
  self.provider.analyze.side_effect=with_reference_error
  self.assertEqual(self.step()['accepted'],2)
  tags=self.evidence.context('personal')['tags']
  self.assertEqual(next(t for t in tags if t['id']==before['id'])['name'],'Project Meridian')
  self.assertTrue(any(t['name']=='Project Beacon' and t['id']!=before['id'] for t in tags))
  with self.base.store.connect() as db:self.assertTrue(db.execute("SELECT 1 FROM local_organization_audit WHERE kind='tag_reference_canonicalized'").fetchone())

 def test_existing_mail_retention_review_does_not_reset_assignments(self):
  from email_agent.infrastructure.database.cleanup_store import SQLiteCleanupStore
  self.step();self.step()
  self.assertFalse(self.evidence.select('personal',2))
  with self.base.store.connect() as db:before=[tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
  store=SQLiteCleanupStore(self.base.base.path,self.base.base.path.parent/'no-events.db')
  store.configure('personal',True,'review',[],True,include_existing=True)
  self.assertTrue(self.evidence.select('personal',2))
  with self.base.store.connect() as db:after=[tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
  self.assertEqual(before,after)

 def test_historical_ai_queue_is_bounded_and_repeated_ingest_is_idempotent(self):
  import time
  from email_agent.infrastructure.database.cleanup_store import SQLiteCleanupStore
  self.step();self.step()
  store=SQLiteCleanupStore(self.base.base.path,self.base.base.path.parent/'no-events.db')
  store.configure('personal',True,'review',[],True,include_existing=True)
  with self.base.store.connect() as db,db:
   row=db.execute('SELECT account_id,message_id,payload FROM semantic_frames LIMIT 1').fetchone()
   value=json.loads(row['payload']);value['retention']=dict(action='trash',confidence=.99,verified_at=time.time())
   db.execute('UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?',(json.dumps(value),row['account_id'],row['message_id']))
  store.ingest('personal');self.assertEqual(len(store.pending('personal',10)),1)
  store.ingest('personal');self.assertEqual(len(store.pending('personal',10)),1)

 def test_deferred_dedicated_scope_audit_does_not_expand_classification_context(self):
  from copy import deepcopy
  from unittest.mock import patch
  self.step();self.pipeline.review_catalog=True
  context=self.evidence.context('personal');context['roots'][0]['review_required']=True
  context['roots'][0]['members']=[dict(message_id='historic',intent='x'*10000)]
  before=deepcopy(context)
  with patch.object(self.evidence,'context',return_value=context),patch.object(self.evidence,'idle_root_review',return_value=None):
   result=self.step()
  self.assertEqual(result['accepted'],2)
  data=self.provider.analyze.call_args.args[2]
  self.assertEqual(data['scope_review_targets'],[]);self.assertNotIn('members',data['roots'][0])
  self.assertEqual(context,before)

 def test_publication_contention_does_not_block_model_analysis_or_mark_checkpoint_done(self):
  from unittest.mock import patch
  from email_agent.application.organization_contract import PublicationBusy
  with patch.object(self.evidence,'resume_root_merges',side_effect=PublicationBusy('fixture lock')):
   result=self.step()
  self.assertEqual(result['accepted'],2);self.assertTrue(result['publication_waiting'])
  self.assertIsNone(self.evidence.organization_checkpoint('personal'))
  self.assertEqual(self.provider.analyze.call_count,1)
 def test_applied_publication_is_read_only_even_when_exclusive_lock_is_unavailable(self):
  from unittest.mock import patch
  self.step();self.step();p=next(p for p in self.base.store.proposals('personal') if p['status']=='suggested')
  self.base.engine.decide('personal',p['id'],p['fingerprint'],True)
  with patch('email_agent.infrastructure.database.taxonomy_transaction.taxonomy_transaction',side_effect=AssertionError('No write transaction for a committed proposal')):
   result=self.base.store.apply('personal',p['id'])
   self.assertEqual(result['status'],'applied');self.assertEqual(result['affected'],0)
   with self.assertRaises(ValueError):self.base.store.apply('personal',p['id'],policy_revision='revoked-policy')

 def test_large_publication_burst_is_bounded_without_completing_its_checkpoint(self):
  from unittest.mock import patch
  evidence=Mock();evidence.organization_revision.return_value='revision';evidence.organization_checkpoint.return_value=None
  evidence.current_records.return_value=[dict(message_id=str(i),root_id='first' if i<3 else 'second',relationship_id=None,purpose_id=None,current_category='other') for i in range(6)]
  evidence.published_paths.return_value={};evidence.propose_node.return_value='fixture-proposal';evidence.apply_automatic.return_value={'affected':3}
  pipeline=TagPipeline(evidence,Mock(),Mock())
  with patch('email_agent.application.tag_pipeline.time.monotonic',side_effect=[0,0,10]):result=pipeline.organize('personal')
  self.assertTrue(result['publication_waiting']);self.assertEqual(result['assigned'],3)
  evidence.apply_automatic.assert_called_once();evidence.organization_checkpoint.assert_called_once_with('personal')
 def test_live_batch_is_not_duplicated_even_when_database_lease_expires(self):
  from threading import Event
  from concurrent.futures import ThreadPoolExecutor
  started=Event();release=Event()
  def answer(*args,**kwargs):
   started.set()
   if not release.wait(5):raise AssertionError('Synthetic release missing')
   return self.answer(*args,**kwargs)
  self.provider.analyze.side_effect=answer
  with ThreadPoolExecutor(max_workers=1) as pool:
   future=pool.submit(self.step)
   try:
    self.assertTrue(started.wait(5))
    with self.base.store.connect() as db,db:db.execute('UPDATE tag_batch_leases SET expires=0')
    self.assertEqual(self.step()['status'],'batch_in_progress');self.assertEqual(self.provider.analyze.call_count,1)
   finally:release.set()
   self.assertEqual(future.result(timeout=5)['accepted'],2)

 def test_current_safety_review_is_visible_but_other_epoch_and_unknown_prompt_are_excluded(self):
  import time
  from email_agent.infrastructure.database.activity_scope import review_scope
  from email_agent.application.excluded_mail_review import SYSTEM
  from email_agent.application.semantic_mail import digest
  with self.base.store.connect() as db,db:
   predicate,args,info=review_scope(db,'personal')
   usage=dict(prompt_digest=digest(SYSTEM),review_id=info['review_id'])
   attempt=db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,created_at,lease_until,usage,status) VALUES('personal','mistral','fixture-model','mailbox-review:fixture',?,?,?,'running')",(time.time()+.1,time.time()+90,json.dumps(usage))).lastrowid
   query='SELECT COUNT(*) FROM hybrid_attempts a WHERE a.id=? AND ('+predicate+')'
   self.assertEqual(db.execute(query,(attempt,*args)).fetchone()[0],1)
   usage['review_id']='different-review';db.execute('UPDATE hybrid_attempts SET usage=? WHERE id=?',(json.dumps(usage),attempt))
   self.assertEqual(db.execute(query,(attempt,*args)).fetchone()[0],0)
   usage.update(review_id=info['review_id'],prompt_digest='unknown-prompt');db.execute('UPDATE hybrid_attempts SET usage=? WHERE id=?',(json.dumps(usage),attempt))
   self.assertEqual(db.execute(query,(attempt,*args)).fetchone()[0],0)

 def test_unavailable_catalog_retrieval_cannot_block_authorized_full_reading(self):
  from email_agent.application.hybrid_ai import ModelFailure
  from unittest.mock import patch
  with patch('email_agent.application.tag_catalog_routing.narrow',side_effect=ModelFailure('network_unavailable','Synthetic retrieval unavailable')):
   result=self.step()
  self.assertEqual(result['accepted'],2)
  self.assertEqual(len(self.evidence.current_records('personal')),2)
  self.provider.analyze.assert_called_once()

 def test_full_catalog_fallback_does_not_bypass_context_or_account_permission(self):
  from dataclasses import replace
  from email_agent.application.hybrid_ai import ModelFailure
  from unittest.mock import patch
  import time
  self.base.work.register(replace(self.base.cap,context=2048),time.time()+86400)
  with patch('email_agent.application.tag_catalog_routing.narrow',side_effect=ModelFailure('network_unavailable','Synthetic retrieval unavailable')):
   result=self.step()
  self.assertEqual(result['accepted'],0);self.provider.analyze.assert_not_called()
  self.assertFalse(self.evidence.current_records('personal'))

 def test_catalog_fallback_still_rejects_unbound_analysis(self):
  from email_agent.application.hybrid_ai import ModelFailure
  from unittest.mock import patch
  original=self.answer
  def wrong(model,system,data,schema,**kwargs):
   from dataclasses import replace
   reply=original(model,system,data,schema,**kwargs);value=json.loads(reply.text)
   for item in value['analyses']:item['evidence']=[dict(source_id='foreign:excerpt:0')]
   return replace(reply,text=json.dumps(value))
  self.provider.analyze.side_effect=wrong
  with patch('email_agent.application.tag_catalog_routing.narrow',side_effect=ModelFailure('network_unavailable','Synthetic retrieval unavailable')):
   result=self.step()
  self.assertEqual(result['accepted'],0);self.assertFalse(self.evidence.current_records('personal'))

 def test_stale_reading_has_a_rejected_receipt_without_assignment_changes(self):
  from unittest.mock import patch
  from email_agent.infrastructure.database.usage_report import report
  with self.base.store.connect() as db:before=[tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
  with patch.object(self.evidence,'save',side_effect=ValueError('Synthetic concurrent decision change')):
   result=self.step()
  self.assertEqual(result['status'],'stale_evidence')
  with self.base.store.connect() as db:after=[tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
  self.assertEqual(before,after);record=report(self.base.work)['records'][0]
  self.assertEqual(record['validation_status'],'rejected')
  self.assertEqual(record['validation_issues'][0]['code'],'stale_evidence')

class AuxiliaryFairnessTests(unittest.TestCase):
 setUp=TagPipelineTests.setUp
 step=TagPipelineTests.step
 answer=TagPipelineTests.answer
 def test_continuous_merges_cannot_starve_mail_and_auxiliary_lanes_rotate(self):
  merge=Mock();merge.step.return_value=dict(status='merge_reviewed',accepted=0)
  mailbox=Mock();mailbox.step.return_value=dict(status='mailbox_reviewed',accepted=0)
  self.pipeline.merge_review=merge;self.pipeline.mailbox_review=mailbox
  lanes=[self.evidence.auxiliary_lane('personal',True,['merge','mailbox','retention','scope']) for _ in range(32)]
  self.assertEqual(lanes.count(None),24)
  self.assertEqual([v for v in lanes if v],['merge','mailbox','retention','scope']*2)
  self.assertEqual(self.evidence.auxiliary_lane('university',True,['merge']),None)

 def test_pending_merge_is_not_polled_before_first_mail_batch(self):
  merge=Mock();merge.step.return_value=dict(status='merge_reviewed',accepted=0)
  self.pipeline.merge_review=merge
  self.assertEqual(self.step()['accepted'],2)
  merge.step.assert_not_called()
