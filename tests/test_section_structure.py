"""Broad definitions can entail mail while being invalid navigation."""
import json,unittest
from copy import deepcopy
from unittest.mock import Mock,patch
import test_section_reuse_coverage as fixture
from email_agent.application.section_structure import SectionStructureReview,SYSTEM,CHECKS,valid
from email_agent.application.semantic_fit import SemanticFitService,scope_hash,scope_contract,FitPending
from email_agent.application.hybrid_ai import InferenceResult
from email_agent.application.section_planning import CollectionSectionPlanner
from email_agent.domain.navigation import ancestry

class SectionStructureTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.SectionReuseCoverageTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.store=self.case.store;self.work=self.case.case.work;self.model=self.case.model
  self.work.semantic_scope_qualified=Mock(return_value=True);self.work.semantic_fit_qualified=Mock(return_value=True)
  self.rows=self.store.snapshot('personal');self.catalog=self.store.model_catalog('personal',include_observed=False)
  self.node=dict(name=self.case.child['name'],purpose=self.case.child['purpose'])
  self.inference=Mock();self.inference.options.return_value=[self.model];self.calls=[]
  self.verdict={k:True for k in CHECKS}
  def response(account,key,ids,system,data,schema,*args,**kwargs):
   self.calls.append(data)
   value=dict(self.verdict,basis='purpose',purposes=[dict(label='One concrete current purpose',members=data['selected_members'])],relationships=[],reason='Fixture collection-level judgment',evidence=['m0:excerpt:0']) if system==SYSTEM else dict(groups=[],parent_name=None,rename_reason=None)
   return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=response
  self.review=SectionStructureReview(self.work,self.store,self.inference)
  self.blind_facts=None
  def facts(service,account,data,rows,*args):
   self.assertNotIn('proposed_group',data)
   return deepcopy(self.blind_facts) if self.blind_facts else dict(purposes=[dict(label='One concrete current purpose',members=data['selected_members'])],relationships=[])
  patcher=patch.object(SectionStructureReview,'observe',facts);patcher.start();self.addCleanup(patcher.stop)

 def novel_response(self,account,key,ids,system,data,schema,*args,**kwargs):
  if system==SYSTEM:
   value=dict(self.verdict,basis='purpose',purposes=[dict(label='One concrete current purpose',members=data['selected_members'])],relationships=[],reason='Fixture independent structure verdict',evidence=['m0:excerpt:0'])
  else:
   self.calls.append(data)
   value=dict(parent_name=None,rename_reason=None,groups=[dict(target_id=None,name='One concrete current purpose',scope='Fixture recurring purpose',reason='Independently repeated purpose',compared_ids=[c['id'] for c in self.catalog if c.get('parent_id')==self.case.parent],members=[dict(id=m['id'],source_id=m['id']+':excerpt:0') for m in data['messages']])])
  self.calls.append(data)
  return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model

 def novel_fit(self,account,pairs,*args):
  for row,node in pairs:self.store.save_scope_audit(account,node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level=node.get('kind','section'),reason='Fixture independently coherent scope'))
  return {(r['message_id'],scope_hash(n)):self.case.proof(r,n,'not_fit' if n.get('id')==self.case.child['id'] else 'fit') for r,n in pairs}

 def run_review(self):return self.review.review('personal',self.case.parent,self.node,self.rows,self.rows,self.catalog)
 def test_bad_new_grouping_cannot_publish_after_existing_sections_do_not_fit(self):
  self.store.enable_relationship_layout('personal');self.verdict['grouping_order']=False
  self.inference.run.side_effect=self.novel_response
  with patch.object(SemanticFitService,'verify',self.novel_fit):
   result=CollectionSectionPlanner(self.work,self.case.case.engine,self.inference).step('personal','mistral')
  self.assertEqual(result['applied'],0)
  self.assertTrue(all(r['decision']['category_id']==self.case.parent for r in self.store.snapshot('personal')))
  self.assertTrue(any('proposed_group' in d for d in self.calls))
  self.assertTrue(any('parent' in d and 'observed_current_facts' in d and 'allowed_new_names' in d for d in self.calls))
 def test_structure_review_explicitly_distinguishes_parent_from_final_level(self):
  self.run_review()
  self.assertEqual(self.calls[-1]['proposed_depth'],2)
  self.assertFalse(self.calls[-1]['final_level'])
  self.review.review('personal',self.case.child['id'],self.node,self.rows,self.rows,self.catalog)
  self.assertEqual(self.calls[-1]['proposed_depth'],3)
  self.assertTrue(self.calls[-1]['final_level'])

 def test_multistage_leaf_and_wrong_named_relationship_are_independent_vetoes(self):
  for check in ('member_restrictions','parent_boundary'):
   with self.subTest(check=check):
    self.node['purpose']=self.case.child['purpose']+' '+check
    self.verdict={k:k!=check for k in CHECKS}
    proof=self.run_review()
    self.assertFalse(valid(proof,self.node,ancestry(self.case.parent,self.catalog),self.rows))
 def test_terminal_precision_veto_applies_only_at_terminal_depth(self):
  self.verdict['precise_final_level']=False
  proof=self.run_review()
  self.assertFalse(proof['precise_final_level'])
  self.assertTrue(valid(proof,self.node,ancestry(self.case.parent,self.catalog),self.rows))
  proof=self.review.review('personal',self.case.child['id'],self.node,self.rows,self.rows,self.catalog)
  self.assertFalse(valid(proof,self.node,ancestry(self.case.child['id'],self.catalog),self.rows))

 def test_accepted_proof_is_bound_to_scope_parent_and_every_selected_body(self):
  proof=self.run_review();path=ancestry(self.case.parent,self.catalog)
  self.assertTrue(valid(proof,self.node,path,self.rows))
  self.assertFalse(valid(proof,dict(self.node,purpose='Different definition'),path,self.rows))
  changed=deepcopy(self.rows);changed[0]['body']+='changed'
  self.assertFalse(valid(proof,self.node,path,changed))
  self.assertFalse(valid(proof,self.node,[],self.rows))
  self.run_review();self.assertEqual(self.inference.run.call_count,1)
 def test_malformed_or_invented_evidence_waits_without_permission_to_publish(self):
  self.inference.run.side_effect=None;self.inference.run.return_value=(InferenceResult(json.dumps(dict(self.verdict,reason='Invalid evidence',evidence=['invented'])),self.model.provider,self.model.model,{},.01),self.model)
  with self.assertRaises(FitPending):self.run_review()
 def test_collection_structure_accepts_sixteen_distinct_supplied_current_body_references(self):
  from email_agent.application.semantic_mail import public_summary
  from email_agent.application.evidence_references import spans
  for row in self.rows:row['body']='Current independently observed purpose. '*30
  handles=[id for i,row in enumerate(self.rows) for id,f,text in spans(public_summary(row,'m'+str(i),'full')) if f=='excerpt' and text.strip()][:16]
  self.assertEqual(len(handles),16)
  original=self.inference.run.side_effect
  def respond(*args,**kwargs):
   result,model=original(*args,**kwargs);value=json.loads(result.text);value['evidence']=handles
   return InferenceResult(json.dumps(value),model.provider,model.model,{},.01),model
  self.inference.run.side_effect=respond
  proof=self.run_review()
  self.assertTrue(valid(proof,self.node,ancestry(self.case.parent,self.catalog),self.rows))
  self.assertEqual(proof['evidence'],handles)

 def test_structure_reference_duplicates_still_fail_closed(self):
  original=self.inference.run.side_effect
  def respond(*args,**kwargs):
   result,model=original(*args,**kwargs);value=json.loads(result.text);value['evidence']=['m0:excerpt:0']*2
   return InferenceResult(json.dumps(value),model.provider,model.model,{},.01),model
  self.inference.run.side_effect=respond
  with self.assertRaises(FitPending):self.run_review()

 def test_unqualified_capacity_never_falls_back_to_generator_authority(self):
  self.work.semantic_scope_qualified.return_value=False
  with self.assertRaises(FitPending):self.run_review()
  self.inference.run.assert_not_called()

 def test_publication_rejects_missing_or_stale_structure_proof(self):
  from email_agent.application.local_organization_agent import LocalOrganizationAgent
  self.store.enable_relationship_layout('personal')
  self.inference.run.side_effect=self.novel_response
  with patch.object(SemanticFitService,'verify',self.novel_fit),patch.object(LocalOrganizationAgent,'step',return_value=dict(applied=0)):
   result=CollectionSectionPlanner(self.work,self.case.case.engine,self.inference).step('personal','mistral')
  self.assertTrue(result['plans'])
  plan=next(p['payload'] for p in self.store.proposals('personal') if p['id']==result['plans'][0])
  agent=LocalOrganizationAgent(self.case.case.engine,self.store)
  self.assertTrue(agent._supported('personal',plan))
  changed=deepcopy(plan);changed['section_analysis']['structure_proof']=None
  self.assertFalse(agent._supported('personal',changed))
  changed=deepcopy(plan);changed['section_analysis']['structure_proof']['context']='stale'
  self.assertFalse(agent._supported('personal',changed))

 def test_repeated_relationship_is_discoverable_even_when_current_purpose_is_the_same(self):
  self.store.enable_relationship_layout('personal')
  label='An independently observed relationship'
  self.blind_facts=dict(purposes=[dict(label='One concrete current purpose',members=['m0','m1','m2','m3'])],relationships=[dict(label=label,members=['m0','m1','m2','m3'])],unknown=[])
  def response(account,key,ids,system,data,schema,*args,**kwargs):
   if system==SYSTEM:
    value=dict({k:True for k in CHECKS},basis='relationship',purposes=self.blind_facts['purposes'],relationships=self.blind_facts['relationships'],reason='Repeated relationship is useful within the approved area',evidence=['m0:excerpt:0'])
   else:
    self.assertEqual(data['allowed_new_names'],[label])
    self.assertEqual(data['required_new_basis'],'relationship')
    value=dict(parent_name=None,rename_reason=None,groups=[dict(target_id=None,name=label,scope='AI inferred recurring relationship',reason='Several independent messages establish this recurring matter',compared_ids=[self.case.child['id']],members=[dict(id=m['id'],source_id=m['id']+':excerpt:0') for m in data['messages']])])
   return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=response
  with patch.object(SemanticFitService,'verify',self.novel_fit):
   result=CollectionSectionPlanner(self.work,self.case.case.engine,self.inference).step('personal','mistral')
  self.assertEqual(result['applied'],1)
  self.assertTrue(any(c['name']==label and c.get('parent_id')==self.case.parent for c in self.store.model_catalog('personal',include_observed=False)))
  published=next(c for c in self.store.model_catalog('personal',include_observed=False) if c['name']==label)
  self.assertEqual(published['purpose'],'AI inferred recurring relationship')
  self.assertEqual(published['parent_id'],self.case.parent)

 def test_new_stage_membership_veto_reaches_observer_without_manual_assignment(self):
  self.store.enable_relationship_layout('personal')
  def response(account,key,ids,system,data,schema,*args,**kwargs):
   self.assertIn('observed_current_facts',data)
   self.assertEqual(data['required_new_basis'],'one_concrete_current_purpose')
   self.assertIn('One concrete current purpose',data['allowed_new_names'])
   group=dict(target_id=None,name='One concrete current purpose',scope='Candidate scope',reason='Three independent members',compared_ids=[c['id'] for c in self.catalog if c.get('parent_id')==self.case.parent],members=[dict(id=m['id'],source_id=m['id']+':excerpt:0') for m in data['messages']])
   return InferenceResult(json.dumps(dict(groups=[group],parent_name=None,rename_reason=None)),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=response
  def fit(service,account,pairs,*args):return {(r['message_id'],scope_hash(n)):self.case.proof(r,n,'not_fit') for r,n in pairs}
  before=[r['decision'] for r in self.store.snapshot('personal')]
  with patch.object(SemanticFitService,'verify',fit):
   result=CollectionSectionPlanner(self.work,self.case.case.engine,self.inference).step('personal','mistral')
  self.assertEqual(result['applied'],0)
  root=next(c for c in self.catalog if c['id']==self.case.parent)
  for row in self.rows:
   raw=self.store.cache(self.review.action_feedback_key('personal',root['purpose'],row))
   self.assertIsNotNone(raw)
   self.assertEqual(json.loads(raw)[0]['rejected_action'],'One concrete current purpose')
  self.assertEqual(before,[r['decision'] for r in self.store.snapshot('personal')])
  import time
  with self.store.connect() as db:
   due=[r[0] for r in db.execute("SELECT due FROM section_plan_checks WHERE account_id='personal'")]
  self.assertTrue(due and 0<min(due)-time.time()<=31 and max(due)-time.time()<=31)

 def test_positive_opinion_cannot_override_relationship_and_stage_witnesses(self):
  self.blind_facts=dict(purposes=[dict(label='State alpha',members=['m0','m1']),dict(label='State beta',members=['m2','m3'])],relationships=[])
  def response(account,key,ids,system,data,schema,*args,**kwargs):
   members=data['selected_members']
   value=dict({k:True for k in CHECKS},basis='purpose',purposes=[dict(label='Current state alpha',members=members[:2]),dict(label='Current state beta',members=members[2:])],relationships=[],reason='Model mistakenly says all states belong in general updates',evidence=['m0:excerpt:0'])
   return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=response
  proof=self.run_review()
  self.assertFalse(proof['grouping_order'])
  proof['grouping_order']=True  # Publication still recomputes the structural consequence.
  self.assertFalse(valid(proof,self.node,ancestry(self.case.parent,self.catalog),self.rows))
 def test_final_level_cannot_mix_witnessed_stages_even_with_all_positive_checks(self):
  self.blind_facts=dict(purposes=[dict(label='State alpha',members=['m0','m1']),dict(label='State beta',members=['m2','m3'])],relationships=[])
  parent=self.case.child['id']
  def response(account,key,ids,system,data,schema,*args,**kwargs):
   members=data['selected_members'];v=dict({k:True for k in CHECKS},basis='purpose',purposes=[dict(label='State one',members=members[:2]),dict(label='State two',members=members[2:])],relationships=[],reason='Mistaken positive opinion',evidence=['m0:excerpt:0'])
   return InferenceResult(json.dumps(v),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=response
  proof=self.review.review('personal',parent,self.node,self.rows,self.rows,self.catalog)
  self.assertFalse(proof['precise_final_level'])

 def test_relationship_basis_needs_a_common_repeated_relationship_witness(self):
  def response(account,key,ids,system,data,schema,*args,**kwargs):
   members=data['selected_members'];v=dict({k:True for k in CHECKS},basis='relationship',purposes=[dict(label='One current purpose',members=members)],relationships=[],reason='Unsubstantiated relationship basis',evidence=['m0:excerpt:0'])
   return InferenceResult(json.dumps(v),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=response
  proof=self.run_review()
  self.assertFalse(valid(proof,self.node,ancestry(self.case.parent,self.catalog),self.rows))


class BlindCurrentFactTests(unittest.TestCase):
 def setUp(self):
  from email_agent.application.semantic_mail import public_summary
  from email_agent.application.evidence_references import spans
  self.case=fixture.SectionReuseCoverageTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.store=self.case.store;self.work=self.case.case.work;self.model=self.case.model
  self.work.semantic_fit_qualified=Mock(return_value=True);self.work.semantic_scope_qualified=Mock(return_value=True)
  self.rows=self.store.snapshot('personal');self.catalog=self.store.model_catalog('personal',include_observed=False)
  summaries=[public_summary(r,'m'+str(i),'full') for i,r in enumerate(self.rows)]
  self.sources={id:text for s in summaries for id,f,text in spans(s) if f=='excerpt' and text.strip()}
  self.data=dict(messages=summaries,selected_members=[s['id'] for s in summaries],root_boundary='Approved fixture area')
  self.inference=Mock();self.inference.options.return_value=[self.model];self.bad_quote=False;self.upper_quote=False;self.cross_quote=False
  def respond(account,key,ids,system,data,schema,*args,**kwargs):
   from email_agent.application.section_structure import OBSERVE_SYSTEM
   if system==OBSERVE_SYSTEM:
    self.assertNotIn('proposed_group',data);items=[]
    for i,alias in enumerate(data['selected_members']):
     source=next(k for k in self.sources if k.startswith(alias+':excerpt:'))
     candidates=[k for k in self.sources if k.startswith(alias+':excerpt:')]
     cross=self.sources[candidates[0]][-20:]+' '+self.sources[candidates[1]][:20] if self.cross_quote else None
     if self.cross_quote:source=candidates[1]
     items.append(dict(id=alias,current_action='Concrete state alpha' if i<2 else 'Concrete state beta',relationship='Established Atlas relationship',assertion='Invented words absent from source' if self.bad_quote else (cross if self.cross_quote else self.sources[source].strip()[:40].upper() if self.upper_quote else self.sources[source].strip()[:40]),evidence=source))
    value=dict(observations=items)
   else:value=dict({k:True for k in CHECKS},basis='purpose',purposes=[dict(label='Generic updates',members=data['selected_members'])],relationships=[],reason='Candidate reviewer tries to collapse the distinct observed states',evidence=['m0:excerpt:0'])
   return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=respond;self.review=SectionStructureReview(self.work,self.store,self.inference)
 def test_current_message_facts_survive_cohort_reordering_without_reanalysis(self):
  from email_agent.application.semantic_mail import public_summary
  root=next(c for c in self.catalog if c['id']==self.case.parent)
  data=dict(self.data,root_id=root['id'],root_boundary=root['purpose'])
  first=self.review.observe('personal',data,self.rows)
  rows=list(reversed(self.rows));summaries=[public_summary(r,'m'+str(i),'full') for i,r in enumerate(rows)]
  changed=dict(data,messages=summaries)
  second=self.review.observe('personal',changed,rows)
  self.assertEqual(self.inference.run.call_count,1)
  first_actions={self.rows[int(o['id'][1:])]['message_id']:o['current_action'] for o in first['observations']}
  self.assertEqual({rows[int(o['id'][1:])]['message_id']:o['current_action'] for o in second['observations']},first_actions)
  self.assertEqual(len(second['observations']),len(rows))

 def test_saved_message_facts_cannot_ignore_changed_body_or_rejected_current_action(self):
  root=next(c for c in self.catalog if c['id']==self.case.parent)
  data=dict(self.data,root_id=root['id'],root_boundary=root['purpose'])
  self.review.observe('personal',data,self.rows)
  saved=self.store.current_section_observations('personal',root['id'],root['purpose'],self.rows,'wrong-contract')
  self.assertEqual(saved,[])
  from email_agent.application.section_structure import observation_contract
  changed=[dict(r) for r in self.rows];changed[0]['body']+=' Changed body'
  self.assertEqual(len(self.store.current_section_observations('personal',root['id'],root['purpose'],changed,observation_contract())),len(self.rows)-1)
  self.review.reject_action('personal',root['purpose'],self.rows[0],'Concrete state alpha','Current state was rejected by independent membership validation')
  self.review.observe('personal',data,self.rows)
  self.assertEqual(self.inference.run.call_count,2)

 def test_large_cohort_joins_relationship_evidence_across_cached_bounded_chunks(self):
  from email_agent.application.semantic_mail import public_summary
  from email_agent.application.evidence_references import spans
  original=deepcopy(self.rows)
  self.rows=[dict(deepcopy(original[i%len(original)]),message_id='cohort-'+str(i),body=original[i%len(original)]['body']+' Independent cohort evidence '+str(i)) for i in range(12)]
  summaries=[public_summary(r,'m'+str(i),'full') for i,r in enumerate(self.rows)]
  self.data=dict(messages=summaries,selected_members=[m['id'] for m in summaries],root_boundary='Approved fixture area')
  calls=[]
  def respond(account,key,ids,system,data,schema,*args,**kwargs):
   calls.append(data);self.assertLessEqual(len(ids),4)
   observations=[]
   for i,message in enumerate(data['messages']):
    index=int(ids[i].split('-')[-1]);row=self.rows[index];summary=public_summary(row,message['id'],'full')
    source,text=next((id,text) for id,f,text in spans(summary) if f=='excerpt' and text.strip())
    observations.append(dict(id=message['id'],current_action='An evidenced current obligation',relationship='Observed project' if index in (0,1,8) else None,assertion=text.strip()[:40],evidence=source))
   return InferenceResult(json.dumps(dict(observations=observations)),self.model.provider,self.model.model,{},.01),self.model
  self.inference.run.side_effect=respond
  facts=self.review.observe('personal',self.data,self.rows)
  self.assertEqual(facts['relationships'],[dict(label='Observed project',members=['m0','m1','m8'])])
  self.assertEqual(sum(len(g['members']) for g in facts['purposes']),12)
  self.assertIn('Observed project',calls[1]['already_observed_relationships'])
  self.assertTrue(all(h.startswith('m8:') for h in facts['source_coverage']['m8']))
  self.assertEqual(facts,self.review.observe('personal',self.data,self.rows))
  self.assertEqual(len(calls),3)

 def test_blind_observation_is_grounded_cached_and_preserves_different_states(self):
  facts=self.review.observe('personal',self.data,self.rows)
  self.assertEqual(len(facts['purposes']),2);self.assertEqual(len(facts['relationships']),1)
  self.assertEqual(facts,self.review.observe('personal',self.data,self.rows));self.assertEqual(self.inference.run.call_count,1)
 def test_candidate_opinion_cannot_collapse_blind_current_state_facts(self):
  node=dict(name='Generic fixture updates',purpose='All updates across distinct states')
  proof=self.review.review('personal',self.case.parent,node,self.rows,self.rows,self.catalog)
  self.assertEqual(len(proof['purposes']),2)
  self.assertFalse(valid(proof,node,ancestry(self.case.parent,self.catalog),self.rows))
 def test_invented_atomic_fact_quote_cannot_support_a_group(self):
  self.bad_quote=True
  with self.assertRaises(FitPending):self.review.observe('personal',self.data,self.rows)

 def test_rejected_action_reopens_cached_observation_and_is_shared_with_later_review(self):
  before=[r['decision'] for r in self.store.snapshot('personal')]
  first=self.review.observe('personal',self.data,self.rows)
  self.review.reject_action('personal',self.data['root_boundary'],self.rows[0],'Concrete state alpha','Current body establishes a different operational state')
  second=self.review.observe('personal',self.data,self.rows)
  self.assertNotEqual(first['observation_key'],second['observation_key'])
  request=self.inference.run.call_args.args[4]
  self.assertEqual(request['prior_verifier_feedback'],[dict(id='m0',rejected_action='Concrete state alpha',reason='Current body establishes a different operational state')])
  self.assertNotIn('proposed_group',request)
  self.assertEqual(second,self.review.observe('personal',self.data,self.rows))
  self.assertEqual(self.inference.run.call_count,2)
  self.assertEqual(before,[r['decision'] for r in self.store.snapshot('personal')])

 def test_action_feedback_is_bounded_idempotent_and_body_and_boundary_specific(self):
  row=self.rows[0]
  for i in range(5):self.review.reject_action('personal',self.data['root_boundary'],row,'State '+str(i),'Independent rejection '+str(i))
  self.assertFalse(self.review.reject_action('personal',self.data['root_boundary'],row,'State 4','Independent rejection 4'))
  key=self.review.action_feedback_key('personal',self.data['root_boundary'],row)
  self.assertEqual(len(json.loads(self.store.cache(key))),3)
  self.review.observe('personal',self.data,self.rows)
  self.assertEqual(len(self.inference.run.call_args.args[4]['prior_verifier_feedback']),3)
  changed=dict(row,body=row['body']+' Changed evidence')
  self.assertNotEqual(key,self.review.action_feedback_key('personal',self.data['root_boundary'],changed))
  self.assertIsNone(self.store.cache(self.review.action_feedback_key('personal','Another boundary',row)))
  self.assertIsNone(self.store.cache(self.review.action_feedback_key('university',self.data['root_boundary'],row)))
  changed_review=deepcopy(row);changed_review['semantic']['rebuild_id']='A new explicit fresh review'
  self.assertNotEqual(key,self.review.action_feedback_key('personal',self.data['root_boundary'],changed_review))

 def test_malformed_feedback_cannot_replace_grounded_facts_or_bypass_quote_validation(self):
  key=self.review.action_feedback_key('personal',self.data['root_boundary'],self.rows[0])
  self.store.cache(key,'{corrupt metadata')
  self.bad_quote=True
  with self.assertRaises(FitPending):self.review.observe('personal',self.data,self.rows)
  self.assertNotIn('prior_verifier_feedback',self.inference.run.call_args.args[4])

 def test_one_wrong_quote_cannot_block_other_grounded_members_or_support_a_group(self):
  original=self.inference.run.side_effect
  def response(*args,**kwargs):
   result,model=original(*args,**kwargs);value=json.loads(result.text)
   value['observations'][0]['assertion']='Invented words absent from body'
   return InferenceResult(json.dumps(value),model.provider,model.model,{},.01),model
  self.inference.run.side_effect=response
  facts=self.review.observe('personal',self.data,self.rows)
  self.assertEqual(facts['unknown'],['m0'])
  self.assertNotIn('m0',facts['source_coverage'])
  self.assertTrue(all('m0' not in g['members'] for g in facts['purposes']+facts['relationships']))
  self.assertEqual(sum(len(g['members']) for g in facts['purposes']),len(self.rows)-1)
  self.assertEqual(facts,self.review.observe('personal',self.data,self.rows))
  self.assertEqual(self.inference.run.call_count,1)

 def test_literal_quote_cited_to_wrong_existing_span_remains_unknown(self):
  from email_agent.application.semantic_mail import public_summary
  from email_agent.application.evidence_references import spans
  for row in self.rows:row['body']='Distinct first current statement in body. '+('Context filler '*30)
  summaries=[public_summary(r,'m'+str(i),'full') for i,r in enumerate(self.rows)]
  self.sources={id:text for summary in summaries for id,f,text in spans(summary) if f=='excerpt' and text.strip()}
  self.data['messages']=summaries
  original=self.inference.run.side_effect
  def response(*args,**kwargs):
   result,model=original(*args,**kwargs);value=json.loads(result.text)
   value['observations'][0]['evidence']='m0:excerpt:1'
   return InferenceResult(json.dumps(value),model.provider,model.model,{},.01),model
  self.inference.run.side_effect=response
  facts=self.review.observe('personal',self.data,self.rows)
  self.assertEqual(facts['unknown'],['m0'])
  self.assertNotIn('m0',facts['source_coverage'])
  self.assertEqual(sum(len(g['members']) for g in facts['purposes']),len(self.rows)-1)

 def test_existing_presentation_normalization_preserves_grounded_fact_quotes(self):
  self.upper_quote=True
  facts=self.review.observe('personal',self.data,self.rows)
  self.assertEqual(len(facts['purposes']),2)

 def test_full_collection_can_require_relationship_before_one_selected_stage(self):
  node=dict(name='One selected stage',purpose='One concrete current stage')
  proof=self.review.review('personal',self.case.parent,node,self.rows[:2],self.rows,self.catalog)
  self.assertEqual(len(proof['purposes']),1)
  self.assertTrue(proof['relationship_first_required'])
  self.assertFalse(valid(proof,node,ancestry(self.case.parent,self.catalog),self.rows[:2]))

 def test_literal_current_quote_can_cross_adjacent_body_paragraphs(self):
  from email_agent.application.semantic_mail import public_summary
  from email_agent.application.evidence_references import spans
  for row in self.rows:row['body']='Context information '*10+'First current paragraph.\n\nSecond current paragraph.'
  summaries=[public_summary(r,'m'+str(i),'full') for i,r in enumerate(self.rows)]
  self.sources={id:text for summary in summaries for id,f,text in spans(summary) if f=='excerpt' and text.strip()}
  self.data['messages']=summaries;self.cross_quote=True
  facts=self.review.observe('personal',self.data,self.rows)
  self.assertTrue(all(len(sources)==2 for sources in facts['source_coverage'].values()))

 def test_inserted_space_in_a_split_word_is_not_a_literal_current_fact(self):
  from email_agent.application.semantic_mail import public_summary
  from email_agent.application.evidence_references import spans
  for row in self.rows:row['body']='A'*400
  summaries=[public_summary(r,'m'+str(i),'full') for i,r in enumerate(self.rows)]
  self.sources={id:text for summary in summaries for id,f,text in spans(summary) if f=='excerpt' and text.strip()}
  self.data['messages']=summaries;self.cross_quote=True
  with self.assertRaises(FitPending):self.review.observe('personal',self.data,self.rows)


class GroundedNameContractTests(unittest.TestCase):
 def test_one_grounded_group_can_cover_twenty_four_messages(self):
  from email_agent.application.section_planning import validate,MAX_COHORT_MESSAGES
  self.assertEqual(MAX_COHORT_MESSAGES,24)
  summaries=[dict(id='m'+str(i),excerpt='Current complete evidence') for i in range(24)]
  members=[dict(id=s['id'],source_id=s['id']+':excerpt:0') for s in summaries]
  value=dict(parent_name=None,rename_reason=None,groups=[dict(target_id=None,name='An observed group',scope='A recurring evidenced purpose',reason='Repeated independent current facts',compared_ids=[],members=members)])
  result=validate(json.dumps(value),{s['id']:{} for s in summaries},[],summaries,allowed_new_names=['An observed group'])
  self.assertEqual(len(result[0]['message_ids']),24)

 def test_unobserved_new_name_cannot_bypass_dynamic_observed_names(self):
  from email_agent.application.section_planning import validate
  raw=dict(parent_name=None,rename_reason=None,groups=[dict(target_id=None,name='Generic unsupported collection',scope='An unsupported union',reason='Fixture proposed name',compared_ids=[],members=[dict(id='m'+str(i),source_id='m'+str(i)+':excerpt:0') for i in range(3)])])
  summaries=[dict(id='m'+str(i),excerpt='Current complete evidence') for i in range(3)]
  with self.assertRaisesRegex(ValueError,'observed current facts'):
   validate(json.dumps(raw),{s['id']:{} for s in summaries},[],summaries,allowed_new_names=['An actual model-observed relationship'])

 def test_complete_inherited_scope_is_not_truncated_to_old_wire_limit(self):
  from email_agent.application.section_planning import validate
  scope='Complete approved recipient participation and records. '*6
  raw=dict(parent_name=None,rename_reason=None,groups=[dict(target_id=None,name='Observed relationship',scope=scope,reason='Complete inherited purpose',compared_ids=[],members=[dict(id='m'+str(i),source_id='m'+str(i)+':excerpt:0') for i in range(3)])])
  summaries=[dict(id='m'+str(i),excerpt='Complete current evidence') for i in range(3)]
  result=validate(json.dumps(raw),{s['id']:{} for s in summaries},[],summaries,allowed_new_names=['Observed relationship'])
  self.assertGreater(len(scope),240);self.assertEqual(result[0]['scope'],scope)
