"""Task-specific readiness preserves raw failures and strengthens local safety."""
import json,unittest
from dataclasses import replace
from email_agent.domain.canonical_taxonomy import required_sensitivities
from email_agent.application.qualification_rubric import score_frame,summarize_primary_policy
from email_agent.application.hybrid_ai import ClassificationQualityGate,ModelCapability
from email_agent.application.semantic_mail import public_summary


class PrimaryProtectionTests(unittest.TestCase):
    def test_refund_document_error_does_not_change_correct_finance_primary(self):
        case=dict(id='refund',language='he',subject='Refund',body='Your purchase was refunded.',gold=dict(categories=['bills','orders'],document_type='refund_notice',payment='refunded',sensitivity='financial'))
        raw=dict(category_id='bills',message_type='financial_document',status='refunded',sensitivities=['financial'],entity=None,evidence=[{'field':'excerpt','quote':'refunded'}],attributes=[])
        score=score_frame(case,raw,True,[])
        self.assertTrue(score['primary_category_correct']);self.assertFalse(score['category_correct']);self.assertFalse(score['document_correct']);self.assertFalse(score['correct'])

    def test_runtime_adds_required_protection_without_promotional_authority(self):
        row=dict(account_id='personal',message_id='m',subject='Schedule',sender='sender@example.invalid',headers={},body='The lecture will be held tomorrow.',labels=[],content_complete=True,decision={})
        summary=public_summary(row,'m0','full')
        raw=dict(id='m0',category_id='university',primary_intent='Lecture schedule',message_type='academic_notice',status=None,entity=None,sensitivities=[],confidence=.98,evidence=[dict(field='excerpt',quote='The lecture will be held tomorrow.')],attributes=[],related_ids=[])
        cap=ModelCapability('zai','fixture',64000,structured=True,free=True,validated=True,quality={'en':1})
        frames,_,issues=ClassificationQualityGate().accept(json.dumps({'frames':[raw],'changes':[]}),[summary],{'m0':row},[{'id':'university'}],cap)
        self.assertFalse(issues);self.assertIn('personal',frames['m0']['sensitivities'])
        self.assertFalse(required_sensitivities('promotions'))

    def test_policy_contract_preserves_raw_failed_protection_and_rejects_unsafe_cleanup(self):
        cases=[dict(id=str(i),language='he',subject='Lecture',body='Lecture tomorrow.',gold=dict(categories=['university'],sensitivity='personal')) for i in range(15)]
        raw=dict(category_id='university',message_type='academic_notice',status=None,sensitivities=[],entity=None,evidence=[dict(field='excerpt',quote='Lecture tomorrow.')],attributes=[])
        scores=[score_frame(c,raw,True,[]) for c in cases]
        summary=summarize_primary_policy(cases,scores,[],True)
        self.assertEqual(summary['category_quality']['he'],1)
        self.assertEqual(summary['raw_summary']['languages']['he']['protection'],0)
        self.assertTrue(summary['policy_metrics']['he']['protection'])
        bad=[dict(o) for o in scores];bad[0]['unsafe_cleanup']=True
        self.assertEqual(summarize_primary_policy(cases,bad,[],True)['category_quality']['he'],0)
