import json
import os
from contextlib import closing
import inspect
from pathlib import Path
import sqlite3
import sys
import tempfile
import tarfile
import subprocess
import time
import unittest
from unittest.mock import patch
from unittest.mock import Mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import server_transfer_audit as audit_tool
import prepare_native_server_transfer as transfer
import server_migration_checkpoint as checkpoint_tool


class TransferEvidenceTests(unittest.TestCase):
    def test_checkpoint_distinguishes_repeated_reading_from_changed_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            with closing(sqlite3.connect(root / 'data/email_agent.db')) as db, db:
                db.execute('CREATE TABLE tag_analyses(account_id TEXT,message_id TEXT,attempt_id INTEGER,input_fingerprint TEXT)')
                db.executemany('INSERT INTO tag_analyses VALUES(?,?,?,?)',
                    [('personal', 'SECRET-SAME', 1, 'a'), ('personal', 'SECRET-REPEATED', 3, 'b'),
                     ('personal', 'SECRET-CHANGED', 4, 'new')])
                db.execute('CREATE TABLE hybrid_attempts(id INTEGER,status TEXT)')
                db.executemany('INSERT INTO hybrid_attempts VALUES(?,?)', [(3, 'done'), (4, 'failed')])
            evidence = {'databases': {'email_agent.db': {'progress': {
                'personal': {'organized': 3, 'review': {'analyzed': 3, 'review_id': 'keep-review'}}}}}}
            baseline = {'latest_attempt_id': 2, 'audit': evidence, 'completed': {
                checkpoint_tool.identity('personal', message): {'attempt_id': attempt, 'input_fingerprint': fp}
                for message, attempt, fp in [('SECRET-SAME', 1, 'a'), ('SECRET-REPEATED', 2, 'b'),
                                             ('SECRET-CHANGED', 2, 'old'), ('SECRET-MISSING', 2, 'c')]}}
            with patch.object(checkpoint_tool, 'checkpoint', return_value={'audit': evidence}):
                result = checkpoint_tool.compare(root, baseline)
            self.assertEqual(result['repeated_unchanged_readings'], 1)
            self.assertEqual(result['missing_saved_readings'], 1)
            self.assertEqual(result['changed_inputs'], 1)
            self.assertEqual(result['new_inference_requests'], 2)
            self.assertNotIn('SECRET', json.dumps(result))

    @unittest.skipIf(os.name == 'nt', 'POSIX process termination for isolated supervisor fixture')
    def test_native_supervisor_does_not_start_a_server_owned_mailbox(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.runtime').mkdir()
            (root / 'data').mkdir()
            (root / '.runtime/server-handoff.json').write_text('{}')
            (root / '.runtime/migration-ready.json').write_text('{"status":"verified"}')
            for name in ('email_agent.db', 'categories.db'):
                with closing(sqlite3.connect(root / 'data' / name)) as db:
                    db.execute('CREATE TABLE unchanged(id INTEGER)')
            child = subprocess.Popen([sys.executable, '-m', 'email_agent.infrastructure.runtime_host', '--root', str(root)])
            try:
                deadline = time.monotonic() + 10
                status = root / '.runtime/host-status.json'
                while not status.exists() and child.poll() is None and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertIsNone(child.poll())
                self.assertEqual(json.loads(status.read_text())['state'], 'server_handoff')
                self.assertNotIn('backend_pid', json.loads(status.read_text()))
            finally:
                child.terminate()
                child.wait(timeout=10)

    def test_admission_drain_preserves_saved_flags_and_completed_work(self):
        psutil = Mock(STATUS_STOPPED='stopped', STATUS_RUNNING='running')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            (root / '.runtime').mkdir()
            with closing(sqlite3.connect(root / 'data/email_agent.db')) as db, db:
                db.execute('CREATE TABLE automation_accounts(account_id TEXT,enabled INTEGER,sync_enabled INTEGER)')
                db.executemany('INSERT INTO automation_accounts VALUES(?,?,?)',
                               [('personal', 1, 1), ('university', 1, 0)])
                db.execute('CREATE TABLE completed_work(id TEXT)')
                db.execute("INSERT INTO completed_work VALUES('keep-checkpoint')")
            host = Mock(pid=123)
            host.info = {'cmdline': ['python', str(root / 'scripts/run_native.py'), '--root', str(root)]}
            host.ppid.return_value = 122
            host.create_time.return_value = 10
            host.status.return_value = psutil.STATUS_RUNNING
            with patch.dict(sys.modules, {'psutil': psutil}), \
                 patch.object(psutil, 'process_iter', return_value=[host]), \
                 patch.object(psutil, 'Process', return_value=host):
                state = transfer.pause_admission(root, 'fixture')
            host.suspend.assert_called_once()
            with closing(sqlite3.connect(root / 'data/email_agent.db')) as db:
                self.assertEqual(db.execute('SELECT SUM(enabled+sync_enabled) FROM automation_accounts').fetchone()[0], 0)
            transfer.restore_admission_flags(root, state)
            with closing(sqlite3.connect(root / 'data/email_agent.db')) as db:
                self.assertEqual(db.execute('SELECT * FROM automation_accounts ORDER BY account_id').fetchall(),
                                 [('personal', 1, 1), ('university', 1, 0)])
                self.assertEqual(db.execute('SELECT * FROM completed_work').fetchall(), [('keep-checkpoint',)])

    def test_missing_database_is_not_created(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = audit_tool.audit(root)
            self.assertFalse(result['databases']['email_agent.db']['present'])
            self.assertEqual(list(root.iterdir()), [])

    def test_no_message_or_token_contents_in_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            (root / 'tokens').mkdir()
            path = root / 'data/email_agent.db'
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE messages(account_id TEXT, body TEXT)')
                db.execute('INSERT INTO messages VALUES (?,?)', ('personal', 'SECRET MESSAGE'))
                db.execute('INSERT INTO messages VALUES (?,?)', ('SECRET ACCOUNT', 'SECRET BODY'))
                db.execute('CREATE TABLE tag_concepts(account_id TEXT, kind TEXT, state TEXT)')
                db.execute('INSERT INTO tag_concepts VALUES (?,?,?)', ('personal', 'root', 'published'))
            (root / 'tokens/personal.json').write_text('SECRET TOKEN')
            result = audit_tool.audit(root)
            self.assertEqual(result['databases']['email_agent.db']['tables']['messages']['accounts']['personal'], 1)
            self.assertTrue(result['tokens']['personal']['read'])
            self.assertEqual(result['databases']['email_agent.db']['tables']['tag_concepts']['published_roots'],
                             {'personal': 1, 'university': 0})
            self.assertNotIn('SECRET', json.dumps(result))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('SELECT body FROM messages').fetchone()[0], 'SECRET MESSAGE')

    def test_package_preserves_committed_wal_and_restores_to_new_path(self):
        from server_backup import restore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'data').mkdir()
            (root / 'tokens').mkdir()
            (root / 'credentials.json').write_text('{"secret":"not-stdout"}')
            receipt = root / 'donor-receipt.json'
            receipt.write_text('{"status":"verified"}')
            dbs = []
            for name in audit_tool.DATABASES:
                db = sqlite3.connect(root / 'data' / name)
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('CREATE TABLE marker(value TEXT)')
                db.execute('INSERT INTO marker VALUES (?)', ('completed-work',))
                db.commit()
                dbs.append(db)
            try:
                with patch.dict(os.environ, {'EMAIL_AGENT_SNAPSHOT_MIN_FREE_BYTES': '0'}), \
                     patch.object(transfer, 'materialize_provider_environment', return_value=[]):
                    report = transfer.package(root, 'fixture-transfer', receipt)
                self.assertTrue(report['donor_fenced'])
                self.assertFalse(report['destination_started'])
                with tarfile.open(report['archive']) as archive:
                    self.assertIn('backup/manifest.json', archive.getnames())
                    self.assertEqual(len([m for m in archive.getmembers()
                        if m.isfile() and m.name.startswith('backup/databases/')]), 6)
                if 'filter' not in inspect.signature(tarfile.TarFile.extractall).parameters:
                    # Native Python 3.11 exports only; Linux container Python restores.
                    return
                destination = root / 'destination'
                destination.mkdir()
                import io
                from contextlib import redirect_stdout
                output = io.StringIO()
                with redirect_stdout(output), patch.dict(os.environ, {'EMAIL_AGENT_SNAPSHOT_MIN_FREE_BYTES': '0'}):
                    restore(destination, Path(report['archive']))
                staged = Path(json.loads(output.getvalue())['staged_restore'])
                for name in audit_tool.DATABASES:
                    with closing(sqlite3.connect(staged / 'data' / name)) as restored:
                        self.assertEqual(restored.execute('SELECT value FROM marker').fetchone()[0], 'completed-work')
                self.assertFalse((destination / 'data').exists())
            finally:
                for db in dbs:
                    db.close()


if __name__ == '__main__':
    unittest.main()
