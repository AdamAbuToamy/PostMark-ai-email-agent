"""Interrupted capture retries neither duplicate snapshots nor reset changed state."""
import importlib.util,sqlite3,tempfile,unittest
from pathlib import Path
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry
from email_agent.application.snapshot_retention import RetentionLimits
spec=importlib.util.spec_from_file_location('restart_review_cli',Path(__file__).resolve().parents[1]/'scripts/restart_model_review.py')
cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
class RecoveryResumeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  (self.root/'data').mkdir();self.source=self.root/'data'/'state.db'
  with sqlite3.connect(self.source) as db:db.execute('CREATE TABLE records(id INTEGER)');db.execute('INSERT INTO records VALUES(1)')
  self.destination=self.root/'.runtime/maintenance/operation';self.destination.mkdir(parents=True)
  self.registry=SnapshotRegistry(self.root,RetentionLimits(max_bytes=10*1024**2,min_free_bytes=0))
 def test_registered_unchanged_capture_is_reused_idempotently(self):
  first=cli.capture_recovery(self.root,self.destination,self.registry)
  again=cli.capture_recovery(self.root,self.destination,self.registry)
  self.assertEqual(first,again);self.assertEqual(len(self.registry.records()),1)
  self.assertFalse(first[0]['verified'])
 def test_changed_source_blocks_resume_and_preserves_both_files(self):
  cli.capture_recovery(self.root,self.destination,self.registry)
  with sqlite3.connect(self.source) as db:db.execute('INSERT INTO records VALUES(2)')
  with self.assertRaisesRegex(ValueError,'Live state changed'):cli.capture_recovery(self.root,self.destination,self.registry)
  self.assertTrue((self.destination/'state.db').exists())
  with sqlite3.connect(self.source) as db:self.assertEqual(db.execute('SELECT count(*) FROM records').fetchone()[0],2)
 def test_unregistered_existing_file_is_not_adopted(self):
  with sqlite3.connect(self.destination/'state.db') as db:db.execute('CREATE TABLE unknown_state(id INTEGER)')
  with self.assertRaisesRegex(ValueError,'not registered'):cli.capture_recovery(self.root,self.destination,self.registry)
  self.assertEqual(self.registry.records(),[])
