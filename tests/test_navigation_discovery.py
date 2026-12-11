"""Collection-first organic navigation and bounded three-level placement."""
import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock,patch
from email_agent.application.navigation_discovery import request,validate,NavigationDiscovery,VERSION
from email_agent.domain.navigation import ancestry,descendant_ids,section_parent_ids
from email_agent.application.hybrid_ai import HybridInference,ModelCapability,InferenceResult
from email_agent.application.model_errors import ModelFailure
from email_agent.application.semantic_mail import SEMANTIC_VERSION
from email_agent.application.section_planning import validate as validate_section,request as section_request,VERSION as SECTION_VERSION
from email_agent.application.semantic_organizer import row_fingerprint
import test_fresh_organization as fixture

class NavigationContractTests(unittest.TestCase):
    def setUp(self):
        self.catalog=[dict(id="area",kind="root",name="Fixture area",purpose="Manage a fixture relationship"),
            dict(id="supplier",kind="section",name="Fixture supplier",purpose="Fixture supplier relationship",parent_id="area"),
            dict(id="stage",kind="section",name="Fixture stage",purpose="Fixture supplier dispatch",parent_id="supplier"),
            dict(id="too_deep",kind="section",name="Too deep",parent_id="stage")]
        self.rows=[dict(account_id="personal",message_id=str(i),subject="Fixture",sender="fixture",
            body="Complete current fixture body "+str(i),headers={},decision={},content_complete=True) for i in range(3)]

    def test_depth_cycles_and_orphans_are_rejected(self):
        self.assertEqual([n["id"] for n in ancestry("stage",self.catalog)],["area","supplier","stage"])
        self.assertEqual(section_parent_ids(self.catalog),{"area","supplier"})
        self.assertEqual(set(descendant_ids("supplier",self.catalog)),{"supplier","stage"})
        for target in ("too_deep","missing"):self.assertEqual(ancestry(target,self.catalog),[])
        self.assertEqual(ancestry("a",[dict(id="a",kind="section",parent_id="b"),dict(id="b",kind="section",parent_id="a")]),[])

    def test_full_collection_and_exact_unique_evidence(self):
        summaries,data,schema=request("personal",self.rows,[])
        self.assertEqual(len(data["messages"]),3)
        self.assertTrue(all(r["body"] in m["excerpt"] for r,m in zip(self.rows,data["messages"])))
        candidate=dict(name="Discovered fixture",scope="Ongoing fixture area",reason="Collection purpose",
            members=[dict(id="m0",source_id="m0:excerpt:0"),dict(id="m1",source_id="m1:excerpt:0")])
        good=dict(candidates=[candidate])
        self.assertEqual(validate(json.dumps(good),summaries,[]),[candidate])
        bad=deepcopy(good);bad["candidates"].append(dict(candidate,name="Other fixture"))
        with self.assertRaises(ValueError):validate(json.dumps(bad),summaries,[])
        bad=deepcopy(good);bad["candidates"][0]["members"][0]["source_id"]="m2:excerpt:0"
        with self.assertRaises(ValueError):validate(json.dumps(bad),summaries,[])

    def test_diagnostic_reason_overrun_does_not_discard_unchanged_scope_and_evidence(self):
        summaries,_,_=request('personal',self.rows,[])
        for length in (302,304,540,1600):
            candidate=dict(name='Discovered fixture',scope='Ongoing fixture area',reason='x'*length,members=[dict(id='m0',source_id='m0:excerpt:0')])
            self.assertEqual(validate(json.dumps(dict(candidates=[candidate])),summaries,[]),[candidate])
        for field,value in [('reason','x'*1601),('scope','x'*241),('name','x'*61)]:
            candidate=dict(name='Discovered fixture',scope='Ongoing fixture area',reason='Diagnostic only',members=[dict(id='m0',source_id='m0:excerpt:0')])
            candidate[field]=value
            with self.assertRaises(ValueError):validate(json.dumps(dict(candidates=[candidate])),summaries,[])

    def test_singleton_cannot_create_a_section_but_can_reuse_one(self):
        siblings=[dict(id="existing",name="Existing",purpose="A recurring purpose")]
        summaries,data,_=section_request(self.catalog[0],siblings,{"m0":self.rows[0]})
        group=dict(target_id=None,name="Novel",scope="Recurring purpose",reason="Current evidence",
            compared_ids=["existing"],members=[dict(id="m0",source_id="m0:excerpt:0")])
        plan=dict(groups=[group],parent_name=None,rename_reason=None)
        with self.assertRaises(ValueError):validate_section(json.dumps(plan),{"m0"},siblings,summaries)
        group.update(target_id="existing",name="Existing")
        self.assertEqual(len(validate_section(json.dumps(plan),{"m0"},siblings,summaries)),1)

    def test_unavailable_preferred_reviewer_uses_remaining_authorized_model(self):
        a=ModelCapability("groq","alternate",64000,latency=1)
        b=ModelCapability("gemini","primary",64000,latency=1)
        work=Mock();work.saved_result.return_value=None;work.reserve.side_effect=[1,2]
        providers={"groq":Mock(),"gemini":Mock()}
        providers["groq"].analyze.side_effect=ModelFailure("provider_rate_limited","quota",429)
        providers["gemini"].analyze.return_value=InferenceResult("{}","gemini","primary",{},.1)
        inference=HybridInference(work,providers.__getitem__);inference.options=Mock(return_value=[b,a])
        result,model=inference.run("university","fixture",["m"],"Fixture",{},{},"en",
            complexity="semantic_fit",preferred=[("groq","alternate")])
        self.assertEqual(model,b);self.assertEqual(result.provider,"gemini")
        self.assertEqual(work.finish.call_args_list[0].args[:2],(1,"failed"))
        self.assertEqual(work.finish.call_args_list[1].args[:2],(2,"done"))

    def test_primary_format_cooldown_does_not_block_collection_candidate_contract(self):
        from email_agent.application.hybrid_ai import ModelRouter
        model=ModelCapability("fixture","evaluated-reader",64000,latency=1,
            structured=True,free=True,validated=True,quality={"en":1})
        registry=Mock();registry.candidates.return_value=[model]
        registry.primary_contract_available.side_effect=lambda m,role:role not in ("routine","primary","review")
        registry.healthy.return_value=True;registry.capacity.return_value=True;registry.role_load.return_value={}
        router=ModelRouter(registry)
        self.assertEqual(router.select("personal",("en",),100,complexity="review"),[])
        self.assertEqual(router.select("personal",("en",),100,complexity="navigation_candidate"),[model])

    def test_new_ai_labels_remain_english_without_translating_source_evidence(self):
        summaries,_,_=request("personal",self.rows,[])
        candidate=dict(name="לימודים",scope="Ongoing academic activities",reason="Current supplied evidence",
            members=[dict(id="m0",source_id="m0:excerpt:0")])
        with self.assertRaisesRegex(ValueError,"English"):
            validate(json.dumps(dict(candidates=[candidate])),summaries,[])
        candidate["name"]="Academic Studies"
        self.assertEqual(len(validate(json.dumps(dict(candidates=[candidate])),summaries,[])),1)

    def test_collection_pass_cannot_emit_a_sidebar_of_fine_grained_candidates(self):
        summaries,_,_=request("personal",self.rows,[])
        candidates=[dict(name="Fixture "+str(i),scope="A useful broad fixture area",reason="Supplied collection",
            members=[dict(id="m"+str(i),source_id="m"+str(i)+":excerpt:0")]) for i in range(2)]
        with self.assertRaises(ValueError):validate(json.dumps(dict(candidates=candidates)),summaries,[])

