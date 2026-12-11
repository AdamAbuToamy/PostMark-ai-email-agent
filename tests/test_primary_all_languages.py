"""Primary categories are script-independent; consent and rich-task gates remain."""
import json,time,unittest
from dataclasses import replace
from unittest.mock import Mock
import test_hybrid_ai as fixture
from email_agent.application.hybrid_ai import ModelRouter,ClassificationQualityGate,InferenceResult
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.semantic_mail import public_summary

class PrimaryAllLanguagesTests(unittest.TestCase):
    setUp=fixture.HybridTests.setUp
    add=fixture.HybridTests.add
    cap=fixture.HybridTests.cap

    def test_all_scripts_can_use_proven_primary_without_fabricating_scores(self):
        model=replace(self.cap('mistral'),quality={'en':.95},task_quality={'en':{'document':1}})
        self.hybrid.register(model,time.time()+86400)
        for languages in [('ar',),('he',),('en','ar','he'),('other',)]:
            self.assertTrue(ModelRouter(self.hybrid).select('personal',languages,100))
            self.assertFalse(ModelRouter(self.hybrid).select('university',languages,100))
            self.assertFalse(ModelRouter(self.hybrid).select('personal',languages,100,complexity='document'))
        self.assertEqual(model.quality,{'en':.95})

    def test_grounded_primary_records_unmeasured_language_without_workflow_authority(self):
        model=replace(self.cap('mistral'),quality={'en':.95},task_quality={'en':{'document':1}})
        row=dict(account_id='personal',message_id='fixture',subject='הודעה',sender='fixture@example.invalid',headers={},body='שלום זוהי הודעה על תוכנית הלימודים החדשה.',labels=[],content_complete=True,decision={})
        summary=public_summary(row,'m0','full')
        frame=dict(id='m0',category_id='university',primary_intent='לימודים',message_type='academic_notice',status=None,entity=None,sensitivities=[],confidence=.98,evidence=[dict(field='excerpt',quote='תוכנית הלימודים החדשה')],attributes=[],related_ids=[])
        raw=json.dumps(dict(frames=[frame],changes=[]))
        gate=ClassificationQualityGate()
        strict,_,_=gate.accept(raw,[summary],{'m0':row},[dict(id='university')],model)
        self.assertFalse(strict['m0']['quality_verified'])
        frames,_,issues=gate.accept(raw,[summary],{'m0':row},[dict(id='university')],model,primary_any_language=True)
        self.assertFalse(issues);actual=frames['m0']
        self.assertTrue(actual['quality_verified']);self.assertTrue(actual['understood'])
        self.assertEqual(actual['quality_basis'],'primary_cross_language_policy')
        self.assertIsNone(actual['measured_language_quality'])
        self.assertFalse(actual['document_quality_verified']);self.assertFalse(actual['taxonomy_quality_verified'])
        self.assertIn('personal',actual['sensitivities'])

    def test_provider_lane_uses_its_own_candidate_even_when_another_ranks_first(self):
        first=self.cap('gemini',.99);second=self.cap('mistral',.95)
        self.store.local_policy('personal',True,True,'Synthetic consent')
        self.add('candidate','Fixture newsletter')
        self.messages.record_search_content('personal','candidate','A complete current newsletter message.',complete=True)
        self.hybrid.reconcile_other('personal')
        provider=Mock()
        raw=json.dumps(dict(frames=[dict(id='m0',category_id='promotions',primary_intent='Newsletter',message_type='newsletter',status=None,entity=None,sensitivities=['promotional'],confidence=.98,evidence=[dict(field='excerpt',quote='A complete current newsletter message.')],attributes=[],related_ids=[])],changes=[]))
        provider.analyze.return_value=InferenceResult(raw,second.provider,second.model,{},.01)
        agent=HybridOrganizer(self.hybrid,self.engine,lambda _:provider)
        result=agent.step('personal',provider='mistral',preflight=False)
        provider.analyze.assert_called_once();self.assertEqual(result['provider'],'mistral')
        self.assertEqual(self.store.message_row('personal','candidate')['decision']['category_id'],'promotions')

    def test_primary_gate_honors_exact_role_score_and_keeps_negative_overrides(self):
        row=dict(account_id='personal',message_id='role-control',subject='Control',sender='fixture@example.invalid',headers={},body='An evidenced current message.',content_complete=True,decision=dict(category_id='other',source='automatic'))
        summary=public_summary(row,'m0','full');raw=json.dumps(dict(frames=[dict(id='m0',category_id='university',primary_intent='Current information',message_type='notice',status=None,entity=None,sensitivities=[],confidence=.99,evidence=[],attributes=[],related_ids=[])],changes=[]))
        # Use the fixture's own grounded body rather than any runtime routing rule.
        value=json.loads(raw)
        for item in value['frames']:item['evidence']=[dict(field='excerpt',quote='An evidenced current message.')]
        raw=json.dumps(value)
        model=replace(self.cap('mistral'),quality={},task_quality={'en':{'review':.97,'primary':.2}})
        gate=ClassificationQualityGate()
        frames,_,_=gate.accept(raw,[summary],{'m0':row},[dict(id='university')],model,primary_any_language=True,primary_role='review')
        self.assertTrue(frames['m0']['quality_verified']);self.assertEqual(frames['m0']['quality_score'],.97)
        frames,_,_=gate.accept(raw,[summary],{'m0':row},[dict(id='university')],model,primary_any_language=True,primary_role='primary')
        self.assertFalse(frames['m0']['quality_verified'])
