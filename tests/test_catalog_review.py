"""Whole published-catalog discovery, current evidence and human merge gates."""
import json,time,unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
from email_agent.application.catalog_review import CatalogReview,request,validate
from email_agent.infrastructure.database.catalog_review_store import CatalogReviewStore
from email_agent.infrastructure.database.merge_review_store import MergeReviewStore
import test_root_consolidation as fixture

class CatalogReviewTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.RootConsolidationTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.case.publish();self.case.enable()
  self.evidence=self.case.evidence;self.semantic=self.case.store;self.store=CatalogReviewStore(self.evidence)
 def candidate(self):
  row=self.store.pending('personal');self.assertIsNotNone(row);return row
 def reply(self,row):
  roots=row['context']['roots']
  return dict(root_merges=[dict(root_ids=[r['id'] for r in roots],target_root_id=roots[0]['id'],name='Collaborative research',scope='Research collaboration and communication across projects and purposes',reason='These scopes are natural recurring branches of one research area',evidence_message_ids=[r['members'][0]['message_id'] for r in roots])],root_assessments=[dict(root_id=r['id'],decision='merge',reason='A natural branch of the same area') for r in roots],reason='The same durable area is fragmented by communication purpose')
 def test_complete_published_catalog_and_all_purpose_types_are_supplied(self):
  row=self.candidate();data,schema,ids=request('personal',row)
  self.assertEqual({r['id'] for r in data['roots']},set(self.case.roots));self.assertTrue(ids)
  self.assertTrue(all(r['purpose_distribution'] and r['members'] for r in data['roots']))
  self.assertEqual(schema['properties']['areas']['maxItems'],2)
 def partition(self,row):
  value=self.reply(row);area=value['root_merges'][0];area.pop('root_ids');area['unit_ids']=['u0','u1']
  return dict(areas=[area],unresolved_units=[],reason='Complete grounded parent partition')
 def test_complete_partition_proposes_only_grounded_merges(self):
  row=self.candidate();result=validate(json.dumps(self.partition(row)),row)
  self.assertEqual(set(result['root_merges'][0]['root_ids']),set(self.case.roots))
  self.assertEqual({a['decision'] for a in result['root_assessments']},{'merge'})
 def test_partition_keeps_and_unresolved_units_do_not_create_actions(self):
  row=self.candidate();value=dict(areas=[dict(unit_ids=['u0'],target_root_id=None,name=None,scope=None,reason='Retain this area',evidence_message_ids=[])],unresolved_units=[dict(unit_id='u1',reason='Distinct current purpose')],reason='No grounded shared parent')
  result=validate(json.dumps(value),row)
  self.assertEqual(result['root_merges'],[])
  self.assertEqual({a['decision'] for a in result['root_assessments']},{'keep'})
 def test_partition_requires_exact_complete_owned_unit_coverage(self):
  row=self.candidate()
  for units,unresolved in ((['u0'],[]),(['u0','u0'],[]),(['u0','foreign'],[]),(['u0','u1'],[dict(unit_id='u0',reason='Duplicate')])):
   value=self.partition(row);value['areas'][0]['unit_ids']=units;value['unresolved_units']=unresolved
   with self.assertRaises(ValueError):validate(json.dumps(value),row)
 def test_partition_never_invents_evidence_for_missing_source(self):
  row=self.candidate();value=self.partition(row);value['areas'][0]['evidence_message_ids'].pop()
  with self.assertRaisesRegex(ValueError,'Every source'):validate(json.dumps(value),row)
 def test_partition_refinement_preserves_every_original_source(self):
  row=self.candidate();original=deepcopy(row['context']['roots']);extra=deepcopy(original[0]);extra['id']='extra'
  for member in extra['members']:member['message_id']='extra-'+member['message_id']
  row['context']['roots'].append(extra);row['context']['proposed_root_merges']=[dict(root_ids=[r['id'] for r in original],name='Research',scope='Research communications')]
  value=self.partition(row);value['areas'][0]['evidence_message_ids']=[r['members'][0]['message_id'] for r in row['context']['roots']]
  result=validate(json.dumps(value),row)
  self.assertEqual(set(result['root_merges'][0]['root_ids']),{r['id'] for r in row['context']['roots']})
 def test_discovery_creates_pending_review_without_changing_categories_or_assignments(self):
  row=self.candidate();before=self.case.assignments();value=validate(json.dumps(self.reply(row)),row)
  self.assertTrue(self.store.reserve('personal',row['revision']))
  self.assertTrue(self.store.save('personal',row,value['root_merges'],value['reason'],123))
  self.store.finish('personal',row['revision'],True)
  self.assertEqual(self.case.assignments(),before)
  pending=MergeReviewStore(self.evidence).pending('personal');self.assertIsNotNone(pending)
  with self.assertRaisesRegex(ValueError,'compatibility'):self.semantic.decide('personal',pending['id'],pending['fingerprint'],True)
 def test_no_consolidation_has_a_recorded_reason_and_is_not_repeated(self):
  row=self.candidate();self.assertTrue(self.store.reserve('personal',row['revision']))
  self.assertTrue(self.store.save('personal',row,[],'These are independently useful durable areas',123))
  self.store.finish('personal',row['revision'],True)
  with self.semantic.connect() as db,db:db.execute('UPDATE tag_published_catalog_reviews SET due=0')
  self.assertIsNone(self.store.pending('personal'))
 def test_foreign_or_unsupported_sources_and_evidence_are_rejected(self):
  row=self.candidate();value=self.reply(row);value['root_merges'][0]['root_ids'][0]='foreign'
  with self.assertRaises(ValueError):validate(json.dumps(value),row)
  value=self.reply(row);value['root_merges'][0]['evidence_message_ids']=['foreign','other']
  with self.assertRaises(ValueError):validate(json.dumps(value),row)
  value=self.reply(row);row['context']['roots'][0]['state']='collecting'
  with self.assertRaises(ValueError):validate(json.dumps(value),row)
 def test_reserved_and_rejected_sources_cannot_be_reproposed(self):
  row=self.candidate();value=self.reply(row);row['context']['pending_root_merges']=[value['root_merges'][0]['root_ids']]
  with self.assertRaises(ValueError):validate(json.dumps(value),row)
  row['context']['pending_root_merges']=[];row['context']['rejected_root_merges']=[value['root_merges'][0]['root_ids']]
  with self.assertRaises(ValueError):validate(json.dumps(value),row)
 def test_same_purpose_more_support_does_not_reset_review_budget(self):
  row=self.candidate();context=deepcopy(row['context']);context['roots'][0]['support']+=50;context['roots'][0]['purpose_distribution'][0]['count']+=50
  self.assertEqual(self.store.revision(context),row['revision'])
  context['roots'][0]['purpose_distribution'].append(dict(purpose_id='new',purpose='Another current purpose',count=3))
  self.assertNotEqual(self.store.revision(context),row['revision'])
 def test_changed_scope_rejects_stale_discovery(self):
  row=self.candidate();value=self.reply(row);before=self.case.assignments()
  self.assertTrue(self.store.reserve('personal',row['revision']))
  with self.semantic.connect() as db,db:db.execute("UPDATE semantic_profiles SET definition=json_set(definition,'$.purpose','Changed current membership') WHERE account_id='personal' AND category_id=?",(row['context']['roots'][0]['category_id'],))
  self.assertFalse(self.store.save('personal',row,value['root_merges'],value['reason'],123))
  self.assertEqual(self.case.assignments(),before)
 def test_unavailable_paid_or_gemini_models_consume_no_attempt(self):
  for models in ([],[SimpleNamespace(free=False,provider='fixture')],[SimpleNamespace(free=True,provider='gemini')]):
   inference=Mock();inference.options.return_value=models
   result=CatalogReview(self.store,Mock(),inference).step('personal')
   self.assertEqual(result['status'],'catalog_waiting_capacity');self.assertEqual(result['requests'],0)
   inference.run.assert_not_called()
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_published_catalog_reviews').fetchone()[0],0)
 def test_one_discovery_request_uses_normal_router_and_never_applies(self):
  row=self.candidate();inference=Mock();model=SimpleNamespace(free=True,provider='fixture',model='reader')
  inference.options.return_value=[model];inference.run.return_value=(SimpleNamespace(text=json.dumps(self.reply(row)),usage={'attempt_id':123}),model)
  before=self.case.assignments();result=CatalogReview(self.store,Mock(),inference).step('personal')
  self.assertEqual(result['requests'],1);self.assertTrue(result['progress']);self.assertEqual(inference.run.call_args.kwargs['max_candidates'],1)
  self.assertEqual(self.case.assignments(),before)
 def test_manual_review_queues_behind_live_batch_without_duplicating_it(self):
  from email_agent.application.tag_pipeline import TagPipeline
  reviewer=CatalogReview(self.store,self.case.work,Mock())
  pipeline=TagPipeline(self.evidence,self.case.work,Mock(),catalog_review=reviewer)
  owner=self.evidence.claim('personal')
  try:
   result=pipeline.review_published_catalog('personal')
   self.assertEqual(result['status'],'queued');self.assertEqual(result['scheduled_requests'],1)
   self.assertEqual(self.store.pending_request('personal'),'catalog')
   self.assertEqual(pipeline.step('personal')['status'],'batch_in_progress')
   reviewer.inference.run.assert_not_called()
  finally:self.evidence.release('personal',owner)

 def test_explicit_requests_are_idempotent_and_discovery_precedes_validation(self):
  self.assertTrue(self.store.enqueue('personal','validation'))
  self.assertTrue(self.store.enqueue('personal','catalog'))
  self.assertFalse(self.store.enqueue('personal','catalog'))
  self.assertEqual(self.store.pending_request('personal'),'catalog')
  self.store.finish_request('personal','catalog',dict(status='reviewed',requests=1))
  self.assertEqual(self.store.pending_request('personal'),'validation')
  self.assertIsNone(self.store.pending_request('university'))

 def test_requested_catalog_gets_next_safe_turn_then_is_consumed(self):
  from email_agent.application.tag_pipeline import TagPipeline
  reviewer=CatalogReview(self.store,self.case.work,Mock())
  reviewer.step=Mock(return_value=dict(status='published_catalog_reviewed',accepted=0,progress=True))
  pipeline=TagPipeline(self.evidence,self.case.work,Mock(),catalog_review=reviewer)
  pipeline.review_published_catalog('personal')
  self.assertEqual(pipeline.step('personal')['status'],'published_catalog_reviewed')
  self.assertIsNone(self.store.pending_request('personal'))
  reviewer.step.assert_called_once()


 def test_presentation_length_does_not_discard_complete_grounded_membership(self):
  row=self.candidate();value=self.reply(row)
  scope='This complete membership boundary includes each recurring project relationship, communication purpose and retained record without dropping any source purpose. '*3
  value['root_merges'][0]['scope']=scope;value['root_merges'][0]['reason']='A detailed reason for these natural branches. '*20;value['reason']='A detailed catalog simplification explanation. '*20
  accepted=validate(json.dumps(value),row)
  self.assertEqual(accepted['root_merges'][0]['scope'],scope)
  self.assertLessEqual(len(accepted['reason']),500);self.assertLessEqual(len(accepted['root_merges'][0]['reason']),500)
 def test_large_or_invalid_membership_is_never_truncated_to_pass(self):
  row=self.candidate();value=self.reply(row);value['root_merges'][0]['scope']='X'*1001
  with self.assertRaises(ValueError):validate(json.dumps(value),row)
 def test_retry_generation_changes_request_identity_without_resetting_provider_limits(self):
  row=self.candidate();self.assertTrue(self.store.reserve('personal',row['revision']));self.store.finish('personal',row['revision'],False)
  with self.semantic.connect() as db,db:db.execute('UPDATE tag_published_catalog_reviews SET due=0')
  refreshed=self.candidate();self.assertEqual(refreshed['revision'],row['revision']);self.assertEqual(refreshed['generation'],1)
 def test_discovery_keeps_all_purpose_types_and_bounds_only_representative_count(self):
  row=self.candidate();data,_,_=request('personal',row)
  self.assertTrue(all(len(r['members'])<=2 for r in data['roots']))
  self.assertEqual([r['purpose_distribution'] for r in data['roots']],[[[p['purpose'],p['count']] for p in r['purpose_distribution']] for r in row['context']['roots']])

 def test_provider_admission_race_retains_request_and_does_not_spend_review_attempt(self):
  from email_agent.application.hybrid_ai import ModelFailure
  from email_agent.application.tag_pipeline import TagPipeline
  inference=Mock();inference.options.return_value=[SimpleNamespace(free=True,provider='fixture',model='reader')]
  inference.run.side_effect=ModelFailure('busy','No available capacity')
  reviewer=CatalogReview(self.store,self.case.work,inference)
  pipeline=TagPipeline(self.evidence,self.case.work,inference,catalog_review=reviewer)
  pipeline.review_published_catalog('personal')
  self.assertIsNone(pipeline._requested_catalog_review('personal',45,None))
  self.assertEqual(self.store.pending_request('personal'),'catalog')
  with self.semantic.connect() as db:
   self.assertEqual(db.execute("SELECT attempts FROM tag_published_catalog_reviews WHERE account_id='personal'").fetchone()[0],0)
  inference.run.reset_mock()
  self.assertIsNone(pipeline._requested_catalog_review('personal',45,None))
  inference.run.assert_not_called()
  self.assertEqual(self.store.pending_request('personal'),'catalog')

 def test_independent_rejection_reopens_catalog_with_feedback_without_repeating_exact_plan(self):
  row=self.candidate();value=self.reply(row)
  self.assertTrue(self.store.reserve('personal',row['revision']))
  self.assertTrue(self.store.save('personal',row,value['root_merges'],value['reason'],123))
  self.store.finish('personal',row['revision'],True)
  reviewer=MergeReviewStore(self.evidence);pending=reviewer.pending('personal')
  self.assertTrue(reviewer.save(pending,dict(compatible=False,reason='The combined scope omits one source purpose',evidence_message_ids=[]),124))
  context=self.store.context('personal')
  self.assertNotEqual(self.store.revision(context),row['revision'])
  self.assertEqual(set(context['independent_rejections'][0]['root_ids']),set(value['root_merges'][0]['root_ids']))
  data,_,_=request('personal',dict(context=context))
  self.assertTrue(data['independent_rejections'])
  with self.assertRaises(ValueError):validate(json.dumps(value),dict(context=context))

 def test_every_root_must_have_one_consistent_assessment(self):
  row=self.candidate();value=self.reply(row)
  value['root_assessments'].pop()
  with self.assertRaisesRegex(ValueError,'Every published root'):validate(json.dumps(value),row)
  value=self.reply(row);value['root_assessments'][0]['decision']='keep'
  self.assertEqual(validate(json.dumps(value),row)['root_assessments'][0]['decision'],'merge')
 def test_overlapping_groups_are_rejected(self):
  row=self.candidate();value=self.reply(row);value['root_merges']*=2
  with self.assertRaisesRegex(ValueError,'disjoint'):validate(json.dumps(value),row)
 def test_one_parent_can_preserve_more_than_four_related_source_branches(self):
  row=self.candidate();original=deepcopy(row['context']['roots'])
  for batch in range(2):
   extra=deepcopy(original)
   for r in extra:
    r['id']=str(batch)+'-'+r['id']
    for m in r['members']:m['message_id']=str(batch)+'-'+m['message_id']
   row['context']['roots']+=extra
  value=self.reply(row)
  self.assertEqual(len(validate(json.dumps(value),row)['root_merges'][0]['root_ids']),6)
  _,schema,_=request('personal',row)
  self.assertEqual(schema['properties']['areas']['items']['properties']['unit_ids']['maxItems'],8)
 def test_tentative_pairs_can_be_refined_only_as_complete_groups(self):
  row=self.candidate();original=deepcopy(row['context']['roots']);extra=deepcopy(original)
  for r in extra:
   r['id']='extra-'+r['id']
   for m in r['members']:m['message_id']='extra-'+m['message_id']
  row['context']['roots']+=extra
  row['context']['proposed_root_merges']=[dict(root_ids=[r['id'] for r in original],name='Tentative research area',scope='Research communications')]
  value=self.reply(row)
  self.assertEqual(len(validate(json.dumps(value),row)['root_merges'][0]['root_ids']),4)
  value=self.reply(row);group=value['root_merges'][0];group['root_ids']=[original[0]['id'],extra[0]['id']];group['evidence_message_ids']=[original[0]['members'][0]['message_id'],extra[0]['members'][0]['message_id']]
  with self.assertRaisesRegex(ValueError,'complete tentative group'):validate(json.dumps(value),row)
 def test_planning_units_expand_a_verified_pair_without_losing_source_evidence(self):
  row=self.candidate();original=deepcopy(row['context']['roots']);extra=deepcopy(original)
  for r in extra:
   r['id']='extra-'+r['id']
   for m in r['members']:m['message_id']='extra-'+m['message_id']
  row['context']['roots']+=extra
  row['context']['proposed_root_merges']=[dict(root_ids=[r['id'] for r in original],name='Research collaboration',scope='Research coordination and records')]
  data,schema,_=request('personal',row)
  self.assertEqual(data['planning_units'][0]['root_ids'],sorted(r['id'] for r in original))
  references={r['root_id']:r['message_ids'] for r in data['planning_units'][0]['source_evidence']}
  self.assertEqual(set(references),{r['id'] for r in original})
  for root in original:self.assertEqual(references[root['id']],[m['message_id'] for m in root['members'][:2]])
  self.assertEqual(data['available_planning_unit_count'],3)
  self.assertNotIn('proposed_root_merges',data)
  self.assertEqual(schema['properties']['areas']['items']['properties']['unit_ids']['minItems'],1)
  value=self.reply(row);merge=value['root_merges'][0];merge.pop('root_ids');merge['unit_ids']=['u0','u1']
  merge['evidence_message_ids']=[r['members'][0]['message_id'] for r in original+[extra[0]]]
  result=validate(json.dumps(value),row)
  self.assertEqual(set(result['root_merges'][0]['root_ids']),{r['id'] for r in original+[extra[0]]})
  value['root_merges'][0]['evidence_message_ids']=value['root_merges'][0]['evidence_message_ids'][:1]
  with self.assertRaisesRegex(ValueError,'Every source'):validate(json.dumps(value),row)
 def test_unchanged_or_foreign_planning_unit_cannot_be_repeated_as_a_new_parent(self):
  row=self.candidate();value=self.reply(row);merge=value['root_merges'][0];merge.pop('root_ids')
  for ids in (['u0'],['u0','foreign'],['u0','u0']):
   merge['unit_ids']=ids
   with self.assertRaisesRegex(ValueError,'planning units'):validate(json.dumps(value),row)
 def test_catalog_proof_must_be_from_the_members_actually_supplied_in_this_request(self):
  row=self.candidate();root=row['context']['roots'][0]
  while len(root['members'])<2:root['members'].append(dict(root['members'][0],message_id='second-supplied-member'))
  root['members']+= [dict(root['members'][0],message_id='unsupplied-current-member')]
  value=self.reply(row);value['root_merges'][0]['evidence_message_ids'][0]='unsupplied-current-member'
  with self.assertRaisesRegex(ValueError,'Every source'):validate(json.dumps(value),row)
 def test_complete_disjoint_groups_are_saved_without_manual_assignment(self):
  row=self.candidate();context=row['context'];extra=deepcopy(context['roots'])
  for r in extra:
   old=r['id'];r['id']='extra-'+old
   for m in r['members']:m['message_id']='extra-'+m['message_id']
  context['roots']+=extra;value=self.reply(row)
  first=value['root_merges'][0];first['root_ids']=first['root_ids'][:2];first['evidence_message_ids']=first['evidence_message_ids'][:2]
  second=deepcopy(first);second['root_ids']=[r['id'] for r in extra];second['target_root_id']=extra[0]['id'];second['evidence_message_ids']=[r['members'][0]['message_id'] for r in extra]
  value['root_merges'].append(second)
  accepted=validate(json.dumps(value),row)
  self.assertEqual(len(accepted['root_merges']),2)
  _,schema,_=request('personal',row)
  self.assertEqual(schema['properties']['areas']['maxItems'],4)

 def test_validation_queue_drains_candidates_with_mail_turns_between_reviews(self):
  from email_agent.application.tag_pipeline import TagPipeline
  reviewer=CatalogReview(self.store,self.case.work,Mock())
  merge=Mock();merge.step.return_value=dict(status='merge_reviewed',progress=True)
  pipeline=TagPipeline(self.evidence,self.case.work,Mock(),catalog_review=reviewer,merge_review=merge)
  pipeline.review_published_catalog('personal','validation')
  result=pipeline._requested_catalog_review('personal',45,None)
  self.assertTrue(result['progress']);self.assertIsNone(self.store.pending_request('personal'))
  self.assertEqual(self.store.requests('personal')[0]['status'],'pending')
  merge.step.reset_mock()
  self.assertIsNone(pipeline._requested_catalog_review('personal',45,None));merge.step.assert_not_called()
  with self.semantic.connect() as db,db:db.execute('UPDATE tag_catalog_review_requests SET updated_at=0')
  merge.step.return_value=None;merge.store.pending.return_value=None
  self.assertIsNone(pipeline._requested_catalog_review('personal',45,None))
  self.assertEqual(self.store.requests('personal')[0]['status'],'done')

 def test_transport_failure_consumes_wire_request_but_not_semantic_retry_budget(self):
  from email_agent.application.hybrid_ai import ModelFailure
  inference=Mock();inference.options.return_value=[SimpleNamespace(free=True,provider='fixture',model='reader')]
  inference.run.side_effect=ModelFailure('network_unavailable','Read timed out')
  work=Mock();work.attempt_version.side_effect=[10,11]
  result=CatalogReview(self.store,work,inference).step('personal')
  self.assertEqual(result['requests'],1)
  with self.semantic.connect() as db,db:
   row=db.execute("SELECT attempts,due FROM tag_published_catalog_reviews WHERE account_id='personal'").fetchone()
   self.assertEqual(row['attempts'],0);self.assertGreater(row['due'],time.time()+50)
   db.execute('UPDATE tag_published_catalog_reviews SET due=0')
  self.assertIsNotNone(self.store.pending('personal'))

 def test_invalid_provider_response_still_consumes_semantic_retry(self):
  from email_agent.application.hybrid_ai import ModelFailure
  inference=Mock();inference.options.return_value=[SimpleNamespace(free=True,provider='fixture',model='reader')]
  inference.run.side_effect=ModelFailure('invalid_response','Malformed response')
  work=Mock();work.attempt_version.side_effect=[10,11]
  CatalogReview(self.store,work,inference).step('personal')
  with self.semantic.connect() as db:self.assertEqual(db.execute("SELECT attempts FROM tag_published_catalog_reviews WHERE account_id='personal'").fetchone()[0],1)

 def test_wrapped_router_failure_uses_recorded_wire_cause_not_generic_wrapper(self):
  from email_agent.application.hybrid_ai import ModelFailure
  before=self.case.work.attempt_version('personal')
  def failed_wire(*args,**kwargs):
   with self.semantic.connect() as db,db:
    db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,status,error,created_at) VALUES('personal','fixture','reader','aggregate-network','failed','network_unavailable',?)",(time.time(),))
    db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,status,error,created_at) VALUES('university','fixture','reader','aggregate-invalid','failed','malformed_output',?)",(time.time(),))
   raise ModelFailure('no_eligible_model','Authorized candidates exhausted')
  inference=Mock();inference.options.return_value=[SimpleNamespace(free=True,provider='fixture',model='reader')];inference.run.side_effect=failed_wire
  result=CatalogReview(self.store,self.case.work,inference).step('personal')
  self.assertEqual(result['requests'],1);self.assertEqual(self.store.failure_states('personal',before),('network_unavailable',))
  with self.semantic.connect() as db:self.assertEqual(db.execute("SELECT attempts FROM tag_published_catalog_reviews WHERE account_id='personal'").fetchone()[0],0)
 def test_requested_transport_failure_retains_review_and_retries_after_cooldown(self):
  from email_agent.application.hybrid_ai import ModelFailure
  from email_agent.application.tag_pipeline import TagPipeline
  def failed_wire(*args,**kwargs):
   with self.semantic.connect() as db,db:db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,status,error,created_at) VALUES('personal','fixture','reader','request-network','failed','network_unavailable',?)",(time.time(),))
   raise ModelFailure('no_eligible_model','Temporary wire failure')
  inference=Mock();model=SimpleNamespace(free=True,provider='fixture',model='reader');inference.options.return_value=[model];inference.run.side_effect=failed_wire
  work=Mock(wraps=self.case.work);work.record_organization_result=Mock() # Wire receipt binding is tested independently.
  reviewer=CatalogReview(self.store,work,inference);pipeline=TagPipeline(self.evidence,work,inference,catalog_review=reviewer)
  pipeline.review_published_catalog('personal');result=pipeline._requested_catalog_review('personal',45,None)
  self.assertTrue(result['retryable']);self.assertEqual(self.store.requests('personal')[0]['status'],'pending')
  inference.run.reset_mock();self.assertIsNone(pipeline._requested_catalog_review('personal',45,None));inference.run.assert_not_called()
  with self.semantic.connect() as db,db:
   db.execute('UPDATE tag_published_catalog_reviews SET due=0');db.execute('UPDATE tag_catalog_review_requests SET updated_at=0')
  row=self.candidate();inference.run.side_effect=None;inference.run.return_value=(SimpleNamespace(text=json.dumps(self.reply(row)),usage={'attempt_id':123}),model)
  self.assertTrue(pipeline._requested_catalog_review('personal',45,None)['progress'])
  self.assertEqual(self.store.requests('personal')[0]['status'],'done')
 def test_merge_admission_race_and_cooldown_cannot_consume_explicit_review(self):
  from email_agent.application.hybrid_ai import ModelFailure
  from email_agent.application.merge_review import MergeReview
  from email_agent.application.tag_pipeline import TagPipeline
  row=self.candidate();value=self.reply(row);self.store.reserve('personal',row['revision']);self.store.save('personal',row,value['root_merges'],value['reason'],123)
  inference=Mock();inference.options.return_value=[SimpleNamespace(free=True,provider='fixture',model='reader')];inference.run.side_effect=ModelFailure('no_eligible_model','Another account reserved the provider first')
  merge=MergeReview(MergeReviewStore(self.evidence),self.case.work,inference)
  catalog=CatalogReview(self.store,self.case.work,inference);pipeline=TagPipeline(self.evidence,self.case.work,inference,catalog_review=catalog,merge_review=merge)
  pipeline.review_published_catalog('personal','validation')
  self.assertIsNone(pipeline._requested_catalog_review('personal',45,None)) # Leave the mail turn available after a zero-wire race.
  self.assertEqual(self.store.requests('personal')[0]['status'],'pending')
  with self.semantic.connect() as db,db:db.execute('UPDATE tag_catalog_review_requests SET updated_at=0')
  inference.run.reset_mock();self.assertIsNone(pipeline._requested_catalog_review('personal',45,None));inference.run.assert_not_called()
  self.assertEqual(self.store.requests('personal')[0]['status'],'pending')

 def test_complete_catalog_may_use_worker_budget_without_exceeding_its_deadline(self):
  row=self.candidate();inference=Mock();model=SimpleNamespace(free=True,provider='fixture',model='reader')
  inference.options.return_value=[model];inference.run.return_value=(SimpleNamespace(text=json.dumps(self.reply(row)),usage={'attempt_id':123}),model)
  CatalogReview(self.store,Mock(),inference).step('personal',budget_seconds=85)
  self.assertEqual(inference.run.call_args.kwargs['budget_seconds'],75)

 def test_requested_review_waits_for_busy_eligible_model_without_losing_next_slot(self):
  from email_agent.application.tag_pipeline import TagPipeline
  inference=Mock();inference.options.side_effect=[[],[SimpleNamespace(free=True,provider='fixture',model='reader')],[]]
  reviewer=CatalogReview(self.store,self.case.work,inference)
  pipeline=TagPipeline(self.evidence,self.case.work,inference,catalog_review=reviewer)
  pipeline.review_published_catalog('personal')
  with unittest.mock.patch.object(self.evidence,'select',wraps=self.evidence.select) as select:
   self.assertEqual(pipeline.step('personal')['status'],'catalog_waiting_turn')
   select.assert_not_called()
  inference.run.assert_not_called();self.assertEqual(self.store.pending_request('personal'),'catalog')
  self.assertTrue(inference.options.call_args_list[1].kwargs['include_busy'])

 def test_invalid_complete_reply_is_rejected_then_retry_receives_specific_feedback(self):
  row=self.candidate();bad=self.reply(row);bad['root_assessments'].pop()
  inference=Mock();model=SimpleNamespace(free=True,provider='fixture',model='reader')
  inference.options.return_value=[model];inference.run.return_value=(SimpleNamespace(text=json.dumps(bad),usage={'attempt_id':123}),model)
  before=self.case.assignments();reviewer=CatalogReview(self.store,Mock(),inference)
  self.assertEqual(reviewer.step('personal')['status'],'published_catalog_waiting')
  self.assertEqual(self.case.assignments(),before)
  with self.semantic.connect() as db,db:db.execute('UPDATE tag_published_catalog_reviews SET due=0')
  retry=self.candidate();data,_,_=request('personal',retry)
  self.assertIn('Every published root',data['previous_validation_issue'])
  inference.run.return_value=(SimpleNamespace(text=json.dumps(self.reply(retry)),usage={'attempt_id':124}),model)
  self.assertTrue(reviewer.step('personal')['progress'])
  self.assertEqual(self.case.assignments(),before)

 def test_other_admitted_provider_still_classifies_mail_while_reviewer_is_busy(self):
  import test_tag_pipeline as fixture
  case=fixture.TagPipelineTests();case.setUp();self.addCleanup(case.doCleanups)
  reviewer=Mock();reviewer.pending_request.return_value='catalog'
  reviewer.step.return_value=dict(status='catalog_waiting_turn',waiting_providers=['zai'],requests=0)
  case.pipeline.catalog_review=reviewer
  result=case.step()
  self.assertEqual(result['accepted'],2)
  self.assertEqual(case.provider.analyze.call_args.args[0].provider,'mistral')
  reviewer.finish_request.assert_not_called()

 def test_invalid_disjoint_group_cannot_discard_another_grounded_proposal(self):
  row=self.candidate();value=self.reply(row);invalid=deepcopy(value['root_merges'][0]);invalid['root_ids']=['foreign-a','foreign-b'];invalid['target_root_id']='foreign-a'
  value['root_merges'].append(invalid)
  accepted=validate(json.dumps(value),row)
  self.assertEqual(len(accepted['root_merges']),1);self.assertTrue(accepted['validation_issue'])
  self.assertTrue(self.store.reserve('personal',row['revision']))
  before=self.case.assignments()
  self.assertTrue(self.store.save('personal',row,accepted['root_merges'],accepted['reason'],123,accepted['root_assessments'],accepted['validation_issue']))
  self.assertIsNotNone(MergeReviewStore(self.evidence).pending('personal'))
  self.assertEqual(self.case.assignments(),before)
 def test_root_dispositions_are_derived_from_proposals_and_pending_approval(self):
  row=self.candidate();value=self.reply(row)
  for r in value['root_assessments']:r.pop('decision')
  result=validate(json.dumps(value),row);self.assertTrue(all(r['decision']=='merge' for r in result['root_assessments']))
  row['context']['pending_root_merges']=[value['root_merges'][0]['root_ids']];value['root_merges']=[]
  result=validate(json.dumps(value),row);self.assertTrue(all(r['decision']=='awaiting_approval' for r in result['root_assessments']))

 def test_duplicate_root_assessment_still_rejects_incomplete_coverage(self):
  row=self.candidate();value=self.reply(row);value['root_assessments'][1]=deepcopy(value['root_assessments'][0])
  with self.assertRaisesRegex(ValueError,'exactly once'):validate(json.dumps(value),row)

 def test_request_local_root_ids_round_trip_without_reassigning_any_mail(self):
  inference=Mock();model=SimpleNamespace(free=True,provider='fixture',model='reader');inference.options.return_value=[model]
  def answer(account,key,ids,system,data,schema,*args,**kwargs):
   self.assertEqual([r['id'] for r in data['roots']],['r0','r1'])
   self.assertEqual(schema['properties']['areas']['items']['properties']['unit_ids']['items']['enum'],['u0','u1'])
   reply=dict(root_merges=[dict(root_ids=['r0','r1'],target_root_id='r0',name='Collaborative research',scope='Research collaboration and communication across projects and purposes',reason='Natural branches of the same research area',evidence_message_ids=[r['members'][0]['message_id'] for r in data['roots']])],root_assessments=[dict(root_id=r['id'],reason='A branch of the same research area') for r in data['roots']],reason='A shared substantive research area')
   return SimpleNamespace(text=json.dumps(reply),usage={'attempt_id':123}),model
  inference.run.side_effect=answer;before=self.case.assignments()
  self.assertTrue(CatalogReview(self.store,Mock(),inference).step('personal')['progress'])
  proposal=MergeReviewStore(self.evidence).pending('personal')
  self.assertEqual(set(proposal['plan']['merge_roots']),set(self.case.roots));self.assertEqual(self.case.assignments(),before)

 def test_supported_draft_is_not_starved_by_recurring_published_root_reviews(self):
  from dataclasses import replace
  from email_agent.infrastructure.database.root_consolidation_store import enrich
  fresh=self.case.fixture.base.base
  ids=['draft-review-'+str(i) for i in range(3)]
  for id in ids:
   fresh.add(id,'Synthetic supported draft')
   fresh.messages.record_search_content('personal',id,'The project requires a current collaborative decision and document review.',complete=True)
  rows=list(self.semantic.message_rows('personal',ids).values())
  self.evidence.save('personal',rows,[replace(self.case.fixture.analysis(r),new_root=dict(name='Research assistance',scope='Recurring assistance and communications in research projects')) for r in rows],'fixture','reader')
  context=self.evidence.context('personal');draft=next(r for r in context['roots'] if r['state']=='collecting')
  with self.semantic.connect() as db,db:
   for i,root in enumerate(r for r in context['roots'] if r['state']=='published'):
    db.execute("INSERT OR REPLACE INTO tag_root_scope_checks(account_id,review_id,root_id,definition,broad,reason,attempt_id) VALUES(?,?,?,'old',0,'Changed peer scope',?)",('personal',self.semantic.rebuild('personal'),root['id'],100+i))
   refreshed=enrich(db,'personal',context)
  targets=[r for r in refreshed['roots'] if r['review_required']]
  self.assertIn(draft['id'],[r['id'] for r in targets]);self.assertEqual(len(targets),2)
