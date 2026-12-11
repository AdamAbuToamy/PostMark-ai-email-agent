"""Independent scoring, task routing, context and privacy regression tests."""
import json
import unittest
from copy import deepcopy
from dataclasses import replace
from importlib.resources import files
from unittest.mock import Mock
from email_agent.application import direct_review, primary_classification
from email_agent.application.classification_context import enrich,REASONING
from email_agent.application.purpose_quality import validate_dataset,request,score,summarize,paired_report
from email_agent.application.evidence_references import spans
from email_agent.application.hybrid_ai import ModelCapability,ModelRouter
from email_agent.infrastructure.database.decision_observatory import SQLiteDecisionObservatory
import test_direct_review as fixture


class QualityOracleTests(unittest.TestCase):
    def setUp(self):
        self.dataset=json.loads(files("email_agent.resources").joinpath("purpose_quality.json").read_text())
        self.cases=validate_dataset(self.dataset)

    def predictions(self,cases,summaries):
        result=[]
        for i,c in enumerate(cases):
            domain=c["expected_domains"][0] if c["expected_domains"] else None
            source=next(id for id,field,text in spans(summaries[i]) if field=="excerpt" and text.strip())
            result.append(dict(id="m"+str(i),category_id=domain,category_name=domain.title() if domain else None,
                category_scope="Purpose of this supplied root" if domain else None,needs_review=c["expected_review"],
                category_domain=domain,compared_category=domain.title() if domain else None,category_relation="equivalent" if domain else "unrelated",category_reason="Synthetic purpose of the supplied existing root",section_name=c["expected_section"],primary_intent="Synthetic expected purpose",
                confidence=.95 if domain else .5,evidence=[dict(source_id=source)]))
        return dict(frames=result,changes=[])

    def test_full_multilingual_family_disjoint_dataset(self):
        self.assertEqual(len(self.cases),96)
        self.assertEqual({l:sum(c["language"]==l for c in self.cases) for l in ("ar","en","he")},{"ar":32,"en":32,"he":32})
        dev={c["family"] for c in self.cases if c["split"]=="development"}
        hold={c["family"] for c in self.cases if c["split"]=="holdout"}
        self.assertEqual(len(dev),16);self.assertEqual(len(hold),16);self.assertFalse(dev&hold)

    def test_family_leakage_and_duplicate_ids_rejected(self):
        value=deepcopy(self.dataset);value["cases"][1]["id"]=value["cases"][0]["id"]
        with self.assertRaises(ValueError):validate_dataset(value)
        value=deepcopy(self.dataset)
        target=next(c for c in value["cases"] if c["family"]==value["cases"][0]["family"] and c["id"]!=value["cases"][0]["id"])
        target["split"]="holdout" if target["split"]=="development" else "development"
        with self.assertRaises(ValueError):validate_dataset(value)

    def test_provider_input_contains_no_oracle_or_split(self):
        summaries,data,schema=request(self.cases[:8])
        encoded=json.dumps(data)
        for key in ("expected_domains","expected_review","expected_section","holdout","development","label_origin"):
            self.assertNotIn(key,encoded)
        self.assertEqual(len(summaries),8)

    def test_scorer_counts_errors_independently_instead_of_agreeing_with_prediction(self):
        cases=self.cases[:8];summaries,_,_=request(cases)
        prediction=self.predictions(cases,summaries)
        perfect=score(cases,json.dumps(prediction),summaries)
        self.assertEqual(sum(r["domain"] for r in perfect),8)
        prediction["frames"][0].update(category_id="promotions",category_domain="promotions")
        changed=score(cases,json.dumps(prediction),summaries)
        self.assertEqual(sum(r["domain"] for r in changed),7)
        prediction["frames"][1]["evidence"]=[dict(source_id="invented")]
        self.assertFalse(score(cases,json.dumps(prediction),summaries)[1]["grounded"])

    def test_valid_subject_plus_current_body_references_remain_grounded(self):
        cases=self.cases[:1];summaries,_,_=request(cases)
        prediction=self.predictions(cases,summaries)
        subject=next(id for id,field,text in spans(summaries[0]) if field=="subject")
        prediction["frames"][0]["evidence"].append(dict(source_id=subject))
        self.assertTrue(score(cases,json.dumps(prediction),summaries)[0]["grounded"])
        prediction["frames"][0]["evidence"]=[dict(source_id=subject)]
        self.assertFalse(score(cases,json.dumps(prediction),summaries)[0]["grounded"])

    def test_malformed_and_nonfinite_output_is_not_good_schema(self):
        cases=self.cases[:1];summaries,_,_=request(cases)
        prediction=self.predictions(cases,summaries);prediction["frames"][0]["confidence"]=float("nan")
        self.assertFalse(score(cases,json.dumps(prediction),summaries)[0]["schema"])
        self.assertFalse(score(cases,"not json",summaries)[0]["schema"])

    def test_partial_or_cross_model_comparison_cannot_claim_improvement(self):
        case=self.cases[:1];summaries,_,_=request(case)
        outcomes=score(case,json.dumps(self.predictions(case,summaries)),summaries)
        base=dict(batch="b",provider="groq",model="x",fingerprint="v",outcomes=outcomes)
        rows=[dict(base,variant="baseline"),dict(base,variant="candidate")]
        self.assertTrue(paired_report(rows,[case[0]["id"]])["comparison_valid"])
        self.assertFalse(paired_report(rows,[c["id"] for c in self.cases])["comparison_valid"])
        rows[1]["model"]="another"
        self.assertFalse(paired_report(rows,[case[0]["id"]])["comparison_valid"])

    def test_context_retains_rejections_without_mutating_input(self):
        data={"rejected_categories":[{"name":"old","reason":"wrong purpose"}],"messages":[]}
        enriched=enrich(data,"review")
        self.assertEqual(enriched["rejected_categories"],data["rejected_categories"])
        self.assertNotIn("decision_context",data)
        self.assertEqual(enriched["decision_context"]["task_role"],"review")
        self.assertIn(REASONING,direct_review.CANDIDATE_SYSTEM)
        self.assertNotIn(REASONING,direct_review.SYSTEM)
        self.assertNotIn(REASONING,primary_classification.SYSTEM)
        self.assertIn(REASONING,primary_classification.CANDIDATE_SYSTEM)
        self.assertEqual(direct_review.VERSION,"direct-review-1")


