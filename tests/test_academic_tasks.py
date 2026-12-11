"""Model-derived academic tasks and autonomous evidence-based group discovery."""
import unittest
from types import SimpleNamespace
from email_agent.application.academic_metadata import grounded_attributes
from email_agent.application.message_records import records
from email_agent.application.section_discovery import VerifiedSectionDiscovery
from email_agent.application.semantic_mail import SEMANTIC_VERSION
import test_automatic_sections_policy as fixture

class AcademicTaskRecordsTests(unittest.TestCase):
    def row(self,body,id="m"):
        return dict(account_id="university",message_id=id,body=body,content_complete=True)
    def frame(self,attrs,document="assignment",qualified=True):
        return dict(understood=True,quality_verified=True,document_quality_verified=qualified,
            source="model-fixture",attributes=attrs,dimensions=dict(primary_category="education",document_type=document))
    def test_hebrew_two_tasks_same_course_keep_distinct_identities(self):
        found=[]
        for number in ("1","2"):
            body="קורס 20441: מטלה "+number+" להגשה עד 12/11/2026."
            attrs=dict(course_id="20441",assignment_id=number,assignment_due="12/11/2026")
            items=records(self.row(body,number),self.frame(attrs))
            task=next(i for i in items if i["kind"]=="academic_task")
            self.assertEqual(task["fields"]["course_id"],"20441")
            self.assertEqual(task["fields"]["assignment_id"],number)
            found.append(task)
        self.assertNotEqual(found[0]["key"],found[1]["key"])
    def test_same_task_followup_keeps_identity_and_course_separates_tasks(self):
        attrs=dict(course_id="20441",assignment_id="1")
        a=next(i for i in records(self.row("20441 מטלה 1","a"),self.frame(attrs)) if i["kind"]=="academic_task")
        b=next(i for i in records(self.row("20441 מטלה 1","b"),self.frame(attrs)) if i["kind"]=="academic_task")
        c=next(i for i in records(self.row("20442 מטלה 1"),self.frame(dict(course_id="20442",assignment_id="1"))) if i["kind"]=="academic_task")
        self.assertEqual(a["key"],b["key"]);self.assertNotEqual(a["key"],c["key"])
    def test_announcements_advertisements_and_unqualified_metadata_do_not_make_tasks(self):
        attrs=dict(course_id="20441",assignment_id="1")
        for doc,qualified in (("course_notice",True),("promotion",True),("assignment",False)):
            self.assertFalse(any(i["kind"]=="academic_task" for i in records(self.row("20441 מטלה 1"),self.frame(attrs,doc,qualified))))
    def test_invented_or_quoted_course_and_deadline_are_not_attached(self):
        body="מטלה חדשה.\n\nOn Monday wrote:\nקורס 20441 עד 12/11/2026"
        attrs=dict(course_id="20441",assignment_due="12/11/2026")
        self.assertEqual(grounded_attributes(body,attrs),{})
        self.assertEqual(grounded_attributes("קורס 20441",dict(course_id="20441",assignment_id="invented")),{"course_id":"20441"})

class AcademicSectionDiscoveryTests(unittest.TestCase):
    setUp=fixture.AutomaticSectionsTests.setUp
    evidence=fixture.AutomaticSectionsTests.evidence
    prepare=fixture.AutomaticSectionsTests.prepare
    seed=fixture.AutomaticSectionsTests.seed
    add=fixture.AutomaticSectionsTests.add
    service=fixture.AutomaticSectionsTests.service
    def test_model_document_meaning_discovers_education_group_without_seeded_name(self):
        service=self.evidence()
        for i in range(4):
            with self.store.connect() as db,db:
                db.execute("UPDATE message_category_assignments SET category_id='education' WHERE account_id='personal' AND message_id=?",(f"personal-{i}",))
            row=self.store.message_row("personal",f"personal-{i}")
            frame=dict(row["semantic"]);frame.update(suggested_category_id="education",
                dimensions=dict(primary_category="education",document_type="assignment"))
            self.store.put_frame(row,frame,SEMANTIC_VERSION)
        before=[c for c in service.snapshot("personal")["sections"] if c["parent_id"]=="education"]
        result=VerifiedSectionDiscovery(SimpleNamespace(models=lambda:[]),self.engine).step("personal")
        after=[c for c in service.snapshot("personal")["sections"] if c["parent_id"]=="education"]
        self.assertGreaterEqual(result["automatically_published"],1)
        self.assertEqual(len(after),len(before)+1)
        self.assertTrue(any(c["name"].casefold()=="assignment" for c in after))
        VerifiedSectionDiscovery(SimpleNamespace(models=lambda:[]),self.engine).step("personal")
        self.assertEqual(len([c for c in service.snapshot("personal")["sections"] if c["parent_id"]=="education"]),len(after))