class NavigationPersistenceTests(unittest.TestCase):
    setUp=fixture.FreshInboxTests.setUp
    add=fixture.FreshInboxTests.add
    prepare=fixture.FreshInboxTests.prepare
    seed=fixture.FreshInboxTests.seed
    service=fixture.FreshInboxTests.service
    evidence=fixture.FreshInboxTests.evidence
    start=fixture.FreshInboxTests.start
    frames=fixture.FreshInboxTests.frames
    proposal=fixture.FreshInboxTests.proposal

    def test_survey_is_account_scoped_and_survives_restart(self):
        self.start();self.store.enable_navigation_discovery("personal")
        rows=self.store.discovery_sample("personal")
        self.assertEqual(len(rows),4)
        self.assertFalse(self.store.navigation_policy("university"))
        model=ModelCapability("fixture","evaluated",64000,latency=1)
        candidate=dict(name="Community projects",scope="Ongoing collaborative environmental research projects",
            reason="Several complete readings",members=[dict(id="m0",source_id="m0:excerpt:0")])
        inference=Mock();inference.options.return_value=[model]
        inference.run.return_value=(InferenceResult(json.dumps(dict(candidates=[candidate])),"fixture","evaluated",{},.1),model)
        work=Mock();work.candidates.return_value=[model];work.claim_messages.return_value=True
        discovery=NavigationDiscovery(work,self.store,inference)
        result=discovery.ensure("personal");self.assertEqual(result["status"],"navigation_read")
        reading=self.store.discovery_reading("personal")
        self.assertEqual(reading["sample_size"],4)
        with patch.object(discovery,"_review",return_value=dict(status="ready",reading=reading)):
            self.assertEqual(discovery.ensure("personal")["status"],"ready")
        inference.run.assert_called_once()
        self.assertIsNone(self.store.discovery_reading("university"))
        work.release_messages.assert_called_once()
        self.assertFalse(self.store.navigation_candidate_valid("personal",dict(attributes=dict(category_name=candidate["name"],category_scope=candidate["scope"]))))
        self.assertTrue(self.store.navigation_candidate_valid("personal",dict(navigation_reading=reading["request_key"],attributes=dict(category_name=candidate["name"],category_scope=candidate["scope"]))))

    def test_individual_reading_cannot_publish_a_root_without_collection_proof(self):
        self.start();self.frames();self.store.enable_navigation_discovery("personal")
        with self.assertRaisesRegex(ValueError,"diverse collection"):
            self.proposal()
        self.engine.propose_categories("personal")
        self.assertFalse(any(p["status"]=="suggested" and p["payload"].get("publication_kind")=="category" for p in self.store.proposals("personal")))

    def test_policy_migration_preserves_assignments_and_rejected_history(self):
        self.start();proposal=self.proposal()
        with self.store.connect() as db:
            before=[tuple(r) for r in db.execute("SELECT * FROM message_category_assignments ORDER BY account_id,message_id")]
            audits=db.execute("SELECT COUNT(*) FROM classification_audit").fetchone()[0]
        self.store.enable_navigation_discovery("personal")
        result=self.store.defer_previous_navigation_proposals("personal")
        self.assertEqual(result["proposals"],1);self.assertEqual(result["assignments_changed"],0)
        self.assertEqual(self.store.defer_previous_navigation_proposals("personal")["proposals"],0)
        with self.store.connect() as db:
            self.assertEqual(before,[tuple(r) for r in db.execute("SELECT * FROM message_category_assignments ORDER BY account_id,message_id")])
            self.assertEqual(audits,db.execute("SELECT COUNT(*) FROM classification_audit").fetchone()[0])
            self.assertEqual(db.execute("SELECT status FROM semantic_taxonomy_proposals WHERE id=?",(proposal["id"],)).fetchone()[0],"superseded")

    def test_leaf_mailbox_rollups_count_each_message_once(self):
        self.evidence()
        with self.store.connect() as db,db:
            for id,parent in (("fixture_supplier","finance"),("fixture_leaf","fixture_supplier")):
                db.execute("INSERT INTO taxonomy.categories(id,name,source,icon_key) VALUES(?,?,'approved','folder-open')",(id,id))
                db.execute("INSERT INTO taxonomy.local_category_accounts VALUES(?,'personal')",(id,))
                db.execute("INSERT INTO taxonomy.category_hierarchy VALUES(?,?,'section','published','fixture')",(id,parent))
            db.execute("UPDATE message_category_assignments SET category_id='fixture_leaf' WHERE account_id='personal' AND message_id='personal-0'")
        root=self.management.mailbox("personal","finance","all")
        branch=self.management.mailbox("personal","fixture_supplier","all")
        leaf=self.management.mailbox("personal","fixture_leaf","all")
        self.assertEqual((root["total"],branch["total"],leaf["total"]),(4,1,1))
        self.assertEqual(len({m["message_id"] for m in root["items"]}),4)
        self.assertNotIn("fixture_leaf",{s["id"] for s in root["sections"]})
        self.assertEqual(next(s["count"] for s in root["sections"] if s["id"]=="fixture_supplier"),1)
        self.assertEqual(leaf["items"][0]["primary_category_id"],"finance")
        self.assertEqual([n["id"] for n in leaf["navigation_path"]],["finance","fixture_supplier","fixture_leaf"])
        self.assertEqual(self.management.mailbox("personal","finance","all",section="fixture_supplier")["total"],1)
        with self.assertRaises(ValueError):self.management.mailbox("university","fixture_leaf","all")
        self.assertNotIn("fixture_leaf",self.store.section_parent_ids("personal"))

    def test_model_sections_publish_three_levels_and_refuse_a_fourth(self):
        from email_agent.application.local_organization_agent import LocalOrganizationAgent
        self.evidence();self.store.enable_navigation_discovery("personal")
        def create(parent,name):
            rows=[self.store.message_row("personal",f"personal-{i}") for i in range(4)]
            id=self.engine.propose_change("personal",dict(action="create",name=name,parent_id=parent,
                sources=[],message_ids=[r["message_id"] for r in rows],dimension=None,
                reason="Fixture reusable meaning within its exact parent",
                section_analysis=dict(version=SECTION_VERSION,reason="Several current messages",
                    compared_ids=[],model="fixture-model",provider="fixture",context_revision="fixture-context",
                    evidence=[],fit_proofs={})),source="model_sections",rows=rows)
            result=LocalOrganizationAgent(self.engine,self.store).step("personal")
            self.assertEqual(result["applied"],1)
            plan=next(p for p in self.store.proposals("personal") if p["id"]==id)
            self.assertFalse(self.store.user_approved("personal",id))
            self.assertEqual(self.store.apply("personal",id)["affected"],0)
            return plan["payload"]["category_ids"][0]
        supplier=create("finance","Discovered supplier")
        leaf=create(supplier,"Discovered recurring purpose")
        self.assertEqual(self.management.mailbox("personal","finance","all")["total"],4)
        self.assertEqual(self.management.mailbox("personal",supplier,"all")["total"],4)
        self.assertEqual(self.management.mailbox("personal",leaf,"all")["total"],4)
        with self.assertRaisesRegex(ValueError,"maximum navigation depth"):create(leaf,"Fourth level")

    def test_three_level_membership_requires_every_ancestor_proof(self):
        from test_organic_taxonomy import OrganicTaxonomyTests
        from email_agent.application.section_planning import CollectionSectionPlanner
        from email_agent.application.semantic_fit import SemanticFitService,scope_hash,scope_contract,contract
        case=OrganicTaxonomyTests();case.setUp();self.addCleanup(case.doCleanups)
        parent=case.classify_parent();store=case.store
        root=next(c for c in store.model_catalog("personal",include_observed=False) if c["id"]==parent)
        store.enable_semantic_fit("personal");store.enable_navigation_discovery("personal")
        store.save_scope_audit("personal",root,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level="root",reason="Fixture root"))
        for row in store.snapshot("personal"):
            frame=row["semantic"];frame["semantic_fit"]=dict(contract=contract(),verdict="fit",scope_hash=scope_hash(root),input_fingerprint=row_fingerprint(row))
            store.put_frame(row,frame,SEMANTIC_VERSION)
        model=case.model();inference=Mock();inference.options.return_value=[model]
        def response(account,key,ids,system,data,schema,*args,**kwargs):
            value=case.plan_response(data)
            value["groups"][0]["name"]="Fixture level "+str(len(data["parent_path"])+1)
            value["groups"][0]["scope"]="Fixture evidenced purpose under "+data["parent"]["name"]
            return InferenceResult(json.dumps(value),model.provider,model.model,{},.01),model
        inference.run.side_effect=response
        def verify(service,account,pairs,*args):
            proofs={}
            for row,node in pairs:
                store.save_scope_audit(account,node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level=node["kind"],reason="Fixture scope"))
                proofs[row["message_id"],scope_hash(node)]=dict(contract=contract(),verdict="fit",scope_hash=scope_hash(node),input_fingerprint=row_fingerprint(row),reason="Fixture current evidence")
            return proofs
        with patch.object(SemanticFitService,"verify",verify):
            for _ in range(2):
                result=CollectionSectionPlanner(case.work,case.engine,inference).step("personal","mistral")
                self.assertEqual(result["applied"],1)
        rows=store.snapshot("personal");row=rows[0]
        self.assertTrue(store.frame_fit_verified(row,row["semantic"]))
        self.assertEqual(len(ancestry(row["decision"]["category_id"],store.model_catalog("personal"))),3)
        self.assertEqual(len({r["message_id"] for r in rows}),4)
        before=dict(row["decision"])
        store.put_frame(row,deepcopy(row["semantic"]),SEMANTIC_VERSION)
        enriched=store.message_row("personal",row["message_id"])
        self.assertEqual(enriched["semantic"]["dimensions"]["primary_category"],parent)
        self.assertEqual(enriched["decision"],before)
        changed=deepcopy(row["semantic"]);changed.pop("navigation_fits",None)
        self.assertFalse(store.frame_fit_verified(row,changed))

    def test_varied_survey_batches_reads_without_clipping_or_cross_account(self):
        self.start();self.store.enable_navigation_discovery("personal")
        for i in range(40):
            id="varied-"+str(i)
            self.add(id,"New fixture collection")
            self.messages.record_search_content("personal",id,"Complete fixture body "+str(i),complete=True)
        original=self.store.message_rows
        calls=[]
        def bounded(account,ids):
            calls.append(len(ids));self.assertLessEqual(len(ids),16)
            return original(account,ids)
        with patch.object(self.store,"message_rows",bounded):
            rows=self.store.discovery_sample("personal")
        self.assertEqual(len(rows),24)
        self.assertGreater(len(calls),1)
        self.assertTrue(all(r["account_id"]=="personal" and r["content_complete"] for r in rows))

    def test_collection_generation_cannot_bypass_independent_root_scope_review(self):
        self.start();self.store.enable_navigation_discovery("personal")
        reading=dict(version=VERSION,account="personal",review_id=self.store.rebuild("personal"),request_key="fixture-reading",
            sample_size=4,candidates=[dict(name="Narrow fixture",scope="One narrow action",reason="Observed",members=[])])
        discovery=NavigationDiscovery(Mock(),self.store,Mock())
        from email_agent.application.semantic_fit import SemanticFitService
        with patch.object(SemanticFitService,"scope",return_value=dict(coherent=True,navigation_level="section",reason="This is a narrow action")):
            result=discovery._review("personal",reading,20)
        self.assertEqual(result["status"],"ready")
        self.assertEqual(result["reading"]["candidates"],[])
        self.assertEqual(len(result["reading"]["definition_feedback"]),1)

    def test_revoked_local_policy_prevents_even_collection_submission(self):
        self.start();self.store.enable_navigation_discovery("personal")
        self.store.local_policy("personal",False)
        inference=Mock()
        result=NavigationDiscovery(Mock(),self.store,inference).ensure("personal")
        self.assertEqual(result["status"],"local_policy_off")
        inference.options.assert_not_called();inference.run.assert_not_called()

    def test_unapproved_migration_preserves_approved_root_and_user_decision(self):
        self.start();proposal=self.proposal()
        target=self.engine.decide("personal",proposal["id"],proposal["fingerprint"],True)["category_ids"][0]
        self.store.enable_navigation_discovery("personal")
        self.assertEqual(self.store.defer_previous_navigation_proposals("personal")["proposals"],0)
        with self.store.connect() as db:
            approved=db.execute("SELECT after_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action=\'approved\'",(proposal["id"],)).fetchone()
        self.assertEqual(json.loads(approved[0])["authority"],"user")
        self.assertIn(target,self.store.root_ids("personal"))
        self.assertEqual(self.management.mailbox("personal",target,"all")["total"],4)

    def test_first_collection_rotates_through_time_buckets_before_repeating(self):
        self.start()
        for i in range(60):
            id="time-"+str(i)
            self.add(id,"Fixture time bucket")
            self.messages.record_search_content("personal",id,"Fixture full body "+str(i),complete=True)
            with self.store.connect() as db,db:
                db.execute("UPDATE messages SET internal_date_ms=?,sender=? WHERE account_id='personal' AND message_id=?",
                    (100000+i*100000,"unique-"+str(i)+"@example.org",id))
        rows=self.store.discovery_sample("personal")
        stamps=[r["internal_date_ms"] for r in rows]
        self.assertEqual(len(rows),24)
        self.assertLess(min(stamps),1000000)
        self.assertGreater(max(stamps),5000000)

    def test_worker_lane_prefers_scope_reasoning_and_retains_candidate_fallbacks(self):
        self.start();self.store.enable_navigation_discovery("personal")
        strong=ModelCapability("gemini","qualified",64000,latency=1)
        weak=ModelCapability("mistral","primary-only",64000,latency=1)
        work=Mock();work.candidates.return_value=[weak,strong];work.claim_messages.return_value=True
        work.semantic_scope_qualified.side_effect=lambda m,langs:m==strong
        inference=Mock();inference.options.return_value=[weak,strong]
        inference.run.return_value=(InferenceResult('{"candidates":[]}',strong.provider,strong.model,{},.1),strong)
        result=NavigationDiscovery(work,self.store,inference).ensure("personal",provider="mistral")
        self.assertEqual(result["status"],"navigation_read")
        self.assertEqual(inference.run.call_args.kwargs["excluded"],[])
        self.assertEqual(inference.run.call_args.kwargs["preferred"],[("gemini","qualified")])
        self.assertNotIn("provider",inference.run.call_args.kwargs)
        self.assertTrue(self.store.discovery_reading("personal")["generator_scope_qualified"])
        self.assertTrue(self.store.discovery_reading("personal")["independent_scope_review_required"])

    def test_available_candidate_fallback_still_waits_for_qualified_scope_review(self):
        self.start();self.store.enable_navigation_discovery("personal")
        weak=ModelCapability("mistral","primary-only",64000,latency=1)
        work=Mock();work.candidates.return_value=[weak];work.claim_messages.return_value=True
        work.semantic_scope_qualified.return_value=False
        candidate=dict(name="Fixture broad area",scope="A related collection of responsibilities",reason="Current collection",
            members=[dict(id="m0",source_id="m0:excerpt:0")])
        inference=Mock();inference.options.return_value=[weak]
        inference.run.return_value=(InferenceResult(json.dumps(dict(candidates=[candidate])),weak.provider,weak.model,{},.1),weak)
        discovery=NavigationDiscovery(work,self.store,inference)
        self.assertEqual(discovery.ensure("personal")["status"],"navigation_read")
        from email_agent.application.semantic_fit import SemanticFitService,FitPending
        with patch.object(SemanticFitService,"scope",side_effect=FitPending("No qualified capacity")):
            self.assertEqual(discovery.ensure("personal")["status"],"navigation_verification_pending")
        self.assertFalse(self.store.discovery_reading("personal")["generator_scope_qualified"])
        self.assertFalse(any(p["status"]=="suggested" and p["payload"].get("publication_kind")=="category" for p in self.store.proposals("personal")))

    def test_collection_review_cannot_extend_the_existing_worker_deadline(self):
        from email_agent.application.hybrid_organizer import HybridOrganizer
        self.start();self.store.enable_navigation_discovery("personal")
        provider=Mock();agent=HybridOrganizer(self.hybrid,self.engine,provider)
        for method in ("batch","step"):
            with self.subTest(method=method):
                clock=SimpleNamespace(monotonic=Mock(side_effect=[100,190]))
                with patch.object(self.hybrid,"taxonomy_turn",return_value=False),patch("email_agent.application.hybrid_organizer.time",clock),patch("email_agent.application.navigation_discovery.NavigationDiscovery") as discovery:
                    discovery.return_value.ensure.return_value=dict(status="ready")
                    self.assertEqual(getattr(agent,method)("personal")["status"],"navigation_ready")
        provider.assert_not_called()

    def test_stale_review_flags_cannot_hide_current_unmatched_evidence(self):
        self.start()
        for i in range(120):
            id="old-evidence-"+str(i)
            self.add(id,"Fixture old review")
            self.messages.record_search_content("personal",id,"A complete old fixture message.",complete=True)
        self.add("zz-current","Fixture current unmatched")
        self.messages.record_search_content("personal","zz-current","A complete newly unmatched purpose.",complete=True)
        with self.store.connect() as db,db:
            for i in range(120):
                db.execute("UPDATE messages SET sender=?,internal_date_ms=? WHERE account_id='personal' AND message_id=?",
                    ("a"+str(i).zfill(3)+"@example.org",100000+i*100000,"old-evidence-"+str(i)))
            db.execute("UPDATE messages SET sender='zz@example.org',internal_date_ms=9000000000000000 WHERE account_id='personal' AND message_id='zz-current'")
        fixtures=[(id,review,self.store.message_row("personal",id)) for id,review in
            [*[(f"old-evidence-{i}","prior-review") for i in range(120)],("zz-current",self.store.rebuild("personal"))]]
        with self.store.connect() as db,db:
            for id,review,row in fixtures:
                db.execute("""INSERT OR REPLACE INTO semantic_frames(account_id,message_id,input_fingerprint,payload,source,version)
                    VALUES('personal',?,?,?,'fixture',?)""",(id,row_fingerprint(row),json.dumps(dict(review_required=True,rebuild_id=review)),SEMANTIC_VERSION))
        self.assertIn("zz-current",{r["message_id"] for r in self.store.discovery_sample("personal")})

    def test_pending_root_keeps_its_original_collection_proof_after_another_survey(self):
        from email_agent.application.hybrid_organizer import HybridOrganizer
        from email_agent.application.navigation_discovery import VERSION
        self.start();self.frames();self.store.enable_navigation_discovery("personal")
        row=self.store.message_row("personal","personal-0");attrs=row["semantic"]["attributes"]
        old=dict(version=VERSION,account="personal",review_id=self.store.rebuild("personal"),request_key="collection-a",
            sample_size=4,candidates=[dict(name=attrs["category_name"],scope=attrs["category_scope"],reason="Fixture",members=[])])
        self.store.discovery_reading("personal",old)
        for i in range(4):
            row=self.store.message_row("personal",f"personal-{i}")
            frame=dict(row["semantic"],navigation_reading="collection-a")
            self.store.put_frame(row,frame,SEMANTIC_VERSION)
        self.engine.propose_categories("personal")
        proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
        self.assertEqual(proposal["payload"]["navigation_reading"],"collection-a")
        self.store.discovery_reading("personal",dict(old,request_key="collection-b",candidates=[]))
        frame=dict(row["semantic"],navigation_reading=None,suggested_category_id=None,review_required=False)
        agent=HybridOrganizer(self.hybrid,self.engine,Mock())
        agent._bind_navigation_reading("personal",{"m0":frame})
        self.assertEqual(frame["navigation_reading"],"collection-a")
        self.assertTrue(self.store.navigation_candidate_valid("personal",frame))
        self.assertEqual(len([p for p in self.store.proposals("personal") if p["status"]=="suggested"]),1)

    def test_pending_approval_context_cannot_block_the_next_discovery_lease(self):
        self.start();self.proposal()
        self.store.enable_navigation_discovery("personal")
        self.add("new-purpose","A different current purpose")
        self.messages.record_search_content("personal","new-purpose","A complete independently different purpose.",complete=True)
        rows=self.store.discovery_sample("personal")
        self.assertEqual([r["message_id"] for r in rows],["new-purpose"])
        self.assertTrue(self.hybrid.claim_messages("personal",["new-purpose"]))
        self.hybrid.release_messages("personal",["new-purpose"])

    def test_one_new_unmatched_purpose_refreshes_without_waiting_for_seven_more(self):
        self.start();row=self.store.message_row("personal","personal-0")
        with self.store.connect() as db,db:
            db.execute("UPDATE semantic_frames SET payload=? WHERE account_id='personal' AND message_id='personal-0'",
                (json.dumps(dict(review_required=True,rebuild_id=self.store.rebuild("personal"))),))
        self.assertTrue(self.store.discovery_refresh_needed("personal",dict(refresh_trigger="previous-input")))
        trigger=self.store.discovery_trigger("personal")
        self.assertEqual(trigger["count"],1)
        self.assertFalse(self.store.discovery_refresh_needed("personal",dict(refresh_trigger=trigger["fingerprint"])))

    def test_new_navigation_context_reopens_reasoning_without_changing_mail_evidence(self):
        from email_agent.application.hybrid_organizer import HybridOrganizer
        self.start();self.store.enable_navigation_discovery("personal")
        base=dict(version=VERSION,account="personal",review_id=self.store.rebuild("personal"),sample_size=4,candidates=[])
        self.store.discovery_reading("personal",dict(base,request_key="collection-a"))
        a=self.store.message_row("personal","personal-0")
        self.store.discovery_reading("personal",dict(base,request_key="collection-b"))
        b=self.store.message_row("personal","personal-0")
        self.assertEqual(row_fingerprint(a),row_fingerprint(b))
        self.assertEqual(a["decision"],b["decision"])
        self.assertNotEqual(HybridOrganizer.evidence_key(a,[]),HybridOrganizer.evidence_key(b,[]))

    def test_explicit_restart_requests_a_fresh_collection_reading(self):
        self.start();self.store.enable_navigation_discovery("personal")
        model=ModelCapability("fixture","evaluated",64000,latency=1)
        work=Mock();work.candidates.return_value=[model];work.claim_messages.return_value=True
        inference=Mock();inference.options.return_value=[model]
        inference.run.return_value=(InferenceResult('{"candidates":[]}',model.provider,model.model,{},.1),model)
        discovery=NavigationDiscovery(work,self.store,inference)
        self.assertEqual(discovery.ensure("personal")["status"],"navigation_read")
        old=self.store.rebuild("personal")
        self.fresh.start("personal",restart_from=old,keep_recent_days=3)
        self.assertEqual(discovery.ensure("personal")["status"],"navigation_read")
        keys=[call.args[1] for call in inference.run.call_args_list]
        self.assertEqual(len(keys),2);self.assertNotEqual(keys[0],keys[1])


