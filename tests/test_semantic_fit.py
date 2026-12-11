"""Generic entailment authority tests. Fixture names are not production rules."""
import json,unittest
from copy import deepcopy
from unittest.mock import Mock
from email_agent.application.semantic_fit import *
from email_agent.application.hybrid_ai import InferenceResult
from email_agent.infrastructure.database.semantic_fit_store import SemanticFitStore

class FitContractTests(unittest.TestCase):
 def setUp(self):
  self.node=dict(kind="section",name="Fixture delivery",purpose="Tracking an existing purchase and its delivery")
  self.audit=dict(coherent=True,basis="recipient_purpose",goal="Track a purchase",navigation_level="section",parent_proposal=None,reason="One reusable recipient purpose")
  self.row=dict(account_id="personal",message_id="fixture",subject="Fixture",sender="fixture",body="Your purchased item has shipped. Tracking is available.",headers={},decision={},content_complete=True)
 def request(self):
  return fit_request({"m0":(self.row,self.node)},{scope_hash(self.node):self.audit})
 def response(self):
  return dict(assessments=[dict(id="m0",verdict="fit",purpose="Track the shipped purchase",checks=[
   dict(criterion_id="definition",satisfied=True,evidence=["m0:excerpt:0"])],reason="The current body establishes both facts")])
 def check(self,response):
  _,_,summaries,criteria=self.request();return validate_fit(json.dumps(response),summaries,criteria)
 def test_scope_request_is_blind_to_requested_level(self):
  a=dict(self.node,kind="root");b=dict(self.node,kind="section")
  one,schema=scope_request("personal",{"s0":a},[])
  two,_=scope_request("personal",{"s0":b},[])
  self.assertEqual(one,two)
  self.assertNotIn("kind",one["scopes"][0])
 def test_parent_candidate_does_not_change_section_membership_authority(self):
  candidate=dict(self.audit,parent_proposal=dict(name="Fixture parent",purpose="A broader fixture responsibility"))
  audit=validate_scope(json.dumps(candidate),self.node)
  self.assertTrue(usable_scope(audit,self.node))
  self.assertFalse(usable_scope(audit,dict(self.node,kind="root")))
  candidate["navigation_level"]="root"
  with self.assertRaises(ValueError):validate_scope(json.dumps(candidate),self.node)
 def test_scope_batch_requires_exact_unique_alias_coverage(self):
  nodes={"s0":self.node}
  valid={"audits":[dict(self.audit,id=a) for a in nodes]}
  self.assertEqual(set(validate_scopes(json.dumps(valid),nodes)),set(nodes))
  for values in ([], [valid["audits"][0]]*2,
                 [dict(self.audit,id="unknown")]):
   with self.assertRaises(ValueError):validate_scopes(json.dumps({"audits":values}),nodes)
 def test_mixed_inbox_context_cannot_change_definition_review(self):
  first,_=scope_request("personal",{"s0":self.node},[dict(subject="Unrelated fixture")])
  second,_=scope_request("personal",{"s0":self.node},[])
  self.assertEqual(first,second)
  self.assertNotIn("account_context",first)
 def test_scope_reviews_cannot_compare_or_reject_a_definition_as_a_duplicate(self):
  with self.assertRaisesRegex(ValueError,"exactly one"):
   scope_request("personal",{"s0":self.node,"s1":dict(self.node,name="Synonym")},[])
 def test_parent_candidate_must_pass_independent_scope_and_body_verification(self):
  node=dict(kind="root",name="Fixture narrow",purpose="One fixture activity")
  parent=dict(name="Fixture responsibility",purpose="Several related fixture activities")
  frame=dict(attributes=dict(category_name=node["name"],category_scope=node["purpose"]))
  service=SemanticFitService(Mock(),Mock(),Mock())
  service.store.proposals.return_value=[]
  service.scope=Mock(return_value=dict(parent_proposal=parent,provider="fixture",model="fixture"))
  def reject(account,pairs,*args):
   proposed=pairs[0][1]
   self.assertEqual(proposed["name"],parent["name"])
   return {(self.row["message_id"],scope_hash(proposed)):dict(verdict="not_fit",reason="No defining evidence")}
  service.verify=Mock(side_effect=reject)
  with self.assertRaises(FitRejected):service.primary("personal",self.row,frame,[])
  self.assertNotIn("semantic_fit",frame)
  service.scope.assert_called_once()
 def test_existing_approved_root_never_uses_parent_synthesis(self):
  root=dict(id="approved",kind="root",name="Fixture approved",purpose="Approved responsibility")
  frame=dict(suggested_category_id="approved",attributes={})
  service=SemanticFitService(Mock(),Mock(),Mock());service.scope=Mock()
  service.verify=Mock(return_value={(self.row["message_id"],scope_hash(root)):dict(verdict="fit")})
  service.primary("personal",self.row,frame,[root])
  service.scope.assert_not_called()
 def test_scope_predicate_cannot_be_rewritten_by_auditor(self):
  data,_,_,criteria=self.request()
  self.assertEqual(criteria["m0"]["definition"]["requirement"],self.node["purpose"])
  self.assertEqual(data["messages"][0]["target_scope"]["purpose"],self.node["purpose"])
 def test_optional_diagnostic_goal_does_not_veto_a_valid_scope(self):
  audit=validate_scope(json.dumps(dict(self.audit,goal=None)),self.node)
  self.assertTrue(usable_scope(audit,self.node))
  self.assertEqual(audit["goal"],None)
  invalid=dict(self.audit,goal=None,basis="mixed_purposes")
  with self.assertRaises(ValueError):validate_scope(json.dumps(invalid),self.node)
 def test_mixed_scope_cannot_claim_coherence(self):
  bad=deepcopy(self.audit);bad["basis"]="mixed_purposes"
  with self.assertRaises(ValueError):validate_scope(json.dumps(bad),self.node)
 def test_invalid_scope_has_no_assignment_criteria(self):
  bad=dict(coherent=False,basis="mixed_purposes",goal=None,navigation_level="unclear",parent_proposal=None,reason="Several unrelated recipient purposes")
  self.assertFalse(validate_scope(json.dumps(bad),self.node)["coherent"])
  bad["criteria"]=[dict(requirement="A fabricated additional rule")]
  with self.assertRaises(ValueError):validate_scope(json.dumps(bad),self.node)
 def test_complete_entailment_passes(self):self.assertEqual(self.check(self.response())["m0"]["verdict"],"fit")
 def test_relatedness_cannot_replace_missing_fact(self):
  for missing in (False,None):
   value=self.response();value["assessments"][0]["checks"][0]["satisfied"]=missing
   with self.assertRaises(ValueError):self.check(value)
 def test_every_criterion_must_be_checked(self):
  value=self.response();value["assessments"][0]["checks"].pop()
  with self.assertRaises(ValueError):self.check(value)
 def test_current_same_message_evidence_required(self):
  for source in ("m1:excerpt:0","m0:history_context:0","invented"):
   value=self.response();value["assessments"][0]["checks"][0]["evidence"]=[source]
   with self.assertRaises(ValueError):self.check(value)
 def test_no_evidence_no_authority(self):
  value=self.response();value["assessments"][0]["checks"][0]["evidence"]=[]
  with self.assertRaises(ValueError):self.check(value)
 def test_uncertain_does_not_become_fit(self):
  value=self.response();value["assessments"][0].update(verdict="uncertain");value["assessments"][0]["checks"][0]["satisfied"]=None
  self.assertEqual(self.check(value)["m0"]["verdict"],"uncertain")
 def test_proof_bound_to_body_scope_and_contract(self):
  proof=dict(contract=contract(),verdict="fit",scope_hash=scope_hash(self.node),input_fingerprint=row_fingerprint(self.row))
  self.assertTrue(SemanticFitStore.fit_proof_valid(proof,self.row,self.node))
  self.assertFalse(SemanticFitStore.fit_proof_valid(proof,dict(self.row,body="Another message"),self.node))
  self.assertFalse(SemanticFitStore.fit_proof_valid(proof,self.row,dict(self.node,purpose="All notifications")))
  self.assertFalse(SemanticFitStore.fit_proof_valid(dict(proof,contract="old"),self.row,self.node))
 def test_incoherent_scope_never_calls_message_verifier(self):
  store=Mock();store.scope_audit.return_value=dict(contract=scope_contract(),qualified=True,coherent=False,reason="Mixed purposes")
  inference=Mock();service=SemanticFitService(Mock(),store,inference)
  result=service.verify("personal",[(self.row,self.node)])
  self.assertEqual(result[self.row["message_id"],scope_hash(self.node)]["verdict"],"not_fit");inference.run.assert_not_called()
 def test_separate_verification_prefers_different_available_model(self):
  a=Mock(provider="a",model="first");b=Mock(provider="b",model="second")
  work=Mock();work.candidates.return_value=[a,b];work.semantic_fit_qualified.return_value=True
  inference=Mock();inference.options.return_value=[a,b]
  SemanticFitService(work,Mock(),inference)._run("personal","key",[],SCOPE_SYSTEM,{},SCOPE_SCHEMA,("en",),20,("a","first"))
  self.assertEqual(inference.run.call_args.kwargs["excluded"],[])
  self.assertEqual(inference.run.call_args.kwargs["preferred"],[("b","second")])
 def test_inline_section_rejection_retains_only_verified_root(self):
  root=dict(id="root",kind="root",name="Fixture root",purpose="A coherent fixture purpose")
  child=dict(self.node,id="child",parent_id="root")
  frame=dict(suggested_category_id="root",attributes=dict(section_id="child",section_name=child["name"]))
  service=SemanticFitService(Mock(),Mock(),Mock())
  rootproof=dict(verdict="fit",reason="Root fact present");bad=dict(verdict="not_fit",reason="Defining child fact missing")
  service.verify=Mock(return_value={(self.row["message_id"],scope_hash(root)):rootproof,(self.row["message_id"],scope_hash(child)):bad})
  service.primary("personal",self.row,frame,[root,child])
  self.assertNotIn("section_id",frame["attributes"]);self.assertEqual(frame["semantic_fit"],rootproof)
 def test_root_rejection_never_selects_an_alternative(self):
  frame=dict(suggested_category_id="fixture",attributes={});node=dict(self.node,id="fixture")
  service=SemanticFitService(Mock(),Mock(),Mock());service.verify=Mock(return_value={(self.row["message_id"],scope_hash(node)):dict(verdict="not_fit",reason="No defining fact")})
  with self.assertRaises(FitRejected):service.primary("personal",self.row,frame,[node])
  self.assertEqual(frame["suggested_category_id"],"fixture")

 def test_new_root_is_vetoed_when_existing_scope_fits(self):
  existing=dict(id="existing",kind="root",name="Existing fixture",purpose="One existing recipient purpose")
  proposed=dict(kind="root",name="Renamed fixture",purpose="An overlapping proposed recipient purpose")
  frame=dict(suggested_category_id=None,attributes=dict(category_name=proposed["name"],category_scope=proposed["purpose"]))
  service=SemanticFitService(Mock(),Mock(),Mock());service.scope=Mock(return_value={"parent_proposal":None})
  service.verify=Mock(return_value={(self.row["message_id"],scope_hash(n)):dict(verdict="fit",reason="Fits") for n in (existing,proposed)})
  with self.assertRaisesRegex(FitRejected,"existing fitting scope"):service.primary("personal",self.row,frame,[existing])
  self.assertNotIn("semantic_fit",frame)

 def verification_service(self,evaluation=False,raw=None):
  model=Mock(provider="fixture",model="verifier")
  work=Mock(evaluation_only=evaluation);work.candidates.return_value=[model];work.semantic_fit_qualified.return_value=True
  store=Mock();store.cache.return_value=None;store.verification_rejections.return_value=[]
  inference=Mock();inference.options.return_value=[model]
  inference.run.return_value=(InferenceResult(raw or json.dumps(self.response()),model.provider,model.model,{},.01),model)
  service=SemanticFitService(work,store,inference);service.scope=Mock(return_value=self.audit)
  return service,store,inference,model
 def test_evaluation_cache_cannot_be_read_as_qualified_evidence(self):
  keys=[]
  for evaluation in (True,False):
   service,store,_,_=self.verification_service(evaluation)
   service.verify("personal",[(self.row,self.node)])
   keys.append(store.cache.call_args_list[0].args[0])
  self.assertNotEqual(keys[0],keys[1])
  self.assertTrue(keys[0].startswith("message-fit-evaluation:"))
  self.assertTrue(keys[1].startswith("message-fit-qualified:"))
 def test_invalid_verifier_is_excluded_without_repeating_primary(self):
  raw=self.response();raw["assessments"][0]["checks"][0]["evidence"]=["m1:excerpt:0"]
  service,store,inference,model=self.verification_service(raw=json.dumps(raw))
  with self.assertRaises(FitPending):service.verify("personal",[(self.row,self.node)])
  store.reject_verifier.assert_called_once()
  self.assertEqual(len([c for c in store.cache.call_args_list if len(c.args)>1]),0)
  store.verification_rejections.return_value=[(model.provider,model.model)]
  with self.assertRaises(FitPending):service.verify("personal",[(self.row,self.node)])
  self.assertEqual(inference.run.call_count,1)

 def test_reason_emphasis_is_display_only_and_never_truncated(self):
  value=dict(coherent=False,basis="mixed_purposes",goal=None,navigation_level="unclear",parent_proposal=None,reason="r"*631+" **a** **b**")
  result=validate_scope(json.dumps(value),self.node)
  self.assertFalse(result["coherent"]);self.assertEqual(result["reason"],"r"*631+" a b")
  with self.assertRaises(ValueError):validate_scope(json.dumps(dict(value,reason="r"*(SCOPE_ITEM_SCHEMA["properties"]["reason"]["maxLength"]+1))),self.node)

 def test_coherence_does_not_authorize_the_wrong_navigation_level(self):
  audit=dict(self.audit,navigation_level="section")
  self.assertTrue(usable_scope(audit,self.node))
  self.assertFalse(usable_scope(audit,dict(self.node,kind="root")))

