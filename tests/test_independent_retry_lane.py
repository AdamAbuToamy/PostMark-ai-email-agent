"""A spent global retry counter cannot block an unused authorized provider."""
import time,unittest
import test_other_liveness as fixture
from email_agent.application.hybrid_ai import InferenceResult

class IndependentRetryLaneTests(unittest.TestCase):
    setUp=fixture.QueueTests.setUp
    add=fixture.QueueTests.add
    cap=fixture.QueueTests.cap
    add_body=fixture.QueueTests.add_body
    def test_new_provider_gets_one_opportunity_without_resetting_retry_counter(self):
        self.add_body('capped');self.hybrid.reconcile_other('personal')
        cap=self.cap('mistral')
        with self.hybrid.connect() as db:db.execute("UPDATE hybrid_tasks SET attempts=3,reason='Ready for eligible provider' WHERE message_id='capped'")
        self.assertEqual(self.hybrid.select('personal',100),[])
        self.assertEqual(self.hybrid.select('personal',100,provider='mistral'),['capped'])
        attempt=self.hybrid.reserve('personal',cap,'independent-current-evidence',['capped'],100,100)
        self.hybrid.finish(attempt,'done',InferenceResult('{}','mistral',cap.model,{},.1))
        with self.hybrid.connect() as db:db.execute("INSERT INTO hybrid_events(account_id,event,detail) VALUES('personal','organization_verified',?)",('{"attempt_id":'+str(attempt)+'}',))
        self.assertEqual(self.hybrid.retry_candidates('personal','capped','independent-current-evidence',[cap]),[])
        self.assertEqual(self.hybrid.retry_candidates('personal','capped','new-evidence',[cap]),[cap])
        with self.hybrid.connect() as db:self.assertEqual(db.execute("SELECT attempts FROM hybrid_tasks WHERE message_id='capped'").fetchone()[0],3)
        self.assertEqual(self.hybrid.select('university',100,provider='mistral'),[])
    def test_new_provider_still_respects_cooldown_and_manual_other(self):
        self.add_body('later');self.add_body('manual');self.hybrid.reconcile_other('personal');self.cap('mistral')
        with self.hybrid.connect() as db:
            db.execute("UPDATE hybrid_tasks SET attempts=3,due=?",(time.time()+600,))
            db.execute("UPDATE message_category_assignments SET source='manual',category_id='other' WHERE message_id='manual'")
        self.assertEqual(self.hybrid.select('personal',100,provider='mistral'),[])
        with self.hybrid.connect() as db:db.execute('UPDATE hybrid_tasks SET due=0')
        self.assertEqual(self.hybrid.select('personal',100,provider='mistral'),['later'])
    def test_changed_request_identity_is_allowed_once_after_old_provider_attempt(self):
        self.add_body('changed');self.hybrid.reconcile_other('personal');cap=self.cap('mistral')
        old=self.hybrid.reserve('personal',cap,'old-evidence',['changed'],100,100)
        self.hybrid.finish(old,'failed')
        with self.hybrid.connect() as db:db.execute("UPDATE hybrid_tasks SET attempts=3,reason='Ready for eligible provider' WHERE message_id='changed'")
        self.assertIn('changed',self.hybrid.select('personal',100,provider='mistral'))
        self.assertEqual(self.hybrid.retry_candidates('personal','changed','old-evidence',[cap]),[])
        self.assertEqual(self.hybrid.retry_candidates('personal','changed','current-evidence',[cap]),[cap])
        new=self.hybrid.reserve('personal',cap,'current-evidence',['changed'],100,100)
        self.hybrid.finish(new,'failed')
        self.assertEqual(self.hybrid.retry_candidates('personal','changed','current-evidence',[cap]),[])
    def test_unapplied_success_can_recover_at_retry_ceiling_after_restart(self):
        from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore
        self.add_body('saved');self.hybrid.reconcile_other('personal');cap=self.cap('mistral')
        attempt=self.hybrid.reserve('personal',cap,'reply',['saved'],100,100)
        self.hybrid.finish(attempt,'done',InferenceResult('{}','mistral',cap.model,{},.1))
        with self.hybrid.connect() as db:db.execute("UPDATE hybrid_tasks SET attempts=3 WHERE message_id='saved'")
        restored=SQLiteHybridStore(self.path)
        self.assertEqual(restored.retry_candidates('personal','saved','reply',[cap]),[cap])
        with restored.connect() as db:db.execute("INSERT INTO hybrid_events(account_id,event,detail) VALUES('personal','organization_verified',?)",('{"attempt_id":'+str(attempt)+'}',))
        self.assertEqual(restored.retry_candidates('personal','saved','reply',[cap]),[])
