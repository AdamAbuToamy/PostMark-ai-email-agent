"""Model-discovered hierarchy, collection publication, and recent-mail reset."""
import json,time,unittest
from copy import deepcopy
from unittest.mock import Mock
import test_direct_review as fixture
from email_agent.application import direct_review
from email_agent.application.section_planning import CollectionSectionPlanner,validate,VERSION
from email_agent.application.hybrid_ai import InferenceResult
from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
from email_agent.infrastructure.database.mail_lifecycle_store import MailLifecycleStore

class OrganicTaxonomyTests(unittest.TestCase):
    setUp=fixture.DirectReviewTests.setUp
    step=fixture.DirectReviewTests.step
    def classify_parent(self):
        self.choice=(None,"Travel","Trips, accommodation and journey administration",False)
        self.domain=None
        for _ in range(4):self.step()
        proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
        return self.engine.decide("personal",proposal["id"],proposal["fingerprint"],True)["category_ids"][0]
    def test_free_root_name_scope_and_null_domain_survive_approval(self):
        parent=self.classify_parent()
        catalog=self.store.model_catalog("personal",include_observed=False)
        actual=next(c for c in catalog if c["id"]==parent)
        self.assertEqual(actual["name"],"Travel")
        self.assertEqual(actual["purpose"],"Trips, accommodation and journey administration")
        self.assertEqual(len([c for c in catalog if c.get("kind")=="root"]),1)
        self.assertFalse(any(c["name"]=="Travel" for c in self.store.catalog("university")))
    def test_root_model_receives_scopes_without_legacy_family_tags(self):
        row=self.store.message_row("personal","personal-0")
        catalog=[dict(id="organic",name="A model-discovered purpose",kind="root",
                      purpose="Explicit approved purpose",semantic_family="finance")]
        _,data,_,_,_=self.agent.inputs("personal",row,catalog)
        self.assertNotIn("semantic_family",data["catalog"][0])
        self.assertEqual(data["catalog"][0]["purpose"],"Explicit approved purpose")

    def test_related_root_requires_reuse_or_review(self):
        frame=dict(id="m0",category_id=None,category_name="Journey reminders",category_scope="Travel reminders",
                   category_domain=None,section_name=None,needs_review=False,primary_intent="Journey reminder",confidence=.99,evidence=[],
                   compared_category="Travel",category_relation="narrower",category_reason="Contained in existing journey administration")
        with self.assertRaises(ValueError):
            direct_review.expand(json.dumps(dict(frames=[frame],changes=[])),[],[dict(id="trip",name="Travel",kind="root")])
    def test_rejection_feedback_carries_the_purpose_not_only_its_name(self):
        self.choice=(None,"Travel","Trips and journey administration, excluding advertisements",False)
        self.domain=None;self.step()
        proposal=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
        message=proposal["payload"]["assignments"][0]["message_id"]
        self.engine.decide("personal",proposal["id"],proposal["fingerprint"],False)
        feedback=self.store.message_row("personal",message)["rejected_categories"]
        self.assertTrue(any(f["name"]=="Travel" and f["scope"]==proposal["payload"]["reason"] for f in feedback))

    def test_two_messages_never_publish_an_internal_group(self):
        self.section="Synthetic candidate";self.domain=None
        self.step();self.step()
        p=next(p for p in self.store.proposals("personal") if p["status"]=="suggested")
        parent=self.engine.decide("personal",p["id"],p["fingerprint"],True)["category_ids"][0]
        result=self.base.management.mailbox("personal",parent,"all")
        self.assertEqual(result["sections"],[dict(id="unresolved",name="Unsectioned",count=2)])
        self.assertIsNone(self.store.section_planning_batch("personal"))
    def model(self):
        from dataclasses import replace
        return replace(self.cap,task_quality={"en":{"collection_sections":1}})
    def plan_response(self,data):
        aliases=[m["id"] for m in data["messages"]]
        return dict(parent_name=None,rename_reason=None,groups=[dict(target_id=None,name="Planning",scope="Preparing and coordinating journeys, excluding receipts",
            reason="Several independent messages support one reusable preparation purpose",
            compared_ids=[c["id"] for c in data["existing_sections"]],
            members=[dict(id=a,source_id=a+":excerpt:0") for a in aliases])])
    def test_collection_planner_publishes_one_evidence_bound_section_and_keeps_primary(self):
        parent=self.classify_parent()
        model=self.model()
        self.work.collection_qualified=Mock(return_value=True)
        inference=Mock()
        inference.options.return_value=[model]
        seen=[]
        def respond(account,key,ids,system,data,schema,*args,**kwargs):
            seen.append(data)
            return InferenceResult(json.dumps(self.plan_response(data)),model.provider,model.model,{},.01),model
        inference.run.side_effect=respond
        self.work.register(model,time.time()+86400)
        result=CollectionSectionPlanner(self.work,self.engine,inference).step("personal","mistral")
        self.assertEqual(result["status"],"sections_planned")
        self.assertEqual(result["applied"],1)
        catalog=self.store.model_catalog("personal",include_observed=False)
        section=next(c for c in catalog if c["name"]=="Planning")
        self.assertEqual(section["parent_id"],parent)
        rows=self.store.snapshot("personal")
        self.assertEqual({r["decision"]["category_id"] for r in rows},{section["id"]})
        self.assertEqual({c["id"] for c in catalog if c.get("kind")=="root"},{parent})
        self.assertIsNone(self.store.section_planning_batch("personal"))
        self.assertEqual(self.store.section_vocabulary("personal")[0]["name"],"Planning")
        self.assertFalse(any(c["name"]=="Planning" for c in self.store.section_vocabulary("university")))
        mailbox=self.base.management.mailbox("personal",parent,"all")
        self.assertEqual(mailbox["total"],4)
        self.assertEqual(len(mailbox["sections"]),1)
        self.assertEqual(mailbox["sections"][0]["name"],"Planning")
    def test_last_single_message_can_reuse_a_published_section(self):
        parent=self.classify_parent();model=self.model()
        self.work.register(model,time.time()+86400);self.work.collection_qualified=Mock(return_value=True)
        inference=Mock();inference.options.return_value=[model]
        def respond(account,key,ids,system,data,schema,*args,**kwargs):
            proposal=self.plan_response(data);group=proposal["groups"][0]
            if data["existing_sections"]:
                existing=data["existing_sections"][0]
                group.update(target_id=existing["id"],name=existing["name"])
            else:
                group["members"]=group["members"][:3]
            return InferenceResult(json.dumps(proposal),model.provider,model.model,{},.01),model
        inference.run.side_effect=respond
        planner=CollectionSectionPlanner(self.work,self.engine,inference)
        self.assertEqual(planner.step("personal","mistral")["applied"],1)
        batch=self.store.section_planning_batch("personal");self.assertEqual(len(batch[1]),1)
        self.assertEqual(planner.step("personal","mistral")["applied"],1)
        sections=[c for c in self.store.model_catalog("personal",include_observed=False) if c.get("parent_id")==parent]
        self.assertEqual(len(sections),1)
        self.assertEqual({r["decision"]["category_id"] for r in self.store.snapshot("personal")},{sections[0]["id"]})
        self.assertIsNone(planner.step("personal","mistral"))

    def test_new_section_transaction_failure_keeps_primary_and_recovers(self):
        parent=self.classify_parent();model=self.model()
        self.work.register(model,time.time()+86400);self.work.collection_qualified=Mock(return_value=True)
        inference=Mock();inference.options.return_value=[model]
        inference.run.side_effect=lambda account,key,ids,system,data,schema,*args,**kwargs:(
            InferenceResult(json.dumps(self.plan_response(data)),model.provider,model.model,{},.01),model)
        planner=CollectionSectionPlanner(self.work,self.engine,inference)
        with self.store.connect() as db,db:
            db.execute("CREATE TRIGGER taxonomy.reject_organic BEFORE INSERT ON categories WHEN NEW.id LIKE 'sem_planning_%' BEGIN SELECT RAISE(ABORT,'injected'); END")
        self.assertEqual(planner.step("personal","mistral")["status"],"sections_waiting")
        self.assertEqual({r["decision"]["category_id"] for r in self.store.snapshot("personal")},{parent})
        with self.store.connect() as db,db:
            db.execute("DROP TRIGGER taxonomy.reject_organic")
            db.execute("UPDATE section_plan_checks SET due=1")
        result=planner.step("personal","mistral")
        self.assertEqual(result["status"],"sections_planned")
        self.assertEqual(len([c for c in self.store.model_catalog("personal",include_observed=False) if c.get("parent_id")==parent]),1)

    def test_corrupt_model_plan_keeps_classifications_and_backs_off(self):
        parent=self.classify_parent();before=[r["decision"] for r in self.store.snapshot("personal")]
        model=self.model();self.work.register(model,time.time()+86400)
        self.work.collection_qualified=Mock(return_value=True)
        inference=Mock();inference.options.return_value=[model]
        inference.run.return_value=(InferenceResult('{"groups":[{"bad":"plan"}]}',model.provider,model.model,{},.01),model)
        result=CollectionSectionPlanner(self.work,self.engine,inference).step("personal","mistral")
        self.assertEqual(result["status"],"sections_waiting")
        self.assertEqual(before,[r["decision"] for r in self.store.snapshot("personal")])
        self.assertIsNone(self.store.section_planning_batch("personal"))
        with self.work.connect() as db:
            self.assertEqual(db.execute("SELECT MAX(lease) FROM hybrid_tasks").fetchone()[0],0)
    def test_new_reset_archives_categories_and_progress_and_recent_cutoff_is_durable(self):
        parent=self.classify_parent()
        life=MailLifecycleStore(self.store);life.initialize()
        old=self.store.rebuild("personal")
        result=FreshOrganizationStore(self.store).start("personal",restart_from=old,keep_recent_days=3)
        self.assertEqual(result["reset"],4)
        self.assertEqual({c["id"] for c in self.store.catalog("personal")},{"other"})
        rows=self.store.snapshot("personal")
        self.assertTrue(all(r["decision"]["category_id"]=="other" for r in rows))
        self.assertTrue(all(not (r.get("semantic") or {}).get("understood") for r in rows))
        with self.store.connect() as db:
            baseline=db.execute("SELECT * FROM mailbox_baselines WHERE id=?",(result["id"],)).fetchone()
            self.assertAlmostEqual(baseline["recent_cutoff_ms"],(time.time()-3*86400)*1000,delta=3000)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM organization_rebuild_before WHERE reset_id=?",(result["id"],)).fetchone()[0],4)

    def test_recent_window_keeps_recent_and_arrivals_new_but_settles_old_done(self):
        self.classify_parent()
        life=MailLifecycleStore(self.store);life.initialize()
        with self.store.connect() as db,db:
            db.execute("CREATE TABLE IF NOT EXISTS sync_runtime(account_id TEXT PRIMARY KEY,lease REAL)")
            for i in range(4):
                db.execute("UPDATE messages SET internal_date_ms=? WHERE account_id='personal' AND message_id=?",
                    (int((time.time()+(-10*86400 if i==0 else -86400 if i==1 else 86400))*1000),"personal-"+str(i)))
                db.execute("INSERT OR REPLACE INTO local_message_state(account_id,message_id,state) VALUES('personal',?,'done')",("personal-"+str(i),))
        fresh=FreshOrganizationStore(self.store).start("personal",restart_from=self.store.rebuild("personal"),keep_recent_days=3)
        self.classify_parent()
        life.tick("personal")
        with self.store.connect() as db:
            states=dict(db.execute("SELECT message_id,state FROM local_message_state WHERE account_id='personal'"))
        self.assertEqual(states["personal-0"],"done")
        self.assertEqual(states["personal-1"],"new")
        self.assertEqual(states["personal-2"],"new")
        self.assertEqual(states["personal-3"],"new")
        self.assertEqual(life.tick("personal")["changed"],0)

    def test_display_rename_preserves_identity_scope_membership_and_saved_decision(self):
        parent=self.classify_parent()
        expected=next(c for c in self.store.model_catalog("personal",include_observed=False) if c["id"]==parent)
        rows=self.store.snapshot("personal")
        before=[r["decision"] for r in rows]
        self.store.retitle_discovered_category("personal",expected,"Travel & Journeys","Clearer title for the same approved scope",rows,
            dict(provider="mistral",model=self.cap.model,version=VERSION))
        actual=next(c for c in self.store.model_catalog("personal",include_observed=False) if c["id"]==parent)
        self.assertEqual(actual["purpose"],expected["purpose"])
        self.assertEqual(actual["name"],"Travel & Journeys")
        self.assertEqual(before,[r["decision"] for r in self.store.snapshot("personal")])
        for row in rows:
            self.assertEqual(direct_review.target(row["semantic"],self.store.model_catalog("personal")),parent)
        with self.assertRaises(ValueError):
            self.store.retitle_discovered_category("university",actual,"Other title","Not owner",rows,{})


