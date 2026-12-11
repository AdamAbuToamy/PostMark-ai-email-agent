"""Progress reuse never hides committed changes or publishes writer snapshots."""
import unittest,json
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import test_tag_store as fixture
from email_agent.infrastructure.database.read_revisions import initialize_read_revisions
from email_agent.infrastructure.database import tag_store

class ProgressCacheTests(unittest.TestCase):
 def setUp(self):
  self.f=fixture.TagStoreTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.semantic=self.f.base.store
  initialize_read_revisions(self.f.base.base.path)
 def read(self):
  with self.semantic.connect() as db:return tag_store.tag_progress(db,'personal')
 def test_repeated_reads_reuse_counts_but_committed_mail_changes_are_immediate(self):
  with patch.object(tag_store,'_tag_progress',wraps=tag_store._tag_progress) as compute:
   before=self.read();self.assertEqual(self.read(),before);self.assertEqual(compute.call_count,1)
   with self.semantic.connect() as db,db:db.execute("UPDATE messages SET label_ids=? WHERE account_id='personal' AND message_id=?",(json.dumps(['TRASH']),self.f.rows[0]['message_id']))
   after=self.read();self.assertEqual(after['review']['excluded_trash'],before['review']['excluded_trash']+1)
   self.assertEqual(compute.call_count,2)
 def test_rollback_and_mutated_response_do_not_corrupt_other_readers(self):
  before=self.read();changed=self.read();changed['review']['total']=-1
  self.assertEqual(self.read(),before)
  with self.semantic.connect() as db:
   db.execute('BEGIN IMMEDIATE');db.execute("UPDATE messages SET label_ids=? WHERE account_id='personal' AND message_id=?",(json.dumps(['SPAM']),self.f.rows[0]['message_id']))
   self.assertNotEqual(tag_store.tag_progress(db,'personal'),before);db.rollback()
  self.assertEqual(self.read(),before)
 def test_concurrent_polls_share_one_population_calculation(self):
  with patch.object(tag_store,'_tag_progress',wraps=tag_store._tag_progress) as compute:
   with ThreadPoolExecutor(max_workers=5) as pool:values=list(pool.map(lambda _:self.read(),range(5)))
   self.assertTrue(all(v==values[0] for v in values));self.assertEqual(compute.call_count,1)
 def test_missing_dependency_trigger_disables_reuse(self):
  with self.semantic.connect() as db,db:db.execute('DROP TRIGGER pm_read_tag_analyses_update')
  with patch.object(tag_store,'_tag_progress',wraps=tag_store._tag_progress) as compute:
   self.read();self.read();self.assertEqual(compute.call_count,2)

class ResourceLockTests(unittest.TestCase):
 def test_slow_model_metadata_does_not_block_cached_ram_or_usage_snapshot(self):
  import threading,time
  from email_agent.infrastructure.ai.resource_monitor import ResourceMonitor
  monitor=ResourceMonitor();monitor.cached=dict(pressure='Normal');monitor.sampled=time.time()
  entered=threading.Event();release=threading.Event()
  def fetch():entered.set();release.wait(3);return dict(models=[])
  worker=threading.Thread(target=lambda:monitor.model_snapshot(fetch));worker.start()
  self.assertTrue(entered.wait(1))
  try:
   with ThreadPoolExecutor(max_workers=1) as pool:
    result=pool.submit(monitor.snapshot)
    try:self.assertEqual(result.result(timeout=.2)['pressure'],'Normal')
    finally:release.set()
  finally:release.set();worker.join(2)