class RoleRoutingTests(unittest.TestCase):
    def router(self,models,load=None):
        registry=Mock()
        registry.candidates.return_value=models;registry.healthy.return_value=True
        registry.capacity.return_value=True;registry.role_load.return_value=load or {}
        return ModelRouter(registry)

    def model(self,name="x",**kwargs):
        return ModelCapability("groq",name,64000,structured=True,validated=True,free=True,
            quality={"en":1,"ar":1},**kwargs)

    def test_primary_score_does_not_authorize_taxonomy_or_sections(self):
        m=self.model()
        self.assertTrue(self.router([m]).select("personal","en",100))
        for task in ("taxonomy","section_proposal","document","workflow"):
            self.assertEqual(self.router([m]).select("personal","en",100,complexity=task),[])

    def test_each_structural_task_requires_its_own_measurement(self):
        m=self.model(task_quality={"en":{"taxonomy":1,"section_proposal":0}})
        self.assertTrue(self.router([m]).select("personal","en",100,complexity="taxonomy"))
        self.assertFalse(self.router([m]).select("personal","en",100,complexity="section_proposal"))

    def test_explicit_review_failure_or_missing_language_is_not_bypassed(self):
        for scores in ({"en":{"review":.4}},{"en":{"review":1}},{"en":{"review":"bad"}}):
            m=self.model(task_quality=scores)
            self.assertFalse(self.router([m]).select("personal",("en","ar"),100,complexity="review"))

    def test_role_latency_and_load_rank_eligible_models(self):
        slow=self.model("slow",latency=30);fast=self.model("fast",latency=2)
        self.assertEqual(self.router([slow,fast]).select("personal","en",100)[0].model,"fast")
        load={("groq","fast"):dict(mean_seconds=2,recent_requests=100)}
        self.assertEqual(self.router([slow,fast],load).select("personal","en",100)[0].model,"slow")


