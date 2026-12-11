import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from email_agent.infrastructure.database.cleanup_store import SQLiteCleanupStore


class CleanupOwnerRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=SQLiteCleanupStore.__new__(SQLiteCleanupStore);self.store.path=Path(self.tmp.name)/'mail.db'
        with closing(sqlite3.connect(self.store.path)) as d,d:
            d.execute('CREATE TABLE cleanup_runs(account_id PRIMARY KEY,owner,expires)')
            d.execute('CREATE TABLE cleanup_audit(account_id,event,detail)')
            d.execute('CREATE TABLE pending_write(status)');d.execute("INSERT INTO pending_write VALUES('uncertain')")

    def test_failed_release_recovers_without_repeating_or_changing_pending_write(self):
        first=self.store.acquire('personal')
        with patch.object(self.store,'connect',side_effect=sqlite3.OperationalError('locked')):
            with self.assertRaises(sqlite3.OperationalError):self.store.release('personal',first)
        second=self.store.acquire('personal');self.assertIsNotNone(second);self.assertNotEqual(first,second)
        with closing(sqlite3.connect(self.store.path)) as d:
            self.assertEqual(d.execute('SELECT status FROM pending_write').fetchone()[0],'uncertain')
            self.assertEqual(d.execute("SELECT count(*) FROM cleanup_audit WHERE event='lease_recovered'").fetchone()[0],1)
        self.store.release('personal',second)

    def test_live_owner_is_not_stolen_even_after_deadline(self):
        first=self.store.acquire('personal')
        with closing(sqlite3.connect(self.store.path)) as d,d:d.execute('UPDATE cleanup_runs SET expires=0')
        self.assertIsNone(self.store.acquire('personal'));self.store.release('personal',first)

    def test_dead_process_is_recovered_but_unknown_legacy_owner_is_preserved(self):
        with closing(sqlite3.connect(self.store.path)) as d,d:d.execute('INSERT INTO cleanup_runs VALUES(?,?,?)',('personal','123456:session:request',time.time()+900))
        with patch('email_agent.infrastructure.database.cleanup_store._process_exists',return_value=False):owner=self.store.acquire('personal')
        self.assertIsNotNone(owner);self.store.release('personal',owner)
        with closing(sqlite3.connect(self.store.path)) as d,d:d.execute('INSERT INTO cleanup_runs VALUES(?,?,?)',('personal','legacy-opaque-owner',time.time()+900))
        self.assertIsNone(self.store.acquire('personal'))


if __name__=='__main__':unittest.main()
