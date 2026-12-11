"""An improved validator must reuse valid replies, never spin/re-infer failures."""
import json,unittest
from unittest.mock import Mock,patch
import test_hybrid_ai as fixture
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.hybrid_ai import InferenceResult
from email_agent.application.semantic_mail import validated_model_frame


class SavedValidationTests(unittest.TestCase):
    setUp=fixture.HybridTests.setUp
    add=fixture.HybridTests.add
    cap=fixture.HybridTests.cap

    def prepare(self,confidence=.98):
        self.add('cached','Unresolved purpose')
        self.messages.record_search_content('personal','cached','A complete current message with independently grounded newsletter evidence.',complete=True)
        self.store.local_policy('personal',True,True,'Synthetic consent')
        model=self.cap('mistral')
        self.hybrid.reconcile_other('personal')
        row=self.store.message_row('personal','cached')
        frame=dict(id='m0',category_id='promotions',primary_intent='Newsletter',message_type='newsletter',status=None,entity=None,sensitivities=['promotional'],confidence=confidence,evidence=[dict(field='excerpt',quote='A complete current message')],attributes=[dict(key='application_context',value=None)],related_ids=[])
        raw=json.dumps({'frames':[frame],'changes':[]})
        attempt=self.hybrid.reserve('personal',model,'cached-rejected-response',['cached'],100,100)
        self.hybrid.finish(attempt,'done',InferenceResult(raw,model.provider,model.model,{},.1))
        self.hybrid.escalate('personal','cached',HybridOrganizer.evidence_key(row,self.store.model_catalog('personal')),model,'Old validator rejected optional null')
        self.hybrid.record_organization_result('personal','cached-rejected-response',model,False,0,message_id='cached',issues=1)
        with self.hybrid.connect() as db:db.execute("UPDATE hybrid_tasks SET status='waiting_cloud',reason='Ready for eligible provider',attempts=3,due=0 WHERE message_id='cached'")
        provider=Mock();agent=HybridOrganizer(self.hybrid,self.engine,lambda _:provider)
        return model,provider,agent

    def test_completed_response_recovers_and_assigns_without_a_new_provider_request(self):
        _,provider,agent=self.prepare()
        result=agent.step('personal',provider='mistral')
        self.assertEqual(result['status'],'classified')
        self.assertEqual(self.store.message_row('personal','cached')['decision']['category_id'],'promotions')
        agent.step('personal',provider='mistral');provider.analyze.assert_not_called()
        with self.hybrid.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM hybrid_attempts').fetchone()[0],1)

    def test_failed_quality_is_checkpointed_without_endless_revalidation_or_inference(self):
        _,provider,agent=self.prepare(confidence=.5)
        with patch.object(agent.gate,'accept',wraps=agent.gate.accept) as gate:
            agent.step('personal',provider='mistral');agent.step('personal',provider='mistral')
            self.assertEqual(gate.call_count,1)
        provider.analyze.assert_not_called()
        self.assertEqual(self.store.message_row('personal','cached')['decision']['category_id'],'other')

    def test_manual_decisions_and_other_accounts_are_never_replayed(self):
        model,provider,agent=self.prepare()
        self.assertIsNone(self.hybrid.rejected_result('university','cached',model))
        self.classifier.manual('personal','cached','bills','Manual decision')
        agent.step('personal',provider='mistral')
        self.assertEqual(self.store.message_row('personal','cached')['decision']['category_id'],'bills')
        provider.analyze.assert_not_called()

    def test_cloudflare_verified_result_is_recognized_without_granting_quality(self):
        self.assertTrue(validated_model_frame(dict(source='cloudflare',model='fixture',quality_verified=True)))
        self.assertFalse(validated_model_frame(dict(source='cloudflare',model='fixture',quality_verified=False)))

    def test_local_error_neither_blocks_provider_nor_clears_a_real_quota(self):
        import time
        from email_agent.application.model_errors import ModelFailure
        model=self.cap('mistral')
        id=self.hybrid.reserve('personal',model,'local-error',['fixture'],100,100)
        self.hybrid.finish(id,'failed',error=ModelFailure('harness_error','Local preparation failed'))
        self.assertTrue(self.hybrid.healthy(model.provider,model.model))
        id=self.hybrid.reserve('personal',model,'real-cooldown',['fixture'],100,100)
        with self.hybrid.connect() as db:db.execute("INSERT OR REPLACE INTO hybrid_health VALUES(?,?,1,?,0,'provider_rate_limited')",(model.provider,model.model,time.time()+60))
        self.hybrid.finish(id,'failed',error=ModelFailure('harness_error','Local preparation failed'))
        self.assertFalse(self.hybrid.healthy(model.provider,model.model))