class SectionContractTests(unittest.TestCase):
    def group(self):
        return dict(target_id=None,name="Evidence group",scope="Shared useful purpose",reason="Different from every existing purpose",
          compared_ids=[],
          members=[dict(id="m"+str(i),source_id="m"+str(i)+":excerpt:0") for i in range(3)])
    def validate(self,group,siblings=()):
        aliases={"m"+str(i):{} for i in range(3)}
        summaries=[dict(id=a,excerpt="Grounded synthetic evidence") for a in aliases]
        return validate(json.dumps(dict(groups=[group],parent_name=None,rename_reason=None)),aliases,siblings,summaries)
    def test_distinct_evidence_and_complete_sibling_comparison(self):
        self.assertEqual(len(self.validate(self.group())),1)
        for mutate in (
            lambda g:g["members"][1].update(id="m0"),
            lambda g:g["members"][0].update(source_id="m2:excerpt:0"),
            lambda g:g["members"][0].update(source_id="m0:history_context:0")):
            group=self.group();mutate(group)
            with self.assertRaises(ValueError):self.validate(group)
        with self.assertRaises(ValueError):self.validate(self.group(),[dict(id="existing",name="Another group")])
    def test_reuse_accepts_one_message_but_creation_still_requires_three(self):
        group=self.group();group.update(members=[dict(id="m0",source_id="m0:excerpt:0")])
        with self.assertRaises(ValueError):self.validate(group)
        group.update(target_id="existing",compared_ids=["existing"])
        self.assertEqual(len(self.validate(group,[dict(id="existing",name=group["name"])])),1)

    def test_same_name_requires_explicit_reuse_and_unknown_target_is_rejected(self):
        group=self.group();group["compared_ids"]=["existing"]
        siblings=[dict(id="existing",name=group["name"])]
        with self.assertRaises(ValueError):self.validate(group,siblings)
        group["target_id"]="existing";self.assertEqual(len(self.validate(group,siblings)),1)
        group["target_id"]="another-account"
        with self.assertRaises(ValueError):self.validate(group,siblings)


