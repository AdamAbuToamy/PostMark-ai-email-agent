"""A tentative legacy folder must not strand a current validated interpretation."""
import json,unittest
import test_semantic_engine as fixture
from email_agent.application.semantic_mail import public_summary,local_frame,validate_model

class TentativeSemanticReuseTests(unittest.TestCase):
    def setUp(self):
        base=fixture.SemanticEngineTests();base.setUp();self.addCleanup(base.doCleanups)
        for name in ('messages','classifier','store','model'):setattr(self,name,getattr(base,name))
    add=fixture.SemanticEngineTests.add
    def frame(self):
        self.add('tentative','Shipping question')
        self.messages.record_search_content('personal','tentative','Weekly offers and seasonal announcements. Explore the spring collection.',complete=True)
        row=self.store.message_row('personal','tentative');self.assertEqual((row['decision']['category_id'],row['decision']['status']),('orders','needs_review'))
        summary=public_summary(row,'m0','full');raw=json.loads(self.model.generate_organization('',dict(messages=[summary]),{}))
        raw['frames'][0].update(category_id='promotions',primary_intent='Seasonal promotion',message_type='Advertisement',status=None,confidence=.98,evidence=[dict(field='excerpt',quote='Weekly offers and seasonal announcements.')])
        accepted=validate_model(json.dumps(raw),[summary],{'m0':local_frame(row)},['other','orders','promotions'])[0]['m0'];self.assertTrue(accepted['understood']);accepted.update(quality_verified=True,model='synthetic-qualified-model');self.store.put_frame(row,accepted,'test');return accepted
    def test_tentative_order_reuses_current_validated_result_without_model_call(self):
        self.frame();self.model.reset_mock();self.classifier.classify(self.messages.get('personal','tentative'))
        self.assertEqual(self.store.message_row('personal','tentative')['decision']['category_id'],'promotions');self.model.generate_organization.assert_not_called()
    def test_stale_evidence_and_manual_assignment_are_preserved(self):
        self.frame();self.messages.record_search_content('personal','tentative','Different content without the original evidence.',complete=True)
        self.classifier.classify(self.messages.get('personal','tentative'));self.assertNotEqual(self.store.message_row('personal','tentative')['decision']['category_id'],'promotions')
        self.classifier.manual_assignment('personal','tentative','people','Explicit synthetic manual decision') if any(c['id']=='people' for c in self.classifier.registry.categories('personal')) else self.classifier.manual_assignment('personal','tentative','bills','Explicit synthetic manual decision')
        before=self.store.message_row('personal','tentative')['decision'];self.classifier.classify(self.messages.get('personal','tentative'));self.assertEqual(self.store.message_row('personal','tentative')['decision'],before)
