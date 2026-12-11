"""No network: broad-root gates, scoped evidence and human-approved reanalysis."""
import json,unittest
from dataclasses import replace
from unittest.mock import Mock
import test_tag_store as fixture
from email_agent.application.tag_pipeline import TagPipeline
from email_agent.infrastructure.database import root_consolidation_store as reviews

class RootConsolidationTests(unittest.TestCase):
 def setUp(self):
  self.fixture=fixture.TagStoreTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
  self.evidence=self.fixture.store;self.store=self.fixture.base.store;self.engine=self.fixture.base.engine;self.work=self.fixture.base.work
  fresh=self.fixture.base.base
  for i in range(6):
   fresh.add('review-'+str(i),'Synthetic recurring research update')
   fresh.messages.record_search_content('personal','review-'+str(i),'The project requires a current collaborative decision and document review.',complete=True)
  self.rows=list(self.store.message_rows('personal',['review-'+str(i) for i in range(6)]).values())
  self.roots=[]
  for start,name in [(0,'Research records'),(3,'Research coordination')]:
   rows=self.rows[start:start+3]
   self.evidence.save('personal',rows,[replace(self.fixture.analysis(r),new_root=dict(name=name,scope='Recurring collaborative research and related project communications')) for r in rows],'fixture','reader')
   root=next(r['root_id'] for r in self.evidence.current_records('personal') if r['message_id']==rows[0]['message_id']);self.roots.append(root)
 def check(self,root_id,broad,reason,**extra):
  others=[id for id in self.roots if id!=root_id]
  value=dict(root_id=root_id,broad=broad,reason=reason,separation_basis='independent_area',nearest_root_id=others[0] if others else None,relation='distinct' if others else 'no_other_root',boundary='Synthetic independent membership boundary between these recurring areas')
  value.update(extra);return value
 def enable(self):
  with self.store.connect() as db,db:db.execute("INSERT INTO tag_root_scope_policy VALUES('personal','Explicit synthetic comparative scope review')")
 def publish(self):
  for root in self.roots:
   ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
   id=self.evidence.propose_node('personal',[root],ids);p=next(p for p in self.store.proposals('personal') if p['id']==id)
   self.engine.decide('personal',id,p['fingerprint'],True)
 def proposal(self):
  context=self.evidence.context('personal');roots={r['id']:r for r in context['roots']}
  value=dict(root_ids=self.roots,target_root_id=self.roots[0],name='Collaborative research',scope='Recurring collaborative research across projects and communication purposes',reason='The recurring project relationships share the same broad area and should be sections, not independent roots',evidence_message_ids=[roots[i]['members'][0]['message_id'] for i in self.roots])
  id=reviews.propose(self.evidence,'personal',value,roots,None)
  from email_agent.infrastructure.database.merge_review_store import MergeReviewStore
  verifier=MergeReviewStore(self.evidence);pending=verifier.pending('personal')
  self.assertIsNotNone(pending)
  self.assertTrue(verifier.save(pending,dict(compatible=True,reason='Synthetic independent broad-scope confirmation',evidence_message_ids=value['evidence_message_ids']),None))
  return next(p for p in self.store.proposals('personal') if p['id']==id),value,roots
 def assignments(self):
  with self.store.connect() as db:return [tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
 def test_three_messages_alone_do_not_publish_a_narrow_unreviewed_root(self):
  self.enable();root=self.roots[0];ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
  self.assertIsNone(self.evidence.propose_node('personal',[root],ids))
  context=self.evidence.context('personal');self.assertTrue(all(r['review_required'] for r in context['roots']))
  raw=json.dumps(dict(root_checks=[self.check(root_id=root,broad=False,reason='This is a narrow recurring activity, not an independent broad domain')]))
  reviews.record(self.evidence,'personal',raw,context,None)
  self.assertIsNone(self.evidence.propose_node('personal',[root],ids))
  raw=json.dumps(dict(root_checks=[self.check(root_id=root,broad=True,reason='Multiple independent relationships and purposes share a coherent broad area')]))
  reviews.record(self.evidence,'personal',raw,context,None)
  self.assertIsNotNone(self.evidence.propose_node('personal',[root],ids))
 def test_merge_is_proposed_once_and_never_applied_without_human_approval(self):
  self.publish();self.enable();before=self.assignments();p,value,roots=self.proposal()
  self.assertEqual(reviews.propose(self.evidence,'personal',value,roots,None),p['id'])
  self.assertEqual(self.evidence.apply_automatic('personal',p['id'])['status'],'awaiting_approval')
  with self.assertRaises(ValueError):self.store.decide('personal',p['id'],p['fingerprint'],True,authority='standing')
  self.assertEqual(self.assignments(),before)
 def test_five_grounded_source_branches_can_be_proposed_without_changing_assignments(self):
  fresh=self.fixture.base.base
  for index in range(3):
   ids=['extra-area-'+str(index)+'-'+str(n) for n in range(3)]
   for message in ids:
    fresh.add(message,'Synthetic recurring project record')
    fresh.messages.record_search_content('personal',message,'A current collaborative research decision and project document.',complete=True)
   rows=list(self.store.message_rows('personal',ids).values())
   self.evidence.save('personal',rows,[replace(self.fixture.analysis(r),new_root=dict(name='Research activity '+str(index),scope='Recurring collaborative research and related project communications')) for r in rows],'fixture','reader')
   self.roots.append(next(r['root_id'] for r in self.evidence.current_records('personal') if r['message_id']==ids[0]))
  self.publish();self.enable();before=self.assignments();proposal,_,_=self.proposal()
  self.assertEqual(len(proposal['payload']['merge_roots']),5)
  self.assertEqual(self.assignments(),before)
 def test_approved_merge_queues_normal_ai_reanalysis_preserving_assignments_until_success(self):
  self.publish();self.enable();before=self.assignments();p,_,_=self.proposal()
  result=self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertEqual(result['reanalysis_queued'],6);self.assertEqual(self.assignments(),before)
  self.assertEqual(self.evidence.current_records('personal'),[])
  context=self.evidence.context('personal');self.assertNotIn(self.roots[1],{r['id'] for r in context['roots']})
  self.assertEqual(next(r for r in context['roots'] if r['id']==self.roots[0])['scope'],p['payload']['merge_scope'])
  self.assertEqual(self.store.apply('personal',p['id'])['affected'],0)
  rows=list(self.store.message_rows('personal',[r['message_id'] for r in self.rows[3:]]).values())
  self.evidence.save('personal',rows,[replace(self.fixture.analysis(r),root_id=self.roots[0],new_root=None) for r in rows],'fixture','reader')
  pipeline=TagPipeline(self.evidence,self.work,Mock());pipeline.organize('personal');pipeline.organize('personal')
  with self.store.connect() as db:
   self.assertEqual(db.execute('SELECT state FROM tag_root_merges WHERE source_root=?',(self.roots[1],)).fetchone()[0],'complete')
  target=result['category_ids'][0]
  for r in rows:self.assertEqual(self.store.message_row('personal',r['message_id'])['decision']['category_id'],target)
 def test_rejecting_merge_preserves_roots_and_does_not_reject_their_mail(self):
  self.publish();self.enable();p,value,roots=self.proposal();before=self.assignments()
  self.engine.decide('personal',p['id'],p['fingerprint'],False)
  self.assertEqual(self.assignments(),before);self.assertEqual(len(self.evidence.current_records('personal')),6)
  self.assertIn(sorted(self.roots),self.evidence.context('personal')['rejected_root_merges'])
  self.assertEqual(reviews.propose(self.evidence,'personal',value,roots,None),p['id'])
 def test_merge_publishes_parent_immediately_then_refines_and_retires_legacy_branch(self):
  from email_agent.infrastructure.database.canonical_taxonomy_store import SQLiteCanonicalTaxonomyStore
  self.publish();self.enable();p,_,_=self.proposal()
  with self.store.connect() as db,db:
   source=db.execute('SELECT category_id FROM tag_concepts WHERE id=?',(self.roots[1],)).fetchone()[0]
   db.execute("INSERT INTO taxonomy.categories VALUES('old_merge_child','Old branch','approved','folder-open')")
   db.execute("INSERT INTO taxonomy.category_hierarchy VALUES('old_merge_child',?,'section','published','synthetic')",(source,))
   db.execute("INSERT INTO taxonomy.local_category_accounts VALUES('old_merge_child','personal')")
   db.execute("UPDATE message_category_assignments SET category_id='old_merge_child' WHERE message_id=?",(self.rows[3]['message_id'],))
  before=self.assignments();self.engine.decide('personal',p['id'],p['fingerprint'],True)
  projection=SQLiteCanonicalTaxonomyStore(self.store.path,self.store.categories);projection.initialize()
  snapshot=projection.snapshot('personal')
  self.assertEqual(snapshot['merges'][0]['proposal_id'],p['id'])
  self.assertEqual(snapshot['merges'][0]['remaining_messages'],3)
  self.assertEqual(self.assignments(),before)
  self.assertEqual(projection.snapshot('university')['merges'],[])
  self.assertNotIn(source,{r['id'] for r in snapshot['roots']})
  self.assertEqual(snapshot['merges'][0]['state'],'refining')
  target=snapshot['merges'][0]['target_category_id']
  self.assertEqual(next(r for r in snapshot['sections'] if r['id']==source)['parent_id'],target)
  self.assertEqual(next(r for r in snapshot['sections'] if r['id']=='old_merge_child')['parent_id'],target)
  self.assertIn('old_merge_child',{r['id'] for r in snapshot['sections']})
  rows=list(self.store.message_rows('personal',[r['message_id'] for r in self.rows[3:]]).values())
  self.evidence.save('personal',rows,[replace(self.fixture.analysis(r),root_id=self.roots[0],new_root=None) for r in rows],'fixture','reader')
  pipeline=TagPipeline(self.evidence,self.work,Mock());pipeline.organize('personal');pipeline.organize('personal')
  snapshot=projection.snapshot('personal')
  self.assertEqual(snapshot['merges'],[])
  self.assertNotIn(source,{r['id'] for r in snapshot['roots']})
  self.assertNotIn('old_merge_child',{r['id'] for r in snapshot['sections']})
 def test_immediate_merge_preserves_deep_sections_and_all_message_locations(self):
  from email_agent.domain.navigation import ancestry,descendant_ids
  self.publish();self.enable();p,_,_=self.proposal()
  with self.store.connect() as db,db:
   source=db.execute('SELECT category_id FROM tag_concepts WHERE id=?',(self.roots[1],)).fetchone()[0]
   for id,parent in [('relationship-child',source),('purpose-child','relationship-child')]:
    db.execute("INSERT INTO taxonomy.categories VALUES(?,?,'approved','folder-open')",(id,id))
    db.execute("INSERT INTO taxonomy.category_hierarchy VALUES(?,?,'section','published','fixture')",(id,parent))
    db.execute("INSERT INTO taxonomy.local_category_accounts VALUES(?,'personal')",(id,))
   db.execute("UPDATE message_category_assignments SET category_id='purpose-child' WHERE message_id=?",(self.rows[3]['message_id'],))
  before=self.assignments();result=self.engine.decide('personal',p['id'],p['fingerprint'],True);target=result['category_ids'][0]
  self.assertEqual(self.assignments(),before)
  with self.store.connect() as db:
   catalog=[dict(id=r['category_id'],parent_id=r['parent_id'],kind=r['kind']) for r in db.execute("SELECT * FROM taxonomy.category_hierarchy WHERE state='published'")]
   self.assertEqual([r['id'] for r in ancestry('purpose-child',catalog)],[target,'relationship-child','purpose-child'])
   self.assertTrue({source,'relationship-child','purpose-child'}<=set(descendant_ids(target,catalog)))
   audits=db.execute("SELECT COUNT(*) FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='root_merge_structure_published'",(p['id'],)).fetchone()[0]
  self.evidence.finalize_root_merges('personal')
  with self.store.connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='root_merge_structure_published'",(p['id'],)).fetchone()[0],audits)
 def test_immediate_structure_failure_rolls_back_the_entire_publication(self):
  from unittest.mock import patch
  self.publish();self.enable();p,_,_=self.proposal();before=self.assignments()
  with self.store.connect() as db:old=[tuple(r) for r in db.execute('SELECT * FROM taxonomy.category_hierarchy ORDER BY category_id')]
  with patch('email_agent.infrastructure.database.merge_structure.ancestry',return_value=[]):
   with self.assertRaisesRegex(ValueError,'navigation'):self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertEqual(self.assignments(),before)
  with self.store.connect() as db:self.assertEqual([tuple(r) for r in db.execute('SELECT * FROM taxonomy.category_hierarchy ORDER BY category_id')],old)
 def test_changed_body_does_not_block_reviewed_folder_union_or_reclassify_mail(self):
  self.publish();self.enable();p,_,_=self.proposal();before=self.assignments()
  self.fixture.base.base.messages.record_search_content('personal',self.rows[3]['message_id'],'Completely different current evidence',complete=True)
  result=self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertEqual(result['status'],'applied')
  with self.store.connect() as db:
   category=db.execute('SELECT category_id FROM tag_concepts WHERE id=?',(self.roots[1],)).fetchone()[0]
   self.assertEqual(db.execute('SELECT kind FROM taxonomy.category_hierarchy WHERE category_id=?',(category,)).fetchone()[0],'section')
  self.assertEqual(self.assignments(),before)
 def test_changed_body_still_blocks_new_draft_publication_until_fresh_review(self):
  self.enable();p,_,_=self.proposal();before=self.assignments()
  self.fixture.base.base.messages.record_search_content('personal',self.rows[3]['message_id'],'Changed evidence for an unpublished category',complete=True)
  result=self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertTrue(result['publication_pending']);self.assertTrue(result['review_pending'])
  with self.store.connect() as db:
   self.assertEqual(db.execute("SELECT COUNT(*) FROM tag_concepts WHERE state='published'").fetchone()[0],0)
  self.assertEqual(self.assignments(),before)
 def test_evidence_from_only_one_root_or_another_account_cannot_propose_merge(self):
  self.publish();self.enable();_,value,roots=self.proposal()
  value['evidence_message_ids']=[roots[self.roots[0]]['members'][0]['message_id']]*2
  with self.assertRaises(ValueError):reviews.propose(self.evidence,'personal',value,roots,None)
  with self.assertRaises(ValueError):reviews.propose(self.evidence,'university',value,roots,None)

 def test_draft_merge_is_one_explicit_category_approval_without_assigning_mail(self):
  self.enable();before=self.assignments();p,_,_=self.proposal()
  result=self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertEqual(result['reanalysis_queued'],6);self.assertEqual(self.assignments(),before)
  self.assertEqual(len(result['category_ids']),1)
  with self.store.connect() as db:
   root=db.execute('SELECT state,category_id FROM tag_concepts WHERE id=?',(self.roots[0],)).fetchone()
   self.assertEqual(root['state'],'published');self.assertEqual(root['category_id'],result['category_ids'][0])
  self.assertEqual(next(r for r in self.evidence.context('personal')['roots'] if r['id']==self.roots[0])['scope'],p['payload']['merge_scope'])
 def test_changed_review_blocks_merge_without_changing_mail(self):
  from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
  self.publish();self.enable();p,_,_=self.proposal();before=self.assignments()
  FreshOrganizationStore(self.store).start('personal',restart_from=self.store.rebuild('personal'))
  after_reset=self.assignments()
  with self.assertRaises(ValueError):self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertEqual(self.assignments(),after_reset)
 def test_folder_union_preserves_manual_leaf_identity_and_does_not_retire_it(self):
  self.publish();self.enable();p,_,_=self.proposal()
  with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id=?",(self.rows[3]['message_id'],))
  before=self.assignments()
  self.assertEqual(self.engine.decide('personal',p['id'],p['fingerprint'],True)['status'],'applied')
  self.evidence.finalize_root_merges('personal')
  self.assertEqual(self.assignments(),before)
  with self.store.connect() as db:
   category=db.execute('SELECT category_id FROM tag_concepts WHERE id=?',(self.roots[1],)).fetchone()[0]
   self.assertEqual(db.execute('SELECT state FROM taxonomy.category_hierarchy WHERE category_id=?',(category,)).fetchone()[0],'published')
 def test_bad_optional_review_never_erases_saved_readings(self):
  self.enable();context=self.evidence.context('personal');before=self.assignments()
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks={},root_merges='untrusted invalid structure')),context,None)
  self.assertEqual(self.assignments(),before);self.assertEqual(len(self.evidence.current_records('personal')),6)

 def test_idle_mailbox_reviews_roots_without_waiting_for_another_email(self):
  from email_agent.application.hybrid_ai import HybridInference,InferenceResult
  from unittest.mock import patch
  self.enable();provider=Mock()
  def answer(model,system,data,schema,**kwargs):
   self.assertEqual(data['messages'],[]);self.assertTrue(data['review_only'])
   checks=[self.check(root_id=r['id'],broad=True,reason='Synthetic comparative review confirms a broad recurring area') for r in data['roots'] if r.get('review_required')]
   return InferenceResult(json.dumps(dict(root_checks=checks,root_merges=[])),model.provider,model.model,{},.01)
  provider.analyze.side_effect=answer
  pipeline=TagPipeline(self.evidence,self.work,HybridInference(self.work,lambda _:provider))
  with patch.object(self.evidence,'select',return_value=[]):
   self.assertEqual(pipeline.step('personal')['status'],'taxonomy_reviewed')
   pipeline.step('personal')
   calls=provider.analyze.call_count
   for _ in range(3):pipeline.step('personal')
   self.assertEqual(provider.analyze.call_count,calls)
  self.assertTrue(self.store.proposals('personal'))
 def test_failed_idle_review_is_bounded_and_preserves_mail(self):
  from email_agent.application.hybrid_ai import HybridInference,InferenceResult
  from unittest.mock import patch
  self.enable();provider=Mock();provider.analyze.return_value=InferenceResult('invalid JSON','mistral',self.fixture.base.cap.model,{},.01)
  pipeline=TagPipeline(self.evidence,self.work,HybridInference(self.work,lambda _:provider));before=self.assignments()
  with patch.object(self.evidence,'select',return_value=[]):
   self.assertEqual(pipeline.step('personal')['status'],'taxonomy_review_waiting')
   for _ in range(3):pipeline.step('personal')
  self.assertEqual(provider.analyze.call_count,1);self.assertEqual(self.assignments(),before)

 def test_independent_root_review_survives_rejection_of_current_mail(self):
  from email_agent.application.hybrid_ai import HybridInference,InferenceResult
  self.enable();provider=Mock()
  def answer(model,system,data,schema,**kwargs):
   analyses=[dict(id=m['id'],root_id='unknown-foreign-root',new_root=None,rename_root=None,intent='A current synthetic message',confidence=.9,uncertain=False,evidence=[dict(source_id=m['id']+':excerpt:0')],tags=[]) for m in data['messages']]
   checks=[self.check(root_id=r['id'],broad=True,reason='Synthetic comparative review of recurring relationships and purposes',nearest_root_id=next(other['id'] for other in data['roots'] if other['id']!=r['id'])) for r in data['roots'] if r.get('review_required')]
   return InferenceResult(json.dumps(dict(analyses=analyses,root_checks=checks,root_merges=[])),model.provider,model.model,{},.01)
  provider.analyze.side_effect=answer
  pipeline=TagPipeline(self.evidence,self.work,HybridInference(self.work,lambda _:provider))
  result=pipeline.step('personal')
  self.assertEqual(result['status'],'invalid_analysis');self.assertEqual(result['accepted'],0)
  self.assertEqual(len(self.evidence.current_records('personal')),6)
  self.assertEqual(len([p for p in self.store.proposals('personal') if p['status']=='suggested']),2)

 def test_idle_review_activity_is_distinct_from_reclassifying_mail(self):
  from email_agent.infrastructure.database.activity_store import SQLiteActivityStore
  row=dict(id=1,account_id='personal',provider='fixture',model='reader',message_count=2,worker_id='fixture',routing_reason=None,lease_until=200,created_at=100,task_key='root-review:fixture')
  self.assertEqual(SQLiteActivityStore.active_run(row,tagged=True)['task'],'Reviewing category scopes and overlaps')

 def test_ai_can_generalize_an_unapproved_draft_without_assigning_mail(self):
  self.enable();context=self.evidence.context('personal');before=self.assignments();root=self.roots[0]
  reply=dict(root_checks=[self.check(root_id=root,broad=False,reason='Document records are a narrow activity within the broader recurring research area',broader_name='Collaborative research',broader_scope='Recurring research collaboration across different projects, relationships and communication purposes')])
  self.evidence.record_root_review('personal',json.dumps(reply),context,None)
  self.assertEqual(self.assignments(),before)
  with self.store.connect() as db:
   row=db.execute('SELECT * FROM tag_concepts WHERE id=?',(root,)).fetchone()
   self.assertEqual(row['name'],'Collaborative research');self.assertEqual(row['state'],'collecting');self.assertIsNone(row['category_id'])
   self.assertFalse(reviews.reviewed(db,'personal',row))
  context=self.evidence.context('personal')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root,True,'Fresh comparison confirms a durable independent area')])),context,None)
  with self.store.connect() as db:
   self.assertTrue(reviews.reviewed(db,'personal',dict(db.execute('SELECT * FROM tag_concepts WHERE id=?',(root,)).fetchone())))
  ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
  proposal=self.evidence.propose_node('personal',[root],ids)
  self.assertEqual(next(p for p in self.store.proposals('personal') if p['id']==proposal)['payload']['name'],'Collaborative research')
  self.assertEqual(self.evidence.apply_automatic('personal',proposal)['status'],'awaiting_approval')

 def test_merge_scope_change_requires_a_fresh_exact_approval(self):
  self.publish();self.enable();old,value,roots=self.proposal();before=self.assignments()
  value['scope']='A revised broader membership definition requiring a new explicit review'
  self.assertEqual(reviews.propose(self.evidence,'personal',value,roots,None),old['id'])
  with self.assertRaisesRegex(ValueError,'refresh'):self.engine.decide('personal',old['id'],old['fingerprint'],True)
  self.assertEqual(self.assignments(),before)

 def test_recorded_merge_approval_resumes_after_interruption(self):
  self.publish();self.enable();p,_,_=self.proposal();before=self.assignments()
  self.store.decide('personal',p['id'],p['fingerprint'],True)
  TagPipeline(self.evidence,self.work,Mock()).organize('personal')
  self.assertEqual(next(v for v in self.store.proposals('personal') if v['id']==p['id'])['status'],'applied')
  self.assertEqual(self.assignments(),before)
 def test_stale_approved_merge_cannot_block_all_future_mail(self):
  self.publish();self.enable();p,_,_=self.proposal()
  self.store.decide('personal',p['id'],p['fingerprint'],True)
  self.fixture.base.base.messages.record_search_content('personal',self.rows[3]['message_id'],'New current evidence requiring another preview',complete=True)
  before=self.assignments();self.evidence.resume_root_merges('personal')
  self.assertEqual(next(v for v in self.store.proposals('personal') if v['id']==p['id'])['status'],'applied')
  reachable=False
  for _ in range(6):
   batch=self.evidence.select('personal',3)
   if self.rows[3]['message_id'] in {r['message_id'] for r in batch}:reachable=True;break
   self.evidence.save('personal',batch,[replace(self.fixture.analysis(r),root_id=self.roots[0],new_root=None) for r in batch],'fixture','reader')
  self.assertTrue(reachable,'Changed mail must remain reachable after the finite merge refinement queue')
  self.assertEqual(self.assignments(),before)

 def test_ai_detected_narrower_root_proposes_merge_even_without_separate_merge_array(self):
  self.publish();self.enable();context=self.evidence.context('personal');before=self.assignments()
  reply=dict(root_checks=[self.check(root_id=self.roots[0],broad=True,reason='This activity is part of the other existing broad area',relation='narrower',nearest_root_id=self.roots[1],boundary='The same underlying research relationships and purposes are split between two overlapping roots')],root_merges=[])
  self.evidence.record_root_review('personal',json.dumps(reply),context,None)
  proposals=[p for p in self.store.proposals('personal') if p['payload'].get('action')=='merge_roots']
  self.assertEqual(len(proposals),1);self.assertEqual(proposals[0]['status'],'validation_pending')
  self.assertEqual(proposals[0]['payload']['merge_target'],self.roots[1]);self.assertEqual(self.assignments(),before)
  with self.store.connect() as db:self.assertFalse(db.execute('SELECT broad FROM tag_root_scope_checks WHERE root_id=?',(self.roots[0],)).fetchone()[0])

 def test_scope_contract_upgrade_defers_stale_positive_preview_and_blocks_approval(self):
  root=self.roots[0];ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
  id=self.evidence.propose_node('personal',[root],ids);p=next(p for p in self.store.proposals('personal') if p['id']==id)
  self.enable()
  with self.store.connect() as db,db:
   db.execute("INSERT INTO tag_root_scope_checks(account_id,review_id,root_id,definition,broad,reason,attempt_id) VALUES(?,?,?,?,1,'Old non-comparative verdict',NULL)",('personal',self.store.rebuild('personal'),root,'obsolete-contract'))
   reviews.initialize(db)
  self.assertEqual(next(p for p in self.store.proposals('personal') if p['id']==id)['status'],'deferred')
  before=self.assignments()
  with self.assertRaisesRegex(ValueError,'scope review'):self.engine.decide('personal',id,p['fingerprint'],True)
  self.assertEqual(self.assignments(),before)

 def test_negative_scope_is_revisited_when_more_mail_supports_it(self):
  self.enable();root=self.roots[0];context=self.evidence.context('personal')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root_id=root,broad=False,reason='Not enough diverse evidence for a broad independent area yet')])),context,None)
  current=next(r for r in self.evidence.context('personal')['roots'] if r['id']==root)
  self.assertFalse(current['review_required'])
  rows=list(self.store.message_rows('personal',['personal-0','personal-1','personal-2']).values())
  self.evidence.save('personal',rows,[replace(self.fixture.analysis(r),root_id=root,new_root=None) for r in rows],'fixture','reader')
  current=next(r for r in self.evidence.context('personal')['roots'] if r['id']==root)
  self.assertTrue(current['review_required'])

 def test_approval_survives_audited_ai_generalization_of_same_root_but_not_untracked_change(self):
  root=self.roots[0];ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
  id=self.evidence.propose_node('personal',[root],ids)
  proposal=next(p for p in self.store.proposals('personal') if p['id']==id)
  self.store.decide('personal',id,proposal['fingerprint'],True)
  self.enable();context=self.evidence.context('personal')
  reply=dict(root_checks=[self.check(root,False,'The draft should cover the whole recurring broad area',broader_name='Collaborative research',broader_scope='Recurring research collaboration across different projects and communication purposes')])
  self.evidence.record_root_review('personal',json.dumps(reply),context,None)
  with self.assertRaisesRegex(ValueError,'scope review is still pending'):self.evidence.apply_automatic('personal',id)
  context=self.evidence.context('personal')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root,True,'Fresh comparison supports an independent area')])),context,None)
  result=self.evidence.apply_automatic('personal',id)
  self.assertEqual(result['status'],'applied');self.assertEqual(result['affected'],3)
  self.assertEqual(self.evidence.apply_automatic('personal',id)['affected'],0)
  category=result['category_ids'][0]
  with self.store.connect() as db:
   self.assertEqual(db.execute('SELECT name FROM taxonomy.categories WHERE id=?',(category,)).fetchone()[0],'Collaborative research')
   self.assertEqual(db.execute("SELECT COUNT(*) FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='ai_generalized_definition_refreshed'",(id,)).fetchone()[0],1)
 def test_untracked_definition_change_never_inherits_an_approval(self):
  root=self.roots[0];ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
  id=self.evidence.propose_node('personal',[root],ids);proposal=next(p for p in self.store.proposals('personal') if p['id']==id)
  self.store.decide('personal',id,proposal['fingerprint'],True)
  with self.store.connect() as db,db:db.execute("UPDATE tag_concepts SET name='Unverified change' WHERE id=?",(root,))
  before=self.assignments()
  with self.assertRaisesRegex(ValueError,'audited AI'):self.store.apply('personal',id)
  self.assertEqual(self.assignments(),before)

 def test_new_supported_neighbor_invalidates_previous_comparative_scope_checks(self):
  self.enable();context=self.evidence.context('personal')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root,True,'Independent broad membership boundary') for root in self.roots])),context,None)
  self.assertFalse(any(r['review_required'] for r in self.evidence.context('personal')['roots']))
  rows=self.fixture.rows[:3]
  self.evidence.save('personal',rows,[replace(self.fixture.analysis(r),new_root=dict(name='Independent recurring services',scope='A different recurring broad area for comparison')) for r in rows],'fixture','reader')
  required={r['id'] for r in self.evidence.context('personal')['roots'] if r['review_required']}
  self.assertTrue(required & set(self.roots))
 def test_purpose_distribution_covers_every_current_reading_not_only_representatives(self):
  self.enable();context=self.evidence.context('personal')
  for root in context['roots']:
   self.assertEqual(sum(p['count'] for p in root['purpose_distribution']),root['support'])
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root,True,'Independent broad membership boundary') for root in self.roots])),context,None)
  row=self.rows[0];old=self.fixture.analysis(row)
  tag=dict(id=None,kind='purpose',label='A different current action',definition='A distinct present action requiring a fresh scope comparison',primary=True,evidence=list(old.evidence))
  self.evidence.save('personal',[row],[replace(old,root_id=self.roots[0],new_root=None,tags=(tag,))],'fixture','reader')
  current=next(r for r in self.evidence.context('personal')['roots'] if r['id']==self.roots[0])
  self.assertTrue(current['review_required'])
  self.assertEqual(sum(p['count'] for p in current['purpose_distribution']),3)

 def test_model_selected_misfit_purpose_requeues_only_its_owned_mail_once(self):
  self.publish();self.enable();root=self.roots[0];rows=self.rows[:3]
  analyses=[]
  for row in rows:
   a=self.fixture.analysis(row);tag=dict(id=None,kind='purpose',label='Different current purpose',definition='A recurring action selected for a scope-fit review',primary=True,evidence=list(a.evidence))
   analyses.append(replace(a,root_id=root,new_root=None,tags=(tag,)))
  self.evidence.save('personal',rows,analyses,'fixture','reader')
  purpose=self.evidence.current_records('personal',root)[0]['purpose_id'];context=self.evidence.context('personal');before=self.assignments()
  reply=dict(root_checks=[self.check(root,True,'The supplied purpose does not fit this root scope',reanalyse_purpose_ids=[purpose])])
  self.evidence.record_root_review('personal',json.dumps(reply),context,None)
  self.assertEqual(self.assignments(),before)
  self.assertFalse(self.evidence.current_records('personal',root))
  self.assertTrue({r['message_id'] for r in self.evidence.select('personal',2)}<={r['message_id'] for r in rows})
  self.assertTrue(all('scope_review_feedback' in r for r in self.evidence.select('personal',2)))
  self.evidence.save('personal',rows,analyses,'fixture','reader')
  context=self.evidence.context('personal')
  for node in context['roots']:
   if node['id']==root:node['review_required']=True
  self.evidence.record_root_review('personal',json.dumps(reply),context,None)
  self.assertEqual(len(self.evidence.current_records('personal',root)),3)
  with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_scope_reanalysis').fetchone()[0],3)
 def test_foreign_or_unknown_misfit_purpose_cannot_requeue_mail(self):
  self.publish();self.enable();before=self.assignments();context=self.evidence.context('personal')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(self.roots[0],True,'Independent scope',reanalyse_purpose_ids=['foreign-purpose'])])),context,None)
  self.assertEqual(self.assignments(),before)
  self.assertEqual(len(self.evidence.current_records('personal')),6)
  with self.store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_scope_reanalysis').fetchone()[0],0)

 def test_changed_review_contract_reopens_exhausted_idle_audit_without_resetting_provider_quota(self):
  from unittest.mock import patch
  self.enable();pending=self.evidence.idle_root_review('personal');revision=pending[1]
  self.evidence.finish_idle_root_review('personal',revision,False);self.evidence.finish_idle_root_review('personal',revision,False)
  with self.store.connect() as db,db:db.execute('UPDATE tag_root_idle_reviews SET due=0')
  self.assertIsNone(self.evidence.idle_root_review('personal'))
  with patch('email_agent.application.tag_analysis.ROOT_REVIEW_SYSTEM','A revised synthetic review contract'):
   refreshed=self.evidence.idle_root_review('personal')
  self.assertIsNotNone(refreshed);self.assertNotEqual(refreshed[1],revision)

 def test_merge_approval_busy_is_pending_and_resumes_with_original_consent(self):
  from unittest.mock import patch
  from email_agent.application.organization_contract import PublicationBusy
  self.publish();self.enable();p,_,_=self.proposal();before=self.assignments()
  with patch.object(self.store,'apply',side_effect=PublicationBusy('Synthetic reader is busy')):
   result=self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.assertTrue(result['publication_pending']);self.assertEqual(self.assignments(),before)
  self.evidence.resume_root_merges('personal')
  self.assertEqual(next(v for v in self.store.proposals('personal') if v['id']==p['id'])['status'],'applied')
  self.assertEqual(self.assignments(),before)

 def test_section_level_difference_cannot_qualify_a_root(self):
  self.enable();root=self.roots[0];before=self.assignments()
  for basis in ('relationship','purpose_or_stage','document_type','industry_or_product_type','audience_or_department','delivery_channel'):
   context=self.evidence.context('personal')
   for item in context['roots']:item['review_required']=item['id']==root
   self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root,True,'Recurring product distinction',separation_basis=basis)])),context,None)
   with self.store.connect() as db:
    row=db.execute('SELECT * FROM tag_concepts WHERE id=?',(root,)).fetchone()
    self.assertFalse(reviews.reviewed(db,'personal',row),basis)
  self.assertEqual(self.assignments(),before)

 def test_stale_peer_comparison_cannot_publish_or_approve_a_root(self):
  self.enable();root=self.roots[0];context=self.evidence.context('personal')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root,True,'Independent current boundary')])),context,None)
  ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
  proposal=self.evidence.propose_node('personal',[root],ids)
  self.assertIsNotNone(proposal)
  rows=self.fixture.rows[:3]
  self.evidence.save('personal',rows,[replace(self.fixture.analysis(r),new_root=dict(name='Another broad area',scope='A new peer membership boundary')) for r in rows],'fixture','reader')
  before=self.assignments()
  with self.store.connect() as db:
   node=db.execute('SELECT * FROM tag_concepts WHERE id=?',(root,)).fetchone()
   self.assertFalse(reviews.reviewed(db,'personal',node))
  self.assertIsNone(self.evidence.propose_node('personal',[root],ids))
  p=next(p for p in self.store.proposals('personal') if p['id']==proposal)
  with self.assertRaisesRegex(ValueError,'scope review'):self.engine.decide('personal',proposal,p['fingerprint'],True)
  self.assertEqual(self.assignments(),before)

 def test_changed_purpose_cannot_reuse_a_positive_root_publication_check(self):
  self.enable();root=self.roots[0];context=self.evidence.context('personal')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root,True,'Independent current boundary')])),context,None)
  row=self.rows[0];old=self.fixture.analysis(row)
  tag=dict(id=None,kind='purpose',label='Another purpose',definition='A newly observed purpose',primary=True,evidence=list(old.evidence))
  self.evidence.save('personal',[row],[replace(old,root_id=root,new_root=None,tags=(tag,))],'fixture','reader')
  with self.store.connect() as db:
   node=db.execute('SELECT * FROM tag_concepts WHERE id=?',(root,)).fetchone()
   self.assertFalse(reviews.reviewed(db,'personal',node))

 def test_pending_fresh_scope_review_preserves_recorded_user_approval(self):
  self.enable();root=self.roots[0];context=self.evidence.context('personal')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[self.check(root,True,'Independent current boundary')])),context,None)
  ids=[r['message_id'] for r in self.evidence.current_records('personal',root)]
  id=self.evidence.propose_node('personal',[root],ids)
  proposal=next(p for p in self.store.proposals('personal') if p['id']==id)
  self.store.decide('personal',id,proposal['fingerprint'],True)
  rows=self.fixture.rows[:3]
  self.evidence.save('personal',rows,[replace(self.fixture.analysis(r),new_root=dict(name='A new neighboring area',scope='A new durable peer boundary')) for r in rows],'fixture','reader')
  before=self.assignments();self.evidence.resume_root_merges('personal')
  self.assertEqual(next(p for p in self.store.proposals('personal') if p['id']==id)['status'],'approved')
  self.assertEqual(self.assignments(),before)
