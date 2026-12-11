"""Section evidence cannot strand a supported primary; safety is not bypassed."""
import json,unittest
from unittest.mock import Mock
import test_hybrid_ai as fixture
from email_agent.application.canonical_taxonomy import CanonicalTaxonomy
from email_agent.infrastructure.database.canonical_taxonomy_store import SQLiteCanonicalTaxonomyStore
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.hybrid_ai import ClassificationQualityGate
from email_agent.application.semantic_mail import public_summary

class PrimaryParentTests(unittest.TestCase):
    add=fixture.HybridTests.add
    cap=fixture.HybridTests.cap
    def setUp(self):
        fixture.HybridTests.setUp(self)
        taxonomy=SQLiteCanonicalTaxonomyStore(self.path,self.root/'data/categories.db');taxonomy.initialize()
        service=CanonicalTaxonomy(taxonomy);service.migrate(service.preview()['id'])
        self.store.local_policy('personal',True,True,'Synthetic consent')

    def prepare(self,subject='Professional discussion',body='We would like to discuss a professional collaboration with you.'):
        self.add('pending',subject);self.messages.record_search_content('personal','pending',body,complete=True)
        row=self.store.message_row('personal','pending');summary=public_summary(row,'m0','full')
        raw=dict(id='m0',category_id='job_applications',primary_intent='Professional correspondence',message_type='correspondence',status=None,entity=None,sensitivities=['personal'],confidence=.98,evidence=[dict(field='excerpt',quote=summary['excerpt'])],attributes=[],related_ids=[])
        frames,_,issues=ClassificationQualityGate().accept(json.dumps(dict(frames=[raw],changes=[])),[summary],{'m0':row},self.store.model_catalog('personal'),self.cap('mistral'),primary_any_language=True)
        self.assertFalse(issues)
        return row,summary,frames

    def test_unproven_application_section_keeps_career_primary_without_applied_status(self):
        row,summary,frames=self.prepare()
        result=self.engine.apply_validated('personal',{'m0':row},[summary],frames,[],'mistral')
        self.assertEqual(result['assigned'],1)
        after=self.store.message_row('personal','pending')
        self.assertEqual(after['decision']['category_id'],'career')
        self.assertTrue(after['semantic']['section_unresolved'])
        self.assertIsNone(after['semantic']['status']);self.assertNotIn('application_context',after['semantic']['attributes'])
        self.assertFalse(after['semantic']['analysis_reason'])
        again=self.engine.apply_validated('personal',{'m0':after},[summary],frames,[],'mistral')
        self.assertEqual(again['assigned'],0)

    def test_parent_projection_does_not_override_grounded_security_or_advertisement(self):
        for subject,body in [('Verify identity','Use verification code 123456 to verify your identity.'),('Jobs for you','Apply now to explore the jobs available on our portal.')]:
            with self.subTest(subject=subject):
                row,summary,frames=self.prepare(subject,body)
                before=row['decision']['category_id']
                self.engine.apply_validated('personal',{'m0':row},[summary],frames,[],'mistral')
                self.assertEqual(self.store.message_row('personal','pending')['decision']['category_id'],before)

    def test_manual_choice_is_never_projected(self):
        row,summary,frames=self.prepare();self.classifier.manual('personal','pending','people','Synthetic manual choice')
        row=self.store.message_row('personal','pending')
        self.engine.apply_validated('personal',{'m0':row},[summary],frames,[],'mistral')
        self.assertEqual(self.store.message_row('personal','pending')['decision']['category_id'],'people')

    def test_primary_prompt_only_offers_roots_and_other(self):
        row,_,_=self.prepare();agent=HybridOrganizer(self.hybrid,self.engine,Mock())
        _,data,_,_,_=agent.inputs('personal',row,self.store.model_catalog('personal'))
        self.assertIn('career',{c['id'] for c in data['catalog']})
        self.assertNotIn('job_applications',{c['id'] for c in data['catalog']})
        self.assertTrue(all(c['id'] in self.store.root_ids('personal')|{'other'} for c in data['catalog']))