class FitPersistenceTests(unittest.TestCase):
 def setUp(self):
  import test_direct_review as fixture
  self.fixture=fixture.DirectReviewTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
  self.store=self.fixture.store
 def test_policy_blocks_old_primary_and_proposal_publication(self):
  self.fixture.step();proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
  row=self.store.message_row("personal",proposal["payload"]["assignments"][0]["message_id"])
  self.store.enable_semantic_fit("personal")
  self.assertFalse(self.store.frame_fit_verified(row,row["semantic"]))
  with self.assertRaises(ValueError):self.fixture.engine.decide("personal",proposal["id"],proposal["fingerprint"],True)
  self.assertEqual(self.store.message_row("personal",row["message_id"])["decision"]["category_id"],"other")
 def test_unknown_and_invalid_catalog_scopes_are_not_ai_targets(self):
  self.fixture.step();proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
  target=self.fixture.engine.decide("personal",proposal["id"],proposal["fingerprint"],True)["category_ids"][0]
  node=next(c for c in self.store.model_catalog("personal",include_observed=False) if c["id"]==target)
  self.store.enable_semantic_fit("personal")
  self.assertNotIn(target,{c["id"] for c in self.store.model_catalog("personal",include_observed=False)})
  self.store.save_scope_audit("personal",node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level="root",reason="One purpose"))
  self.assertIn(target,{c["id"] for c in self.store.model_catalog("personal",include_observed=False)})
  # Catalog protection does not delete approved categories or decisions.
  self.assertIn(target,{c["id"] for c in self.store.catalog("personal")})

 def test_revalidation_preserves_history_and_is_idempotent(self):
  self.fixture.step();proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
  target=self.fixture.engine.decide("personal",proposal["id"],proposal["fingerprint"],True)["category_ids"][0]
  self.store.enable_semantic_fit("personal")
  with self.store.connect() as db:
   before_messages=db.execute("SELECT count(*) FROM messages").fetchone()[0]
   before_audit=db.execute("SELECT count(*) FROM semantic_taxonomy_audit").fetchone()[0]
  result=self.store.revalidate_semantic_fit("personal");self.assertEqual(result["changed"],1)
  self.assertEqual(self.store.revalidate_semantic_fit("personal")["changed"],0)
  with self.store.connect() as db:
   self.assertEqual(db.execute("SELECT count(*) FROM messages").fetchone()[0],before_messages)
   self.assertGreaterEqual(db.execute("SELECT count(*) FROM semantic_taxonomy_audit").fetchone()[0],before_audit)
   self.assertTrue(db.execute("SELECT 1 FROM semantic_frame_history WHERE json_extract(before_json,'$.understood')=1 AND json_extract(after_json,'$.analysis_reason')='semantic_fit_revalidation_required'").fetchone())
  self.assertIn(target,{c["id"] for c in self.store.catalog("personal")})
 def test_queue_and_routing_exclude_trash_and_spam_and_recheck_before_lease(self):
  work=self.fixture.work
  rows=self.store.snapshot("personal")
  self.assertGreaterEqual(len(rows),3)
  excluded=[r["message_id"] for r in rows[:2]]
  with self.store.connect() as db,db:
   for id,label in zip(excluded,["TRASH","SPAM"]):
    db.execute("UPDATE messages SET label_ids=? WHERE account_id='personal' AND message_id=?",(json.dumps([label]),id))
  self.assertFalse(set(work.select("personal",100))&set(excluded))
  self.assertFalse(set(work.routing_items("personal","fixture",100))&set(excluded))
  self.assertFalse(work.claim_messages("personal",excluded))
  active=rows[2]["message_id"]
  self.assertIn(active,work.select("personal",100))
  with self.store.connect() as db,db:
   db.execute("UPDATE messages SET label_ids=? WHERE account_id=? AND message_id=?",(json.dumps(["TRASH"]),"personal",active))
  self.assertFalse(work.claim_messages("personal",[active]))
 def test_excluded_message_cannot_publish_an_old_saved_proposal(self):
  self.fixture.step()
  proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
  id=proposal["payload"]["assignments"][0]["message_id"]
  self.store.enable_semantic_fit("personal")
  with self.store.connect() as db,db:
   db.execute("UPDATE messages SET label_ids=? WHERE account_id=? AND message_id=?",(json.dumps(["SPAM"]),"personal",id))
  self.assertFalse(any(r["message_id"]==id for name,rows in self.store.planning_groups("personal") for r in rows))
  with self.assertRaisesRegex(ValueError,"outside the active review"):
   self.fixture.engine.decide("personal",proposal["id"],proposal["fingerprint"],True)
  self.assertEqual(self.store.message_row("personal",id)["decision"]["category_id"],"other")
 def test_revalidation_never_changes_manual_decision(self):
  self.fixture.step()
  row=next(r for r in self.store.snapshot("personal") if r.get("semantic",{}).get("understood"))
  with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id=?",(row["message_id"],))
  before=self.store.message_row("personal",row["message_id"])["decision"]
  self.store.enable_semantic_fit("personal");self.store.revalidate_semantic_fit("personal")
  self.assertEqual(self.store.message_row("personal",row["message_id"])["decision"],before)
 def test_verified_new_root_still_requires_approval_and_publishes(self):
  self.store.enable_semantic_fit("personal")
  def verify(account,row,frame,catalog,*args):
   attrs=frame["attributes"];node=dict(kind="root",name=attrs["category_name"],purpose=attrs["category_scope"])
   self.store.save_scope_audit(account,node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level="root",reason="Fixture coherence"))
   frame["semantic_fit"]=dict(contract=contract(),scope_hash=scope_hash(node),verdict="fit",input_fingerprint=row_fingerprint(row))
  self.fixture.agent.semantic_fit.primary=Mock(side_effect=verify)
  self.assertEqual(self.fixture.step()["status"],"awaiting_category_approval")
  proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
  result=self.fixture.engine.decide("personal",proposal["id"],proposal["fingerprint"],True)
  self.assertEqual(result["affected"],1)
  row=self.store.message_row("personal",proposal["payload"]["assignments"][0]["message_id"])
  self.assertTrue(self.store.frame_fit_verified(row,row["semantic"]))

 def test_evaluation_only_scope_audits_never_enable_production_targets(self):
  self.fixture.step();proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
  target=self.fixture.engine.decide("personal",proposal["id"],proposal["fingerprint"],True)["category_ids"][0]
  node=next(c for c in self.store.model_catalog("personal",include_observed=False) if c["id"]==target)
  self.store.enable_semantic_fit("personal")
  self.store.save_scope_audit("personal",node,dict(contract=scope_contract(),qualified=False,coherent=True,navigation_level="root",reason="Unqualified evaluation result"))
  self.assertNotIn(target,{c["id"] for c in self.store.model_catalog("personal",include_observed=False)})

 def test_collection_only_publishes_members_that_pass_independent_fit(self):
  from unittest.mock import patch
  from test_organic_taxonomy import OrganicTaxonomyTests
  from email_agent.application.section_planning import CollectionSectionPlanner
  case=OrganicTaxonomyTests();case.setUp();self.addCleanup(case.doCleanups)
  parent=case.classify_parent();store=case.store
  root=next(c for c in store.model_catalog("personal",include_observed=False) if c["id"]==parent)
  store.enable_semantic_fit("personal")
  store.save_scope_audit("personal",root,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level="root",reason="Fixture coherent root"))
  original=store.snapshot("personal");veto=original[-1]["message_id"]
  for row in original:
   frame=row["semantic"]
   frame["semantic_fit"]=dict(contract=contract(),verdict="fit",scope_hash=scope_hash(root),input_fingerprint=row_fingerprint(row))
   store.put_frame(row,frame,"fixture")
  model=case.model();inference=Mock();inference.options.return_value=[model]
  inference.run.side_effect=lambda account,key,ids,system,data,schema,*args,**kwargs:(
   InferenceResult(json.dumps(case.plan_response(data)),model.provider,model.model,{},.01),model)
  def verify(service,account,pairs,*args):
   out={}
   for row,node in pairs:
    store.save_scope_audit(account,node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level="section",parent_proposal=None,reason="Fixture coherent section"))
    out[row["message_id"],scope_hash(node)]=dict(contract=contract(),verdict="not_fit" if row["message_id"]==veto else "fit",
     reason="Defining fact missing" if row["message_id"]==veto else "Defining fact present",
     scope_hash=scope_hash(node),input_fingerprint=row_fingerprint(row))
   return out
  with patch.object(SemanticFitService,"verify",verify):
   result=CollectionSectionPlanner(case.work,case.engine,inference).step("personal","mistral")
  self.assertEqual(result["applied"],1)
  self.assertEqual(store.message_row("personal",veto)["decision"]["category_id"],parent)
  moved=[r for r in store.snapshot("personal") if r["decision"]["category_id"]!=parent]
  self.assertEqual(len(moved),3)
  with store.connect() as db:
   self.assertGreater(db.execute("SELECT due FROM section_plan_checks WHERE account_id='personal' AND message_id=?",(veto,)).fetchone()[0],0)
  self.assertIsNone(store.section_planning_batch("personal"))

 def test_receipt_under_organic_root_reaches_fit_and_only_saves_after_proof(self):
  self.fixture.step();proposal=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  target=self.fixture.engine.decide('personal',proposal['id'],proposal['fingerprint'],True)['category_ids'][0]
  node=next(c for c in self.store.model_catalog('personal',include_observed=False) if c['id']==target)
  for row in self.store.snapshot('personal'):
   if row['decision']['category_id']=='other':self.fixture.base.messages.record_search_content('personal',row['message_id'],'Receipt for your purchase. Total paid: $25.00',complete=True)
  self.store.enable_semantic_fit('personal')
  self.store.save_scope_audit('personal',node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level='root',reason='Fixture independent coherence'))
  self.fixture.choice=(target,node['name'],node['purpose'],False);self.fixture.domain=None
  self.fixture.agent.semantic_fit.primary=Mock(side_effect=FitPending('Fixture verifier unavailable'))
  before={r['message_id']:r['decision']['category_id'] for r in self.store.snapshot('personal')}
  self.assertEqual(self.fixture.step()['status'],'waiting_fit_verification')
  self.assertEqual(before,{r['message_id']:r['decision']['category_id'] for r in self.store.snapshot('personal')})
  call=self.fixture.agent.semantic_fit.primary.call_args
  mid=call.args[1]['message_id'];self.assertIsNone(call.args[2]['analysis_reason'])
  self.assertIn('financial',call.args[2]['sensitivities'])
  self.fixture.work.select=Mock(return_value=[mid])
  calls=self.fixture.provider.analyze.call_count
  def verify(account,row,frame,catalog,*args):
   frame['semantic_fit']=dict(contract=contract(),scope_hash=scope_hash(node),verdict='fit',input_fingerprint=row_fingerprint(row))
  self.fixture.agent.semantic_fit.primary.side_effect=verify
  with self.fixture.work.connect() as db:db.execute('UPDATE hybrid_tasks SET due=0,lease=0')
  self.store.enable_navigation_discovery('personal')
  from unittest.mock import patch
  with patch('email_agent.application.navigation_discovery.NavigationDiscovery.ensure',side_effect=AssertionError('Unrelated survey cannot block approved-root verification')):
   self.assertEqual(self.fixture.agent.batch('personal',provider='mistral')['status'],'classified')
  self.assertEqual(self.fixture.provider.analyze.call_count,calls)
  saved=self.store.message_row('personal',mid)
  self.assertEqual(saved['decision']['category_id'],target)
  self.assertTrue(self.store.frame_fit_verified(saved,saved['semantic']))

 def test_unapproved_primary_checkpoint_still_waits_for_collection_discovery(self):
  self.store.enable_semantic_fit('personal')
  self.fixture.agent.semantic_fit.primary=Mock(side_effect=FitPending('Fixture unavailable'))
  self.assertEqual(self.fixture.step()['status'],'waiting_fit_verification')
  self.store.enable_navigation_discovery('personal')
  from unittest.mock import patch
  before=self.fixture.provider.analyze.call_count
  with patch('email_agent.application.navigation_discovery.NavigationDiscovery.ensure',return_value=dict(status='navigation_waiting')) as survey:
   result=self.fixture.agent.batch('personal',provider='mistral')
  self.assertEqual(result['status'],'navigation_waiting');survey.assert_called_once()
  self.assertEqual(self.fixture.provider.analyze.call_count,before)
  self.assertFalse(any(r['decision']['category_id']!='other' for r in self.store.snapshot('personal')))

 def test_waiting_for_fit_does_not_repeat_primary_request(self):
  self.store.enable_semantic_fit("personal")
  self.fixture.agent.semantic_fit.primary=Mock(side_effect=FitPending("Verifier cooling down"))
  self.assertEqual(self.fixture.step()["status"],"waiting_fit_verification")
  self.assertEqual(self.fixture.provider.analyze.call_count,1)
  first=self.fixture.agent.semantic_fit.primary.call_args.args[1]["message_id"]
  self.fixture.work.select=Mock(return_value=[first])
  with self.fixture.work.connect() as db:db.execute("UPDATE hybrid_tasks SET due=0")
  self.assertEqual(self.fixture.step()["status"],"waiting_fit_verification")
  self.assertEqual(self.fixture.provider.analyze.call_count,1)

 def test_verifier_qualification_needs_current_role_language_and_credentials(self):
  import time
  work=self.fixture.work;model=self.fixture.cap
  self.assertFalse(work.semantic_fit_qualified(model,("en",)))
  value=dict(scope="semantic_fit",passed=True,language="en",contract=contract(),
   model_fingerprint=model.fingerprint,credential_revision=work.credential_revision(model.provider),verified_at=time.time())
  def put(proof):
   with work.connect() as db:
    db.execute("DELETE FROM hybrid_evaluations WHERE provider=? AND model=?",(model.provider,model.model))
    db.execute("INSERT INTO hybrid_evaluations(provider,model,fingerprint,result) VALUES(?,?,?,?)",(model.provider,model.model,model.fingerprint,json.dumps(proof)))
  put(value);self.assertTrue(work.semantic_fit_qualified(model,("en",)))
  self.assertFalse(work.semantic_fit_qualified(model,("he",)));self.assertFalse(work.semantic_scope_qualified(model,("en",)))
  put(dict(value,verified_at=time.time()-8*86400))
  self.assertTrue(work.semantic_fit_qualified(model,("en",)))
  with work.connect() as db:
   db.execute("INSERT INTO hybrid_evaluations(provider,model,fingerprint,result) VALUES(?,?,?,?)",(model.provider,model.model,model.fingerprint,json.dumps(dict(value,passed=False))))
  self.assertFalse(work.semantic_fit_qualified(model,("en",)))
  for change in (dict(contract="old"),dict(credential_revision=value["credential_revision"]+1),dict(verified_at=0)):
   put(dict(value,**change));self.assertFalse(work.semantic_fit_qualified(model,("en",)))
