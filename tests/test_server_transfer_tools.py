import json
import os
from contextlib import closing
import inspect
from pathlib import Path
import sqlite3
import sys
import tempfile
import tarfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import server_transfer_audit as audit_tool
import prepare_native_server_transfer as transfer


class TransferEvidenceTests(unittest.TestCase):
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