class AcademicMetadataIntegrationTests(unittest.TestCase):
    def test_document_analysis_preserves_grounded_task_fields_without_changing_primary(self):
        import test_direct_review as direct
        from unittest.mock import Mock
        from dataclasses import replace
        from email_agent.application.hybrid_metadata import HybridMetadataOrganizer
        from email_agent.application.hybrid_ai import InferenceResult
        test=direct.DirectReviewTests();test.setUp();self.addCleanup(test.doCleanups)
        body="Course CS123. Assignment 2 is due 12/11/2026."
        test.base.messages.record_search_content("personal","personal-0",body,complete=True)
        row=test.store.message_row("personal","personal-0")
        frame=dict(row["semantic"]);frame.update(suggested_category_id="education",understood=True,quality_verified=True,analysis_reason=None,
            document_quality_verified=False,dimensions=dict(primary_category="education",document_type="unknown"))
        test.store.put_frame(row,frame,SEMANTIC_VERSION)
        row=test.store.message_row("personal","personal-0")
        cap=replace(test.cap,task_quality={"en":{"document":1}})
        work=Mock();work.candidates.return_value=[cap];work.dimension_candidates.return_value=[dict(dimension="document",message_id="personal-0",input_fingerprint=row["input_fingerprint"])]
        work.claim_messages.return_value=True;work.excluded.return_value=[]
        inference=Mock();inference.options.return_value=[cap]
        inference.run.return_value=(InferenceResult("{}",cap.provider,cap.model,{},.01),cap)
        evidence=dict(understood=True,quality_verified=True,analysis_reason=None,message_type="assignment",
            dimensions=dict(document_type="assignment"),attributes=dict(course_id="CS123",assignment_id="2",assignment_due="12/11/2026"),
            evidence=[dict(field="excerpt",quote=body)])
        gate=Mock();gate.accept.return_value=({"m0":evidence},[],[])
        result=HybridMetadataOrganizer(work,test.engine,inference,gate).step("personal",cap.provider,30)
        self.assertEqual(result["status"],"metadata_verified")
        saved=test.store.message_row("personal","personal-0")
        self.assertEqual(saved["decision"],row["decision"])
        self.assertEqual(saved["semantic"]["attributes"]["course_id"],"CS123")
        self.assertEqual(saved["semantic"]["attributes"]["assignment_id"],"2")
        self.assertEqual(saved["semantic"]["academic_metadata_version"],"academic-task-1")
        self.assertIn("מטלה",inference.run.call_args.args[3])


class OrganicAcademicMetadataTests(unittest.TestCase):
    def test_model_task_facts_do_not_require_a_fixed_education_category_id(self):
        from test_organic_taxonomy import OrganicTaxonomyTests
        from unittest.mock import Mock
        from dataclasses import replace
        from email_agent.application.hybrid_metadata import HybridMetadataOrganizer
        from email_agent.application.hybrid_ai import InferenceResult
        from email_agent.application.message_records import records
        test=OrganicTaxonomyTests();test.setUp();self.addCleanup(test.doCleanups)
        parent=test.classify_parent() # A model-created ID, never a predefined domain ID.
        body="Course CS123. Assignment 2 is due 12/11/2026."
        test.base.messages.record_search_content("personal","personal-0",body,complete=True)
        row=test.store.message_row("personal","personal-0")
        frame=dict(row["semantic"]);frame.update(suggested_category_id=parent,understood=True,
            quality_verified=True,analysis_reason=None,document_quality_verified=False,
            dimensions=dict(primary_category=parent,document_type="unknown"))
        test.store.put_frame(row,frame,SEMANTIC_VERSION)
        row=test.store.message_row("personal","personal-0")
        cap=replace(test.cap,task_quality={"en":{"document":1}})
        work=Mock();work.candidates.return_value=[cap]
        work.dimension_candidates.return_value=[dict(dimension="document",message_id="personal-0",input_fingerprint=row["input_fingerprint"])]
        work.claim_messages.return_value=True;work.excluded.return_value=[]
        inference=Mock();inference.options.return_value=[cap]
        inference.run.return_value=(InferenceResult("{}",cap.provider,cap.model,{},.01),cap)
        evidence=dict(understood=True,quality_verified=True,analysis_reason=None,message_type="assignment",
            dimensions=dict(document_type="assignment"),attributes=dict(course_id="CS123",assignment_id="2",assignment_due="12/11/2026"),
            evidence=[dict(field="excerpt",quote=body)])
        gate=Mock();gate.accept.return_value=({"m0":evidence},[],[])
        result=HybridMetadataOrganizer(work,test.engine,inference,gate).step("personal",cap.provider,30)
        self.assertEqual(result["status"],"metadata_verified")
        saved=test.store.message_row("personal","personal-0")
        self.assertEqual(saved["decision"],row["decision"])
        self.assertEqual(saved["semantic"]["attributes"]["course_id"],"CS123")
        tasks=[r for r in records(saved,saved["semantic"]) if r["kind"]=="academic_task"]
        self.assertEqual(len(tasks),1)
        self.assertEqual(tasks[0]["fields"]["assignment_id"],"2")
        self.assertIn("מטלה",inference.run.call_args.args[3])

    def test_verified_task_document_can_request_metadata_under_an_organic_root(self):
        from email_agent.application.academic_metadata import needs_academic_metadata
        frame=dict(quality_verified=True,document_quality_verified=True,
            dimensions=dict(primary_category="sem_discovered_learning",document_type="assignment"))
        self.assertTrue(needs_academic_metadata(frame))
        frame["academic_metadata_version"]="academic-task-1"
        self.assertFalse(needs_academic_metadata(frame))
