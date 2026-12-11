from contextlib import closing
import unittest,tempfile,sqlite3,json
from pathlib import Path
from unittest.mock import patch
from email_agent.infrastructure.database.cleanup_store import SQLiteCleanupStore

class CleanupQueueDeadlineTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();r=Path(self.tmp.name);self.store=SQLiteCleanupStore.__new__(SQLiteCleanupStore);self.store.path=r/'mail.db';self.store.events_path=r/'events.db'
  with closing(sqlite3.connect(self.store.path)) as d,d:
   d.execute('CREATE TABLE cleanup_policy(account_id PRIMARY KEY,enabled,mode,exclusions,revision,watermark,enabled_at_ms,approved_at,paused_reason,include_existing)')
   d.execute("INSERT INTO cleanup_policy VALUES('personal',1,'automatic','[]','original-revision',0,0,1,NULL,0)")
   d.execute("INSERT INTO cleanup_policy VALUES('university',1,'automatic','[]','other-revision',0,0,1,NULL,0)")
   d.execute("CREATE TABLE cleanup_items(account_id,message_id,revision,status,detail DEFAULT '{}',updated_at DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(account_id,message_id))")
  with closing(sqlite3.connect(self.store.events_path)) as d,d:
   d.execute('CREATE TABLE inbox_events(account_id,message_id)');d.execute("INSERT INTO inbox_events VALUES('personal','pending-fixture')")
 def tearDown(self):self.tmp.cleanup()
 def test_interrupted_local_discovery_keeps_checkpoint_and_queue_atomic_then_retries(self):
  with closing(sqlite3.connect(self.store.path)) as d,d:
   d.execute('''CREATE TRIGGER synthetic_slow_queue BEFORE INSERT ON cleanup_items BEGIN
    SELECT sum(n) FROM (WITH RECURSIVE count(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM count WHERE n<100000) SELECT n FROM count); END''')
  with patch('email_agent.infrastructure.database.cleanup_store.time.monotonic',side_effect=[0]+[100]*100):
   with self.assertRaises(sqlite3.OperationalError):self.store.ingest('personal')
  with closing(sqlite3.connect(self.store.path)) as d,d:
   self.assertEqual(d.execute('SELECT count(*) FROM cleanup_items').fetchone()[0],0)
   self.assertEqual(d.execute("SELECT watermark FROM cleanup_policy WHERE account_id='personal'").fetchone()[0],0)
   d.execute('DROP TRIGGER synthetic_slow_queue')
  self.store.ingest('personal');self.store.ingest('personal')
  with closing(sqlite3.connect(self.store.path)) as d,d:
   self.assertEqual(d.execute('SELECT account_id,message_id,revision,status FROM cleanup_items').fetchall(),[('personal','pending-fixture','original-revision','queued')])
   self.assertEqual(d.execute("SELECT watermark FROM cleanup_policy WHERE account_id='personal'").fetchone()[0],1)
   self.assertEqual(d.execute("SELECT watermark FROM cleanup_policy WHERE account_id='university'").fetchone()[0],0)
 def test_disabled_queue_remains_untouched(self):
  with closing(sqlite3.connect(self.store.path)) as d,d:d.execute("UPDATE cleanup_policy SET enabled=0 WHERE account_id='personal'")
  self.store.ingest('personal')
  with closing(sqlite3.connect(self.store.path)) as d,d:self.assertEqual(d.execute('SELECT count(*) FROM cleanup_items').fetchone()[0],0)
 def test_reconsidered_early_rows_do_not_starve_waiting_work(self):
  with closing(sqlite3.connect(self.store.path)) as d,d:
   for n in range(10):d.execute("INSERT INTO cleanup_items(account_id,message_id,revision,status,updated_at) VALUES('personal',?,'original-revision','queued','2026-12-11 12:00:00')",('reconsidered-'+str(n),))
   d.execute("INSERT INTO cleanup_items(account_id,message_id,revision,status,updated_at) VALUES('personal','waiting','original-revision','queued','2026-12-10 12:00:00')")
   d.execute("INSERT INTO cleanup_items(account_id,message_id,revision,status,updated_at) VALUES('personal','unresolved','original-revision','uncertain','2026-12-11 13:00:00')")
  rows=self.store.pending('personal',10)
  self.assertEqual([r['message_id'] for r in rows[:2]],['unresolved','waiting'])
if __name__=='__main__':unittest.main()
