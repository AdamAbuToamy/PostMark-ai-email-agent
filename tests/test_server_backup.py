import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('server_backup', Path(__file__).resolve().parents[1] / 'scripts/server_backup.py')
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


class ServerBackupTests(unittest.TestCase):
    def setUp(self):
        maintenance=Path(__file__).resolve().parents[1]/'.runtime/maintenance'
        maintenance.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=maintenance)
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/'data').mkdir();(self.root/'tokens').mkdir()
        (self.root/'tokens/personal.json').write_text('synthetic-token-not-real')
        (self.root/'credentials.json').write_text('{}')

    def test_registered_wal_backup_restores_only_into_new_staging(self):
        db=sqlite3.connect(self.root/'data/mail.db');self.addCleanup(db.close)
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE sample(id PRIMARY KEY,value)');db.execute("INSERT INTO sample VALUES(1,'committed in WAL')");db.commit()
        with contextlib.redirect_stdout(io.StringIO()) as output:backup.backup(self.root)
        receipt=json.loads(output.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as output:backup.restore(self.root,Path(receipt['archive']))
        staged=Path(json.loads(output.getvalue())['staged_restore'])
        with sqlite3.connect(staged/'data/mail.db') as restored:
            self.assertEqual(restored.execute('SELECT value FROM sample').fetchone()[0],'committed in WAL')
        self.assertEqual((staged/'tokens/personal.json').read_text(),'synthetic-token-not-real')
        self.assertTrue((self.root/'data/mail.db').exists())
        self.assertEqual(db.execute('SELECT COUNT(*) FROM sample').fetchone()[0],1)
        records=backup.SnapshotRegistry(self.root).records()
        self.assertEqual(len(records),1)
        self.assertIn(records[0]['state'],('archived','complete'))
        if records[0]['state']=='complete':self.assertTrue(receipt['retention_pending'])

    def test_restore_rejects_archive_traversal_without_touching_live_data(self):
        archive=self.root/'unsafe.tar.gz'
        with tarfile.open(archive,'w:gz') as tar:
            member=tarfile.TarInfo('backup/../../escape');member.size=1
            tar.addfile(member,io.BytesIO(b'x'))
        with self.assertRaisesRegex(ValueError,'Unsafe'):backup.restore(self.root,archive)
        self.assertFalse((self.root/'escape').exists())

    def test_credential_symlinks_cannot_copy_unrelated_private_files(self):
        outside=self.root/'unrelated';outside.write_text('synthetic outside file')
        (self.root/'tokens/alias').symlink_to(outside)
        with self.assertRaisesRegex(ValueError,'Symlinked credentials'):backup.backup(self.root)
        self.assertEqual(list((self.root/'.runtime/maintenance/server-backups').glob('*.tar.gz')),[])