class DecisionTraceTests(unittest.TestCase):
    def setUp(self):
        self.base=fixture.DirectReviewTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.view=SQLiteDecisionObservatory(self.base.work.path)

    def test_attempt_to_route_to_validation_link_and_private_payload_exclusion(self):
        self.base.step()
        with self.base.work.connect() as db:
            id=db.execute("SELECT m.message_id FROM hybrid_attempt_messages m JOIN semantic_frames f USING(account_id,message_id) WHERE m.account_id=? AND json_extract(f.payload,'$.understood')=1 ORDER BY m.attempt_id DESC LIMIT 1",("personal",)).fetchone()[0]
        result=self.view.trace("personal",id)
        self.assertTrue(result["attempts"])
        attempt=result["attempts"][0]
        self.assertTrue(attempt["trace_id"].startswith("decision-"))
        self.assertEqual(attempt["route"]["task_role"],"review")
        self.assertTrue(attempt["historical_detail_complete"])
        encoded=json.dumps(result)
        self.assertNotIn('"frames"',encoded)
        self.assertNotIn('"body"',encoded)

    def test_context_header_is_not_reported_as_analyzed_message(self):
        self.base.step()
        with self.base.work.connect() as db:
            row=db.execute("""SELECT m.message_id FROM hybrid_attempt_messages m
                LEFT JOIN semantic_frames f USING(account_id,message_id)
                WHERE m.account_id='personal' AND COALESCE(json_extract(f.payload,'$.understood'),0)!=1
                ORDER BY m.attempt_id DESC LIMIT 1""").fetchone()
        self.assertIsNotNone(row)
        attempt=self.view.trace("personal",row[0])["attempts"][0]
        self.assertEqual(attempt["validation"]["scope"],"unknown")
        self.assertFalse(attempt["historical_detail_complete"])

    def test_cross_account_and_unknown_message_denied(self):
        with self.assertRaises(LookupError):self.view.trace("university","not-owned")
        with self.assertRaises(ValueError):self.view.audit("unknown")

    def test_inventory_covers_complete_population_without_claiming_gold_accuracy(self):
        before=self.view.audit("personal")
        self.assertEqual(before["total_messages"],4)
        self.assertEqual(before["production_accuracy"],"not measured without independently reviewed labels")
        self.base.step()
        self.assertEqual(self.view.audit("personal")["total_messages"],4)

    def test_trace_legacy_missing_fields_is_explicit_not_fabricated(self):
        self.base.step()
        with self.base.work.connect() as db:
            id=db.execute("SELECT message_id FROM hybrid_attempt_messages ORDER BY attempt_id DESC LIMIT 1").fetchone()[0]
            db.execute("DELETE FROM hybrid_events WHERE event='routing_selected'")
        value=self.view.trace("personal",id)
        self.assertFalse(value["attempts"][0]["historical_detail_complete"])

    def test_raw_model_response_and_unknown_usage_fields_never_returned(self):
        self.base.step()
        with self.base.work.connect() as db:
            attempt,id=db.execute("SELECT attempt_id,message_id FROM hybrid_attempt_messages ORDER BY attempt_id DESC LIMIT 1").fetchone()
            db.execute("UPDATE hybrid_responses SET response='PRIVATE RESPONSE MUST NOT LEAK' WHERE attempt_id=?",(attempt,))
            db.execute("UPDATE hybrid_attempts SET usage=? WHERE id=?",(json.dumps({"private_body":"PRIVATE BODY MUST NOT LEAK","prompt_tokens":2,"trace_id":"PRIVATE TRACE MUST NOT LEAK"}),attempt))
        value=json.dumps(self.view.trace("personal",id))
        self.assertNotIn("PRIVATE",value)
        self.assertIn('"prompt_tokens": 2',value)


from test_batch3 import Base
class QualityApiTests(Base):
    def test_read_only_quality_and_trace_validate_mailbox_and_identity(self):
        from fastapi.testclient import TestClient
        from email_agent.api.app import create_app
        app=create_app(self.messages,gmail_gateway=Mock(),chat_model_factory=lambda:Mock())
        with TestClient(app,client=("127.0.0.1",1234)) as api:
            self.assertEqual(api.get("/api/classification-quality/personal").json()["total_messages"],3)
            self.assertEqual(api.get("/api/classification-quality/not-owned").status_code,400)
            self.assertEqual(api.get("/api/decision-traces/personal/same").status_code,200)
            self.assertEqual(api.get("/api/decision-traces/personal/does-not-exist").status_code,404)
            self.assertEqual(api.get("/api/decision-traces/personal/"+("x"*257)).status_code,422)
            self.assertEqual(api.get("/api/decision-traces/unknown/same").status_code,400)