class CollectionProofPersistenceTests(unittest.TestCase):
    setUp=fixture.DirectReviewTests.setUp
    def proof(self,**changes):
        from email_agent.application.section_planning import VERSION,SYSTEM,SCHEMA
        from email_agent.application.semantic_mail import digest
        from email_agent.infrastructure.database.qualification_store import SQLiteQualificationStore
        from types import SimpleNamespace
        proof=dict(scope="collection_sections",passed=True,language="en",contract=digest([VERSION,SYSTEM,SCHEMA]),
            model_fingerprint=self.cap.fingerprint,credential_revision=self.work.credential_revision(self.cap.provider),
            verified_at=time.time())
        proof.update(changes)
        with self.work.connect() as db,db:
            db.execute("INSERT INTO hybrid_evaluations(provider,model,fingerprint,result) VALUES(?,?,?,?)",
                (self.cap.provider,self.cap.model,self.cap.fingerprint,json.dumps(proof)))
        port=SimpleNamespace(hybrid=self.work,cases=[])
        return SQLiteQualificationStore.taxonomy_proofs(port,self.cap)
    def test_current_independent_role_survives_startup_certificate_reactivation(self):
        cap=self.proof()
        self.assertEqual(cap.task_quality["en"]["collection_sections"],1.0)
        self.assertTrue(self.work.collection_qualified(cap,("en",)))
    def test_expired_or_different_contract_does_not_survive_reactivation(self):
        cap=self.proof(verified_at=time.time()-8*86400)
        self.assertNotIn("collection_sections",cap.task_quality.get("en",{}))
        cap=self.proof(contract="obsolete-contract")
        self.assertNotIn("collection_sections",cap.task_quality.get("en",{}))