class BoundedNavigationSurveyTests(unittest.TestCase):
    def setUp(self):
        self.rows=[dict(account_id='personal',message_id=str(i),subject='Fixture collection '+str(i),sender='fixture',body='Current complete fixture content '+str(i)+' '+('Long independently readable content. '*70),headers={},decision={},content_complete=True) for i in range(12)]
        self.cache={};self.store=Mock();self.store.model_catalog.return_value=[]
        self.store.cache.side_effect=lambda key,value=None:self.cache.get(key) if value is None else self.cache.__setitem__(key,value)
        self.work=Mock();self.work.preference.return_value='auto'
        self.inference=Mock();self.model=ModelCapability('fixture','reader',128000)
        self.calls=[]
        def response(account,key,ids,system,data,schema,*a,**kw):
            from email_agent.application.navigation_discovery import SURVEY_WIRE_LIMIT
            self.assertLessEqual(len((system+json.dumps(data,ensure_ascii=False)+json.dumps(schema)).encode())+512,SURVEY_WIRE_LIMIT)
            self.calls.append(data)
            if data.get('orientation_only'):
                self.assertTrue(all(m['body_complete'] is False for m in data['messages']))
                members=[dict(id=m['id'],source_id=next(h for h in schema['properties']['candidates']['items']['properties']['members']['items']['properties']['source_id']['enum'] if h.startswith(m['id']+':'))) for m in data['messages']]
            else:
                self.assertTrue(all(m['body_complete'] for m in data['messages']))
                from email_agent.application.evidence_references import evidence_text
                import re
                for id,m in zip(ids,data['messages']):
                    full=next(r['body'] for r in self.rows if r['message_id']==id)
                    supplied=re.sub(r'\[m\d+:excerpt:\d+\]','',m['excerpt'])
                    self.assertEqual(evidence_text(full),evidence_text(supplied))
                members=[dict(id=m['id'],source_id=m['id']+':excerpt:0') for m in data['messages']]
            value=dict(candidates=[dict(name='An inferred broad area',scope='A broad recurring fixture responsibility',reason='Complete independent collection evidence',members=members)])
            return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model
        self.answer=response;self.inference.run.side_effect=response
        self.discovery=NavigationDiscovery(self.work,self.store,self.inference)
        self.base=dict(review_id='Fresh test review',approved_categories=[],pending_categories=[],rejected_proposals=[])

    def test_invalid_chunk_replay_is_rejected_before_retrying_another_model(self):
        rejected={}
        self.store.verification_rejections.side_effect=lambda account,key:list(rejected.get(key,()))
        self.store.reject_verifier.side_effect=lambda account,key,model,reason:rejected.setdefault(key,set()).add((model.provider,model.model))
        calls=[]
        def respond(*args,**kwargs):
            calls.append((args[1],kwargs.get('excluded',())))
            if len(calls)==1:return InferenceResult('{"type":"object","properties":{}}',self.model.provider,self.model.model,{},.01),self.model
            if args[1]==calls[0][0]:self.assertIn((self.model.provider,self.model.model),kwargs['excluded'])
            return self.answer(*args,**kwargs)
        self.inference.run.side_effect=respond
        with self.assertRaises(ValueError):self.discovery._bounded_survey('personal',self.rows,self.base,60)
        self.discovery._bounded_survey('personal',self.rows,self.base,60)
        self.assertTrue(rejected)

    def test_invalid_consolidation_replay_is_rejected_without_losing_good_chunks(self):
        rejected={};failed=[False]
        self.store.verification_rejections.side_effect=lambda account,key:list(rejected.get(key,()))
        self.store.reject_verifier.side_effect=lambda account,key,model,reason:rejected.setdefault(key,set()).add((model.provider,model.model))
        def respond(*args,**kwargs):
            if args[4].get('orientation_only'):
                if not failed[0]:
                    failed[0]=True
                    return InferenceResult('{"candidates":[{"invalid":true}]}',self.model.provider,self.model.model,{},.01),self.model
                self.assertIn((self.model.provider,self.model.model),kwargs['excluded'])
            return self.answer(*args,**kwargs)
        self.inference.run.side_effect=respond
        with self.assertRaises(ValueError):self.discovery._bounded_survey('personal',self.rows,self.base,60)
        count=len(self.calls)
        self.discovery._bounded_survey('personal',self.rows,self.base,60)
        self.assertEqual(len(self.calls),count+1)
        self.assertTrue(rejected)

    def test_historical_candidate_aliases_never_enter_current_chunk_or_consolidation(self):
        self.base['previous_internal_candidates']=[dict(name='Previous area',scope='An earlier recurring responsibility',reason='m27 was seen in an older survey',members=[dict(id='m27',source_id='m27:excerpt:99')])]
        def response(*args,**kwargs):
            data=args[4]
            self.assertEqual(data['previous_internal_candidates'],[dict(name='Previous area',scope='An earlier recurring responsibility')])
            if not data.get('orientation_only'):
                self.assertLessEqual(len(data['messages']),4)
            return self.answer(*args,**kwargs)
        self.inference.run.side_effect=response
        _,_,_,read,_=self.discovery._bounded_survey('personal',self.rows,self.base,60)
        self.assertEqual(len(read),len(self.rows))
        self.assertEqual(self.base['previous_internal_candidates'][0]['members'][0]['id'],'m27')

    def test_large_survey_reads_full_bodies_in_bounded_parts_then_consolidates(self):
        response,model,key,rows,summaries=self.discovery._bounded_survey('personal',self.rows,self.base,60)
        self.assertEqual(len(rows),12)
        self.assertGreater(len([c for c in self.calls if not c.get('orientation_only')]),1)
        self.assertEqual(len(self.calls[-1]['messages']),12)
        self.assertEqual(len(validate(response.text,summaries,[])[0]['members']),12)
        self.assertEqual({e['message_id'] for e in rows},{r['message_id'] for r in self.rows})

    def test_completed_full_body_parts_survive_a_later_interruption(self):
        from email_agent.application.semantic_fit import FitPending
        number=[0]
        def interrupted(*args,**kwargs):
            number[0]+=1
            if number[0]==2:raise FitPending('Fixture temporarily unavailable')
            return self.answer(*args,**kwargs)
        self.inference.run.side_effect=interrupted
        with self.assertRaises(FitPending):self.discovery._bounded_survey('personal',self.rows,self.base,60)
        cached=len(self.cache);self.assertGreater(cached,0)
        self.inference.run.side_effect=self.answer
        response,model,key,rows,summaries=self.discovery._bounded_survey('personal',self.rows,self.base,60)
        self.assertEqual(len(rows),12)
        # A completed first chunk is read from validated cache, not sent again.
        first=self.calls[0]['messages'][0]['excerpt']
        self.assertEqual(sum(not c.get('orientation_only') and c['messages'][0]['excerpt']==first for c in self.calls),1)

    def test_consolidation_cannot_cite_an_unsupplied_current_source(self):
        def invented(*args,**kwargs):
            result,model=self.answer(*args,**kwargs)
            if args[4].get('orientation_only'):
                value=json.loads(result.text);value['candidates'][0]['members'][0]['source_id']='m0:excerpt:999'
                result=InferenceResult(json.dumps(value),model.provider,model.model,{},.01)
            return result,model
        self.inference.run.side_effect=invented
        with self.assertRaises(ValueError):self.discovery._bounded_survey('personal',self.rows,self.base,60)

