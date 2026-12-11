"""No network: valid primary replies must survive formatting and verifier waits."""
import json,time,unittest
from unittest.mock import Mock,patch
from email_agent.application import direct_review
from email_agent.application.semantic_fit import FitPending,contract,scope_contract,scope_hash
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application.semantic_mail import public_summary
import test_direct_review as fixture

class DirectReplyCompatibilityTests(unittest.TestCase):
 def setUp(self):
  self.base=fixture.DirectReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
  row=self.base.store.snapshot("personal")[0]
  self.summary=public_summary(row,"m0","full")
  self.value=dict(frames=[dict(id="m0",category_id=None,primary_intent="Synthetic research update",
   confidence=.98,evidence=[dict(source_id="m0:excerpt:0")],category_name="Community studies",
   category_scope="Ongoing collaborative research and field-study correspondence",
   needs_review=False,category_domain=None,section_name=None,compared_category=None,
   category_relation="unrelated",category_reason="A separate synthetic recipient objective")],changes=[])
 def expand(self,**kwargs):return direct_review.expand(json.dumps(self.value),[self.summary],**kwargs)
 def test_unrelated_decision_does_not_invent_a_nearest_category(self):
  catalog=[dict(id="fixture",kind="root",name="Different fixture",purpose="Another recipient objective")]
  raw,choices=self.expand(catalog=catalog)
  self.assertEqual(choices["m0"]["category_name"],"Community studies")
  self.assertIsNone(choices["m0"]["taxonomy_comparison"]["compared_category"])
 def test_empty_redundant_action_array_is_lossless_but_actions_are_rejected(self):
  self.value["frames"][0]["changes"]=[];self.expand()
  self.value["frames"][0]["changes"]=[dict(action="delete")]
  with self.assertRaises(ValueError):self.expand()
 def test_diagnostic_reason_does_not_discard_grounded_primary_or_get_truncated(self):
  text="Synthetic boundary reasoning. "*40;self.value["frames"][0]["category_reason"]=text
  raw,choices=self.expand();self.assertEqual(choices["m0"]["taxonomy_comparison"]["category_reason"],text)
  self.value["frames"][0]["category_reason"]="r"*4097
  with self.assertRaises(ValueError):self.expand()
 def test_explicit_pending_equivalence_reuses_exact_identity_and_scope(self):
  item=self.value["frames"][0];item.update(compared_category="Field collaboration",category_relation="equivalent")
  pending=[dict(name="Field collaboration",scope="Shared environmental field-study correspondence")]
  raw,choices=self.expand(pending=pending)
  self.assertEqual(choices["m0"]["category_name"],pending[0]["name"])
  self.assertEqual(choices["m0"]["category_scope"],pending[0]["scope"])
 def test_broader_or_overlapping_new_roots_still_have_no_authority(self):
  item=self.value["frames"][0];item.update(compared_category="Field collaboration",category_relation="overlapping")
  with self.assertRaises(ValueError):self.expand(pending=[dict(name="Field collaboration",scope="Field studies")])

class SavedFormatRecoveryTests(unittest.TestCase):
 def test_fixed_validator_reuses_old_rejected_wire_reply_even_after_retry_limit(self):
  base=fixture.DirectReviewTests();base.setUp();self.addCleanup(base.doCleanups)
  with patch.object(direct_review,"EXPLANATION_CONTRACT","explanation-bound-640-1"),patch.object(direct_review,"expand",side_effect=direct_review.ReviewReplyError("comparison","Compare the nearest category before deciding")):
   base.step()
  with base.work.connect() as db:
   id=db.execute("SELECT message_id FROM hybrid_tasks WHERE status='failed' LIMIT 1").fetchone()[0]
   db.execute("UPDATE hybrid_tasks SET attempts=3,due=0 WHERE message_id=?",(id,))
  base.work.select=Mock(return_value=[id])
  result=base.step()
  self.assertEqual(result["status"],"awaiting_category_approval")
  self.assertEqual(base.provider.analyze.call_count,1)

