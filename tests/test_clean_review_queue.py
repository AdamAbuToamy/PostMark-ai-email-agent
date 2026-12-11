"""Legacy placements are reviewed once without deleting current assignments."""
import unittest,json
from unittest.mock import Mock
import test_primary_parent_recovery as fixture
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.hybrid_ai import InferenceResult
from email_agent.application.semantic_mail import local_frame,SEMANTIC_VERSION

class ReviewTests(unittest.TestCase):
    setUp=fixture.PrimaryParentTests.setUp
    add=fixture.PrimaryParentTests.add
    cap=fixture.PrimaryParentTests.cap

    def test_legacy_no_task_enters_queue_once_and_preserves_manual_choice(self):
        for id in ('legacy','manual'):
            self.add(id,'Invoice number42')
            self.messages.record_search_content('personal',id,'Invoice number: 42. Amount due: 50 USD.',complete=True)
            with self.store.connect() as db,db:
                db.execute("UPDATE message_category_assignments SET category_id='bills',source='automatic',status='classified' WHERE message_id=?",(id,))
            row=self.store.message_row('personal',id)
            self.store.put_frame(row,local_frame(row),SEMANTIC_VERSION)
        self.classifier.manual('personal','manual','bills','User decision')
        before=self.store.message_row('personal','legacy')['decision']
        self.hybrid.reconcile_other('personal');self.hybrid.reconcile_other('personal')
        with self.hybrid.connect() as db:
            self.assertEqual(db.execute("SELECT status FROM hybrid_tasks WHERE message_id='legacy'").fetchone()[0],'waiting_cloud')
            self.assertIsNone(db.execute("SELECT 1 FROM hybrid_tasks WHERE message_id='manual'").fetchone())
        self.assertEqual(self.store.message_row('personal','legacy')['decision'],before)
        model=self.cap('mistral');provider=Mock()
        raw=dict(frames=[dict(id='m0',category_id='finance',primary_intent='Utility invoice',confidence=.98,evidence=[dict(source_id='m0:excerpt:0')])],changes=[])
        provider.analyze.return_value=InferenceResult(json.dumps(raw),model.provider,model.model,{},.01)
        agent=HybridOrganizer(self.hybrid,self.engine,lambda _:provider)
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'classified')
        self.hybrid.reconcile_other('personal')
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'idle')
        self.assertEqual(provider.analyze.call_count,1)
        self.assertEqual(self.store.message_row('personal','manual')['decision']['source'],'manual')

    def test_policy_rejection_cannot_complete_an_existing_wrong_placement(self):
        self.add('wrong','We are hiring')
        self.messages.record_search_content('personal','wrong','New job advertisements. Apply now to view open positions.',complete=True)
        with self.store.connect() as db,db:
            db.execute("UPDATE message_category_assignments SET category_id='career',source='automatic',status='classified' WHERE message_id='wrong'")
        row=self.store.message_row('personal','wrong');self.store.put_frame(row,local_frame(row),SEMANTIC_VERSION)
        self.cap('mistral');self.cap('zai',model='glm-4.5-flash')
        def respond(model,*args,**kwargs):
            target='career' if model.provider=='mistral' else 'promotions'
            value=dict(frames=[dict(id='m0',category_id=target,primary_intent='Job advertisements',confidence=.98,evidence=[dict(source_id='m0:excerpt:0')])],changes=[])
            return InferenceResult(json.dumps(value),model.provider,model.model,{},.01)
        provider=Mock();provider.analyze.side_effect=respond
        agent=HybridOrganizer(self.hybrid,self.engine,lambda _:provider)
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'waiting_cloud')
        self.assertEqual(self.store.message_row('personal','wrong')['semantic']['analysis_reason'],'primary_policy_rejected')
        self.assertEqual(agent.step('personal',provider='zai',preflight=False)['status'],'classified')
        self.assertEqual(self.store.message_row('personal','wrong')['decision']['category_id'],'promotions')
