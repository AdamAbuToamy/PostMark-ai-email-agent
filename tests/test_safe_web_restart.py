"""A returned AI request is not idle until its consumer releases the batch."""
import importlib.util
from pathlib import Path
import sqlite3
import unittest
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('restart_web_safely',Path(__file__).resolve().parents[1]/'scripts/restart_web_safely.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

class SafeRestartTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE hybrid_attempts(status,lease_until,created_at)')
        self.db.execute('CREATE TABLE tag_batch_leases(account_id,expires)')
    def test_returned_response_with_active_validation_prevents_restart_for_both_accounts(self):
        self.db.execute("INSERT INTO hybrid_attempts VALUES('done',0,80)")
        for account in ('personal','university'):
            self.db.execute('INSERT INTO tag_batch_leases VALUES(?,110)',(account,))
            self.assertTrue(module.has_active_ai_work(self.db,100))
            self.db.execute('DELETE FROM tag_batch_leases')
        self.assertFalse(module.has_active_ai_work(self.db,100))
    def test_running_inference_and_legacy_lease_are_protected(self):
        self.db.execute("INSERT INTO hybrid_attempts VALUES('running',110,80)")
        self.assertTrue(module.has_active_ai_work(self.db,100))
        self.db.execute('UPDATE hybrid_attempts SET lease_until=0')
        self.assertTrue(module.has_active_ai_work(self.db,100))
        self.assertFalse(module.has_active_ai_work(self.db,201))
    def test_expired_batch_does_not_block_recovery_indefinitely(self):
        self.db.execute("INSERT INTO tag_batch_leases VALUES('personal',99)")
        self.assertFalse(module.has_active_ai_work(self.db,100))

class AdmissionBarrierTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE hybrid_attempts(status,lease_until,created_at)')
        self.db.execute('CREATE TABLE tag_batch_leases(account_id PRIMARY KEY,owner,expires)')
        self.db.execute('CREATE TABLE tag_pipeline_policy(account_id PRIMARY KEY,enabled)')
        self.db.executemany('INSERT INTO tag_pipeline_policy VALUES(?,1)',[('personal',),('university',)])
        self.db.commit()
    def test_reservation_blocks_both_accounts_and_releases_only_its_own_leases(self):
        self.assertTrue(module.reserve_idle_window(self.db,100,'maintenance:test',900))
        self.assertFalse(module.reserve_idle_window(self.db,100,'maintenance:other',900))
        module.release_idle_window(self.db,'maintenance:other')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM tag_batch_leases').fetchone()[0],2)
        module.release_idle_window(self.db,'maintenance:test')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM tag_batch_leases').fetchone()[0],0)
    def test_a_live_consumer_or_inference_is_never_displaced(self):
        self.db.execute("INSERT INTO tag_batch_leases VALUES('personal','live-worker',99)");self.db.commit()
        self.assertFalse(module.reserve_idle_window(self.db,100,'maintenance:test',900))
        self.assertEqual(self.db.execute('SELECT owner FROM tag_batch_leases').fetchone()[0],'live-worker')
        self.db.execute('DELETE FROM tag_batch_leases')
        self.db.execute("INSERT INTO hybrid_attempts VALUES('running',200,100)");self.db.commit()
        self.assertFalse(module.reserve_idle_window(self.db,100,'maintenance:test',900))
    def test_unsupported_legacy_admission_keeps_service_untouched(self):
        self.db.execute("DELETE FROM tag_pipeline_policy WHERE account_id='university'");self.db.commit()
        with self.assertRaisesRegex(RuntimeError,'preserved'):module.reserve_idle_window(self.db,100,'maintenance:test',900)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM tag_batch_leases').fetchone()[0],0)

class DrainAdmissionTests(unittest.TestCase):
    def setUp(self):
        AdmissionBarrierTests.setUp(self);self.db.execute('ALTER TABLE hybrid_attempts ADD COLUMN account_id');self.db.commit()
    def test_idle_account_is_reserved_while_live_other_account_finishes(self):
        self.db.execute("INSERT INTO tag_batch_leases VALUES('personal','live',500)");self.db.commit()
        self.assertFalse(module.reserve_drain_slots(self.db,100,'maintenance:drain',900))
        self.assertEqual(dict(self.db.execute('SELECT account_id,owner FROM tag_batch_leases')),{'personal':'live','university':'maintenance:drain'})
        self.db.execute("DELETE FROM tag_batch_leases WHERE owner='live'");self.db.commit()
        self.assertTrue(module.reserve_drain_slots(self.db,101,'maintenance:drain',901))
        module.release_idle_window(self.db,'maintenance:drain')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM tag_batch_leases').fetchone()[0],0)
    def test_an_expired_live_consumer_is_never_stolen(self):
        self.db.execute("INSERT INTO tag_batch_leases VALUES('personal','live',99)");self.db.commit()
        self.assertFalse(module.reserve_drain_slots(self.db,100,'maintenance:drain',900))
        self.assertEqual(self.db.execute("SELECT owner FROM tag_batch_leases WHERE account_id='personal'").fetchone()[0],'live')
    def test_running_request_without_a_batch_lease_is_still_protected(self):
        self.db.execute("INSERT INTO hybrid_attempts VALUES('running',200,100,'personal')");self.db.commit()
        self.assertFalse(module.reserve_drain_slots(self.db,100,'maintenance:drain',900))
        self.assertIsNone(self.db.execute("SELECT owner FROM tag_batch_leases WHERE account_id='personal'").fetchone())
    def test_busy_gmail_releases_partial_maintenance_slots_before_waiting_again(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'data').mkdir();path=root/'data/email_agent.db'
            with sqlite3.connect(path) as db:
                db.executescript('CREATE TABLE hybrid_attempts(status,lease_until,created_at,account_id);CREATE TABLE tag_batch_leases(account_id PRIMARY KEY,owner,expires);CREATE TABLE tag_pipeline_policy(account_id PRIMARY KEY,enabled);')
                db.executemany('INSERT INTO tag_pipeline_policy VALUES(?,1)',[('personal',),('university',)])
                db.execute("INSERT INTO tag_batch_leases VALUES('personal','live-worker',9999999999)")
            calls=0;sleeps=0
            @contextmanager
            def sync(*args):
                nonlocal calls
                calls+=1
                if calls==3:raise module.SyncBusyError('Synthetic ongoing Gmail sync')
                yield
            def wait(*args):
                nonlocal sleeps
                sleeps+=1
                with sqlite3.connect(path) as db:owners=dict(db.execute('SELECT account_id,owner FROM tag_batch_leases'))
                self.assertEqual(owners['personal'],'live-worker')
                if sleeps==1:self.assertIn('university',owners)
                else:self.assertNotIn('university',owners)
            with patch.object(module,'sync_lock',sync),patch.object(module.time,'monotonic',side_effect=[0,0,.5,2]),patch.object(module.time,'sleep',side_effect=wait),patch.object(module.subprocess,'run') as restart:
                with self.assertRaisesRegex(RuntimeError,'preserved'):module.restart_when_idle(root,timeout=1,drain=True)
                restart.assert_not_called()
            self.assertEqual(sleeps,2)