class SectionCapabilityTests(unittest.TestCase):
    def setUp(self):
        from email_agent.application.classification_context import retain_or_defer_section
        self.guard=retain_or_defer_section
        self.model=ModelCapability("groq","fixture",64000,structured=True,validated=True,free=True,quality={"en":1})
        self.catalog=[dict(id="root",kind="root",semantic_family="notifications")]
    def frame(self,label):
        return dict(understood=True,suggested_category_id="root",attributes=dict(section_name=label,category_domain="notifications"))

    def test_unqualified_model_keeps_primary_but_defers_novel_section(self):
        frame=self.frame("Yet another renewal label")
        self.guard(frame,self.model,("en",),[],self.catalog)
        self.assertTrue(frame["understood"])
        self.assertEqual(frame["suggested_category_id"],"root")
        self.assertNotIn("section_name",frame["attributes"])
        self.assertTrue(frame["section_review_required"])

    def test_existing_scoped_label_reused_without_inventing_new_group(self):
        frame=self.frame(" subscription MANAGEMENT ")
        vocabulary=[dict(category_id="root",id="published-section",name="Subscription management",support=10)]
        self.guard(frame,self.model,("en",),vocabulary,self.catalog)
        self.assertEqual(frame["attributes"]["section_name"],"Subscription management")
        self.assertNotIn("section_review_required",frame)

    def test_same_name_from_other_parent_is_not_reused(self):
        frame=self.frame("Management")
        self.guard(frame,self.model,("en",),[dict(category_id="other-root",name="Management")],self.catalog)
        self.assertTrue(frame["section_review_required"])

    def test_qualified_section_model_may_propose_a_novel_label(self):
        frame=self.frame("New meaningful purpose")
        model=replace(self.model,task_quality={"en":{"section_proposal":.95}})
        self.guard(frame,model,("en",),[],self.catalog)
        self.assertNotIn("section_name",frame["attributes"])
        self.assertEqual(frame["proposed_section_name"],"New meaningful purpose")
        self.assertTrue(frame["section_review_required"])


class EvaluationBudgetTests(unittest.TestCase):
    setUp=fixture.DirectReviewTests.setUp
    def test_explicit_input_scope_does_not_expand_existing_scope_or_allow_mail(self):
        self.work.synthetic_scope("bounded-eval","personal",self.cap,input_bound=20000)
        self.work.synthetic_scope("bounded-eval","personal",self.cap,input_bound=60000)
        with self.work.connect() as db:
            self.assertEqual(db.execute("SELECT input_cap FROM hybrid_synthetic_scopes WHERE id='bounded-eval'").fetchone()[0],20000)
        with self.assertRaises(ValueError):
            self.work.reserve("personal",self.cap,"bad",[],21000,100,synthetic_scope="bounded-eval")
        with self.assertRaises(ValueError):
            self.work.reserve("personal",self.cap,"private",["mail"],1000,100,synthetic_scope="bounded-eval")

class VocabularyBalanceTests(unittest.TestCase):
    def test_frequent_parent_cannot_hide_another_parents_entire_vocabulary(self):
        from email_agent.infrastructure.database.semantic_organizer_store import SQLiteSemanticOrganizerStore
        class Port:
            def model_catalog(self,account,*,include_observed):
                if account!="personal":return []
                return [dict(id="published-"+str(i),kind="section",parent_id="dominant" if i<90 else "small",
                             name="Group "+str(i),purpose="Verified reusable purpose") for i in range(91)]
        labels=SQLiteSemanticOrganizerStore.section_vocabulary(Port(),"personal")
        self.assertEqual(len(labels),91)
        self.assertTrue(any(row["category_id"]=="small" for row in labels))
        self.assertTrue(all(row["id"].startswith("published-") for row in labels))
        self.assertEqual(SQLiteSemanticOrganizerStore.section_vocabulary(Port(),"university"),[])



class RoleHistoryIsolationTests(unittest.TestCase):
    setUp=fixture.DirectReviewTests.setUp
    def test_synthetic_evaluation_latency_does_not_contaminate_primary_load(self):
        import time
        with self.work.connect() as db:
            for key,seconds in (("production-fixture",1),("quality-pair:fixture",99)):
                db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,input_bound,output_bound,status,usage,seconds,created_at) VALUES(?,?,?,?,?,?,'done',?,?,?)",
                    ("personal",self.cap.provider,self.cap.model,key,10,10,json.dumps({"task_role":"primary"}),seconds,time.time()))
        load=self.work.role_load("personal","primary")
        self.assertEqual(load[(self.cap.provider,self.cap.model)]["mean_seconds"],1)
        self.assertEqual(self.work.role_load("university","primary"),{})

    def test_usage_filter_groups_and_rows_share_the_task_role(self):
        import time
        from email_agent.infrastructure.database.usage_report import report
        now=time.time()
        with self.work.connect() as db:
            for key,usage in (("production-role",{"purpose":"production","task_role":"review"}),("quality-pair:failed",{})):
                db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,input_bound,output_bound,status,usage,created_at) VALUES(?,?,?,?,?,?,'failed',?,?)",
                    ("personal",self.cap.provider,self.cap.model,key,10,10,json.dumps(usage),now))
        for role in ("review","quality_evaluation"):
            value=report(self.work,start=now-10,end=now+1,task=role)
            self.assertEqual(value["summary"]["requests"],1)
            self.assertEqual(value["records"][0]["task"],role)
            self.assertTrue(all(row["task"]==role for row in value["groups"]))