class VerificationBackpressureTests(unittest.TestCase):
 def setUp(self):
  self.base=fixture.DirectReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
  self.base.store.enable_semantic_fit("personal")
 def proof(self,account,row,frame,catalog,*args):
  attrs=frame["attributes"];node=dict(kind="root",name=attrs["category_name"],purpose=attrs["category_scope"])
  self.base.store.save_scope_audit(account,node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level="root",reason="Synthetic coherent definition"))
  frame["semantic_fit"]=dict(contract=contract(),scope_hash=scope_hash(node),verdict="fit",input_fingerprint=row_fingerprint(row))
 def test_another_lane_resumes_cached_primary_even_when_original_provider_busy(self):
  agent=self.base.agent
  agent.semantic_fit.primary=Mock(side_effect=FitPending("Synthetic verifier busy"))
  self.assertEqual(self.base.step()["status"],"waiting_fit_verification")
  self.assertEqual(self.base.provider.analyze.call_count,1)
  with self.base.work.connect() as db:db.execute("UPDATE hybrid_tasks SET due=0")
  agent.semantic_fit.primary=Mock(side_effect=self.proof)
  self.base.work.capacity=Mock(return_value=False)
  result=agent.batch("personal",provider="groq")
  self.assertEqual(result["status"],"awaiting_category_approval")
  self.assertEqual(self.base.provider.analyze.call_count,1)
 def test_saved_reading_survives_unrelated_context_changes_without_new_primary(self):
  agent=self.base.agent
  agent.semantic_fit.primary=Mock(side_effect=FitPending("Synthetic verifier busy"))
  self.base.step()
  agent.review_context=Mock(return_value=dict(pending_categories=[dict(name="Unrelated fixture",scope="Another purpose")],existing_internal_groups=[],catalog_review=[]))
  agent.semantic_fit.primary=Mock(side_effect=self.proof)
  with self.base.work.connect() as db:db.execute("UPDATE hybrid_tasks SET due=0")
  result=agent.batch("personal",provider="groq")
  self.assertEqual(result["status"],"awaiting_category_approval")
  self.assertEqual(self.base.provider.analyze.call_count,1)
 def test_body_change_invalidates_saved_reading_without_a_hidden_primary_call(self):
  agent=self.base.agent
  agent.semantic_fit.primary=Mock(side_effect=FitPending("Synthetic verifier busy"))
  self.base.step()
  id=agent.semantic_fit.primary.call_args.args[1]["message_id"]
  self.base.base.messages.record_search_content("personal",id,"A different synthetic current body",complete=True)
  with self.base.work.connect() as db:db.execute("UPDATE hybrid_tasks SET due=0")
  agent.batch("personal",provider="groq")
  self.assertEqual(self.base.provider.analyze.call_count,1)
  self.assertFalse(self.base.store.cache(agent._pending_key("personal",id)))
 def test_readiness_refresh_cannot_erase_verification_stage_or_retry_delay(self):
  self.base.agent.semantic_fit.primary=Mock(side_effect=FitPending("Synthetic verifier busy"))
  self.base.step()
  id=self.base.agent.semantic_fit.primary.call_args.args[1]["message_id"]
  work=self.base.work
  self.assertNotIn(id,work.routing_items("personal","new-revision",100))
  work.route_task("personal",id,"new-revision","ready_local","Ready for eligible provider",code="ready")
  with work.connect() as db:
   row=db.execute("SELECT reason,due FROM hybrid_tasks WHERE account_id=? AND message_id=?",("personal",id)).fetchone()
  self.assertEqual(row["reason"],"Independent scope verification pending; no placement published")
  self.assertGreater(row["due"],time.time())
  self.assertEqual(work.verification_backlog("personal")[1],1)
 def test_pending_verification_bounds_new_primary_work(self):
  with self.base.work.connect() as db:
   db.execute("UPDATE hybrid_tasks SET status='waiting_cloud',reason='Independent scope verification pending; no placement published',due=?",(time.time()+300,))
  self.base.work.verification_backlog=Mock(return_value=([],8))
  result=self.base.agent.batch("personal",provider="mistral")
  self.assertEqual(result["status"],"waiting_fit_capacity")
  self.base.provider.analyze.assert_not_called()

class PrimaryContractCircuitTests(unittest.TestCase):
 def setUp(self):
  self.base=fixture.DirectReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
 def test_repeated_invalid_primary_replies_do_not_disable_verification_or_provider(self):
  work=self.base.work;model=self.base.cap
  self.assertTrue(work.primary_contract_available(model,"review"))
  for _ in range(3):work.record_primary_contract("personal",model,False,"fields")
  self.assertFalse(work.primary_contract_available(model,"review"))
  self.assertTrue(work.primary_contract_available(model,"semantic_scope"))
  self.assertTrue(work.primary_contract_available(model,"semantic_fit"))
  self.assertTrue(work.provider(model.provider)["enabled"])
  work.record_primary_contract("personal",model,True)
  self.assertTrue(work.primary_contract_available(model,"review"))
 def test_circuit_expires_and_an_unchanged_message_is_not_required_for_recovery(self):
  work=self.base.work;model=self.base.cap
  for _ in range(3):work.record_primary_contract("personal",model,False,"fields")
  with work.connect() as db:db.execute("UPDATE hybrid_primary_contract_health SET resume_at=0")
  work._primary_health_cache={}
  self.assertTrue(work.primary_contract_available(model,"review"))

class TaskLanguageRoutingTests(unittest.TestCase):
 def test_startup_keeps_exact_language_task_proof_without_granting_metadata_quality(self):
  from dataclasses import replace
  from email_agent.infrastructure.database.qualification_store import SQLiteQualificationStore
  base=fixture.DirectReviewTests();base.setUp();self.addCleanup(base.doCleanups)
  model=replace(base.cap,quality={"en":1,"he":0},task_quality={})
  proof=dict(scope="semantic_fit",language="he",passed=True,contract=contract(),
   model_fingerprint=model.fingerprint,credential_revision=base.work.credential_revision(model.provider),verified_at=time.time())
  with base.work.connect() as db:
   db.execute("INSERT INTO hybrid_evaluations(provider,model,fingerprint,result) VALUES(?,?,?,?)",(model.provider,model.model,model.fingerprint,json.dumps(proof)))
  updated=SQLiteQualificationStore(base.work,[],lambda _:True).taxonomy_proofs(model)
  self.assertEqual(updated.task_quality["he"]["semantic_fit"],1)
  self.assertEqual(updated.quality["he"],0)
  self.assertNotIn("document",updated.task_quality["he"])

 def test_exact_membership_language_score_is_separate_from_general_metadata_quality(self):
  from email_agent.application.hybrid_ai import routing_quality,task_qualified,ModelCapability
  model=ModelCapability("fixture","fixture",64000,quality={"he":0},task_quality={"he":{"semantic_fit":1}})
  self.assertEqual(routing_quality(model,("he",),"semantic_fit"),1)
  self.assertTrue(task_qualified(model,("he",),"semantic_fit"))
  self.assertFalse(task_qualified(model,("en",),"semantic_fit"))
  self.assertFalse(task_qualified(model,("he",),"semantic_scope"))