class NavigationPolicyUpgradeTests(unittest.TestCase):
 def test_cached_prompt_upgrade_preserves_existing_collection_first_consent(self):
  import tempfile
  from pathlib import Path
  from email_agent.infrastructure.database.navigation_discovery_store import NavigationDiscoveryStore
  from contextlib import closing
  import sqlite3
  class Store(NavigationDiscoveryStore):
   def connect(self):
    db=sqlite3.connect(path);db.row_factory=sqlite3.Row
    return closing(db)
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'policy.db';store=Store()
   with store.connect() as db,db:
    db.execute('CREATE TABLE navigation_discovery_policy(account_id TEXT PRIMARY KEY,version TEXT NOT NULL)')
    db.execute("INSERT INTO navigation_discovery_policy VALUES('personal','collection-navigation-1')")
    db.execute("INSERT INTO navigation_discovery_policy VALUES('university','unknown-policy')")
   self.assertTrue(store.navigation_policy('personal'))
   self.assertFalse(store.navigation_policy('university'))
   self.assertFalse(store.navigation_policy('missing'))


class NavigationRefreshSchedulingTests(unittest.TestCase):
    def setUp(self):
        from email_agent.application.navigation_discovery import SAMPLING_VERSION
        from email_agent.application.semantic_fit import scope_contract
        self.store=Mock();self.store.local_policy.return_value={'enabled':True}
        self.store.rebuild.return_value='current-review'
        self.reading=dict(account='personal',review_id='current-review',version=VERSION,root_policy_contract=scope_contract(),sampling_policy=SAMPLING_VERSION,scope_reviewed=scope_contract(),candidates=[],sample_size=24)
        self.store.discovery_reading.return_value=self.reading
        self.store.discovery_refresh_needed.return_value=True
        self.store.discovery_sample.return_value=[]
        self.inference=Mock();self.discovery=NavigationDiscovery(Mock(),self.store,self.inference)
    def test_reviewed_reading_remains_available_during_unrelated_refresh(self):
        result=self.discovery.ensure('personal',refresh=False)
        self.assertEqual(result['status'],'ready')
        self.assertEqual(result['reading'],self.reading)
        self.store.discovery_sample.assert_not_called();self.inference.run.assert_not_called()
    def test_initial_reading_and_changed_root_contract_cannot_be_bypassed(self):
        for reading in (None,dict(self.reading,root_policy_contract='old-policy')):
            with self.subTest(reading=reading):
                self.store.discovery_reading.return_value=reading
                self.assertEqual(self.discovery.ensure('personal',refresh=False)['status'],'waiting_navigation_content')
    def test_existing_refresh_is_owned_separately_and_only_runs_when_needed(self):
        self.discovery.ensure=Mock(return_value={'status':'navigation_read'})
        self.store.discovery_reading.return_value=None
        self.assertIsNone(self.discovery.refresh_existing('personal'))
        self.store.discovery_reading.return_value=self.reading
        self.store.discovery_refresh_needed.return_value=False
        self.assertIsNone(self.discovery.refresh_existing('personal'))
        self.discovery.ensure.assert_not_called()
        self.store.discovery_refresh_needed.return_value=True
        self.assertEqual(self.discovery.refresh_existing('personal',30)['status'],'navigation_read')
        self.discovery.ensure.assert_called_once()
        self.assertEqual(self.discovery.ensure.call_args.args,('personal',))
        self.assertEqual(self.discovery.ensure.call_args.kwargs['seconds'],30)
        self.assertTrue(self.discovery.ensure.call_args.kwargs['_staged_key'].startswith('navigation-refresh:'))

    def test_new_refresh_draft_cannot_replace_active_reviewed_context(self):
        rows=[dict(account_id='personal',message_id=str(i),subject='Fixture',sender='fixture',body='Complete current message '+str(i),headers={},decision={},content_complete=True) for i in range(3)]
        self.store.discovery_trigger.return_value=dict(count=2,fingerprint='new-input')
        self.store.discovery_sample.return_value=rows
        self.store.model_catalog.return_value=[];self.store.proposals.return_value=[]
        self.store.message_rows.return_value={r['message_id']:r for r in rows}
        self.store.verification_rejections.return_value=[]
        model=ModelCapability('fixture','reader',128000)
        self.discovery.work.candidates.return_value=[model]
        self.inference.options.return_value=[model]
        value=dict(candidates=[dict(name='New broad area',scope='Manage an independent recurring responsibility',reason='Current collection evidence',members=[dict(id='m0',source_id='m0:excerpt:0')])])
        self.inference.run.return_value=InferenceResult(json.dumps(value),model.provider,model.model,{},.01),model
        result=self.discovery.ensure('personal',_staged_key='draft-key')
        self.assertEqual(result['status'],'navigation_read')
        self.store.discovery_reading.assert_called_once_with('personal')
        key,raw=self.store.cache.call_args.args
        self.assertEqual(key,'draft-key');self.assertIs(json.loads(raw)['scope_reviewed'],False)
        self.store.reopen_discovery_unknowns.assert_not_called()

    def test_pending_draft_scope_review_keeps_last_active_reading(self):
        draft=dict(self.reading,scope_reviewed=False,refresh_count=2)
        self.store.cache.return_value=json.dumps(draft)
        self.discovery._review=Mock(return_value=dict(status='navigation_verification_pending'))
        self.assertEqual(self.discovery.refresh_existing('personal')['status'],'navigation_verification_pending')
        self.store.discovery_reading.assert_called_once_with('personal')
        self.assertTrue(all(len(c.args)==1 for c in self.store.cache.call_args_list))
        self.store.reopen_discovery_unknowns.assert_not_called()

    def test_initial_unreviewed_reading_still_requires_scope_review(self):
        self.store.discovery_reading.return_value=dict(self.reading,scope_reviewed=False)
        self.discovery._review=Mock(return_value=dict(status='navigation_verification_pending'))
        self.assertEqual(self.discovery.ensure('personal',refresh=False)['status'],'navigation_verification_pending')
        self.discovery._review.assert_called_once()

    def test_local_policy_off_cannot_submit_refresh_or_review_a_draft(self):
        self.store.local_policy.return_value={'enabled':False}
        self.discovery._review=Mock()
        self.assertIsNone(self.discovery.refresh_existing('personal'))
        self.store.discovery_reading.assert_not_called();self.discovery._review.assert_not_called()
