"""Committed transitions/publications projected from actual local journals."""
import time,json,sqlite3
from dataclasses import replace
import unittest
from unittest.mock import patch
import test_hybrid_ai as fixture
from email_agent.domain.message_category import MessageCategoryAssignment
from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
from email_agent.infrastructure.database.organization_monitor import OrganizationMonitor
from email_agent.application.local_organization_agent import LocalOrganizationAgent

class OrganizationMonitorTests(unittest.TestCase):
    setUp=fixture.HybridTests.setUp
    seed=fixture.HybridTests.seed
    add=fixture.HybridTests.add
    def snapshot(self,account='personal'):
        return OrganizationMonitor(self.path,self.store.categories).snapshot(account)
    def assign(self,id,category,account='personal',fail=False):
        with self.hybrid.connect() as db:
            changed=SQLiteMessageCategoryRepository._put_in_transaction(db,MessageCategoryAssignment(account,id,category,'automatic','classified','synthetic','test'))
            if fail:raise RuntimeError('forced failure')
            return changed
    def test_initial_insert_is_a_committed_entry_not_an_exit(self):
        repository=SQLiteMessageCategoryRepository(self.path,self.store.categories)
        a=MessageCategoryAssignment('personal','initial','other','automatic')
        self.assertTrue(repository.assign(a));self.assertFalse(repository.assign(a))
        d=self.snapshot();self.assertEqual(d['windows']['5m'],dict(exits=0,entries=1))

    def test_verified_non_other_origins_are_atomic_and_not_double_counted(self):
        from email_agent.application.hybrid_ai import InferenceResult
        cap=fixture.HybridTests.cap(self,'ollama')
        self.assign('known','bills')
        attempt=self.hybrid.reserve('personal',cap,'origin-proof',['known'],100,100)
        self.hybrid.finish(attempt,'done',InferenceResult('{}',cap.provider,cap.model,{},.1))
        self.hybrid.record_organization_result('personal','origin-proof',cap,True,0,message_id='known')
        self.hybrid.record_organization_result('personal','origin-proof',cap,True,0,message_id='known')
        self.assertEqual(self.snapshot()['verified_non_other_1h'],1)
        self.assertEqual(self.snapshot()['windows']['1h']['exits'],0)

    def test_exact_committed_exits_returns_and_account_isolation(self):
        self.assign('m','other');self.assign('m','bills');self.assign('m','bills')
        self.assign('m','orders');self.assign('other-account','other','university')
        d=self.snapshot();self.assertEqual(d['windows']['5m'],dict(exits=1,entries=1))
        self.assertEqual(len([e for e in d['events'] if e['kind']=='exit']),1)
        self.assign('m','other');self.assign('m','orders')
        d=self.snapshot();self.assertEqual(d['windows']['5m'],dict(exits=2,entries=2));self.assertEqual(d['backlog'],0)
        self.assertEqual(self.snapshot('university')['windows']['5m']['exits'],0)
        self.assertEqual(self.snapshot()['windows'],d['windows'])
    def test_failed_commit_and_new_reader_do_not_invent_events(self):
        self.assign('m','other')
        with self.assertRaises(RuntimeError):self.assign('m','bills',fail=True)
        self.assertEqual(self.snapshot()['windows']['1h']['exits'],0)
        self.assign('m','bills');self.assertEqual(self.snapshot()['windows']['1h']['exits'],1)
        self.assertEqual(self.snapshot()['windows']['1h']['exits'],1)
    def test_session_uses_audit_watermark_not_polling_counter(self):
        self.assign('before','other');self.assign('before','orders')
        with self.hybrid.connect() as db:db.execute("INSERT INTO organization_sessions VALUES('owner',?,NULL,(SELECT MAX(id) FROM classification_audit))",(time.time(),))
        self.assign('after','other');self.assign('after','orders')
        self.assertEqual(self.snapshot()['session']['exits'],1)
    def test_no_private_bodies_ids_or_credentials_in_projection(self):
        self.assign('private-message-identity','other');self.assign('private-message-identity','orders')
        self.assertNotIn('private-message-identity',json.dumps(self.snapshot()))

class PublicationMonitorTests(OrganizationMonitorTests):
    # Uses the real disk-backed atomic publication fixture; no provider requests.
    def prepare(self):
        import test_local_organization_agent as local
        return local.LocalAgentTests.prepare(self)
    def test_proposal_commit_undo_and_retry_counts(self):
        p=self.prepare();self.assertEqual(self.snapshot()['published_24h'],0)
        self.store.local_policy('personal',True,True,'synthetic explicit permission')
        LocalOrganizationAgent(self.engine,self.store).step('personal')
        d=self.snapshot();self.assertEqual(d['published_24h'],1)
        self.assertTrue(d['publications'][0]['automatic']);self.assertEqual(d['publications'][0]['assigned_at_commit'],4)
        self.assertEqual(d['publications'][0]['assigned_now'],4)
        self.assertEqual(self.store.apply('personal',p['id'])['affected'],0)
        self.assertEqual(self.snapshot()['published_24h'],1)
        self.assertEqual(self.snapshot('university')['published_24h'],0)
        self.store.undo_local_change('personal',p['id'])
        self.assertEqual(self.snapshot()['publications'][0]['status'],'rolled_back')
        self.assertEqual(self.snapshot()['publications'][0]['assigned_now'],0)
    def test_failed_publication_does_not_count(self):
        p=self.prepare();self.store.decide('personal',p['id'],p['fingerprint'],True)
        with patch.object(self.store,'_learn_content_patterns',side_effect=RuntimeError('forced failure')):
            with self.assertRaises(RuntimeError):self.store.apply('personal',p['id'])
        self.assertEqual(self.snapshot()['published_24h'],0)
        self.store.apply('personal',p['id']);self.assertEqual(self.snapshot()['published_24h'],1)
