"""Read/write concurrency and independent last-verified status, no external calls."""
import copy
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from fastapi import FastAPI
from email_agent.api.control_center import register_control_center
from email_agent.infrastructure.database.message_repository import SQLiteMessageRepository

class LiveProgressRepairTests(unittest.TestCase):
 def test_wal_reader_sees_committed_state_while_writer_remains_active(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'messages.db';SQLiteMessageRepository(path).initialize()
   with sqlite3.connect(path) as db:db.execute("insert into messages(account_id,message_id,sender,subject) values('personal','one','fixture','before')")
   writer=sqlite3.connect(path);self.addCleanup(writer.close);writer.execute('begin immediate');writer.execute("update messages set subject='uncommitted' where message_id='one'")
   start=time.monotonic()
   with sqlite3.connect(path,timeout=.1) as reader:
    self.assertEqual(reader.execute('pragma journal_mode').fetchone()[0],'wal');self.assertEqual(reader.execute('select subject from messages').fetchone()[0],'before')
   self.assertLess(time.monotonic()-start,.1);writer.rollback()
 def route(self):
  app=FastAPI();app.state.ai_status_snapshot=Mock(return_value=dict(local='Connected',cloud='Available',preference='auto',free_only=True,organization_enabled=True,local_policy={'enabled':True},work={},providers=[]))
  store=Mock();store.sync_snapshot.return_value={'last_error':None,'last_success':'2026-10-31 00:00:00'}
  data=dict(new_mail=0,awaiting_analysis=3,cleanup_candidates=0,latest_classification=None,progress={'total':10,'organized':7},activity={'active':[]})
  store.counters.side_effect=lambda _,**kwargs:copy.deepcopy(data);store.activity.return_value={'active':[],'state':'Queued','refreshed_at':123}
  with patch('email_agent.api.control_center.ContinuousStore'),patch('email_agent.api.control_center.SQLiteControlCenterStore',return_value=store):register_control_center(app,Mock())
  return app,store,next(r.endpoint for r in app.routes if r.path=='/api/control/{account}')
 def test_provider_read_failure_preserves_independent_progress_and_live_activity(self):
  app,store,route=self.route();app.state.ai_status_snapshot.side_effect=sqlite3.OperationalError('database is locked')
  with patch('email_agent.infrastructure.ai.resource_monitor.resources.snapshot',side_effect=AssertionError('Status must not trigger live hardware probing')):r=route('personal')
  self.assertEqual(r['progress']['organized'],7);self.assertIn('engine',r['stale_sections']);self.assertEqual(r['engine']['local'],'Unknown');self.assertEqual(route('personal',True)['state'],'Queued')
 def test_cached_progress_retains_measurement_time_and_recovers_after_transient_lock(self):
  app,store,route=self.route()
  with patch('email_agent.api.control_center.time.time',return_value=100),patch('email_agent.infrastructure.ai.resource_monitor.resources.snapshot',side_effect=AssertionError('Status must not trigger live hardware probing')):first=route('personal')
  store.counters.side_effect=sqlite3.OperationalError('database is locked')
  with patch('email_agent.api.control_center.time.time',return_value=110):stale=route('personal')
  self.assertTrue(stale['stale']);self.assertEqual(stale['observed_at'],first['observed_at']);self.assertEqual(stale['progress'],first['progress'])
  store.counters.side_effect=lambda _:dict(new_mail=0,awaiting_analysis=2,cleanup_candidates=0,latest_classification=None,progress={'total':10,'organized':8},activity={'active':[]})
  with patch('email_agent.api.control_center.time.time',return_value=120),patch('email_agent.infrastructure.ai.resource_monitor.resources.snapshot',side_effect=AssertionError('Status must not trigger live hardware probing')):fresh=route('personal')
  self.assertFalse(fresh['stale']);self.assertEqual(fresh['progress']['organized'],8);self.assertEqual(fresh['observed_at'],120)

 def test_revision_read_lock_returns_last_verified_snapshot_instead_of_500(self):
  app,store,route=self.route();first=route('personal')
  store.progress_revision.side_effect=sqlite3.OperationalError('database is locked')
  value=route('personal')
  self.assertTrue(value['stale']);self.assertEqual(value['observed_at'],first['observed_at'])
  self.assertEqual(value['progress'],first['progress'])
 def test_cold_revision_lock_has_explicit_retryable_503(self):
  from fastapi import HTTPException
  app,store,route=self.route();store.progress_revision.side_effect=sqlite3.OperationalError('database is locked')
  with self.assertRaises(HTTPException) as error:route('personal')
  self.assertEqual(error.exception.status_code,503)
 def test_unchanged_cached_revision_does_not_repeat_expensive_counters(self):
  app,store,route=self.route();store.progress_revision.return_value=('same',1,1)
  with patch('email_agent.api.control_center.time.time',return_value=100):first=route('personal')
  store.counters.reset_mock()
  with patch('email_agent.api.control_center.time.time',return_value=101):second=route('personal')
  store.counters.assert_not_called();self.assertEqual(second['progress'],first['progress'])
 def test_engine_composition_lock_also_returns_verified_snapshot(self):
  app,store,route=self.route();first=route('personal')
  store.counters.side_effect=lambda _,**kwargs:dict(new_mail=0,awaiting_analysis=3,cleanup_candidates=0,latest_classification=None,progress={'total':10,'organized':7},activity={'active':[],'policy':'tag-analysis-2'})
  store.tag_engine.side_effect=sqlite3.OperationalError('database is locked')
  with patch('email_agent.api.control_center.time.time',return_value=time.time()+10):value=route('personal')
  self.assertTrue(value['stale']);self.assertEqual(value['progress'],first['progress'])

 def test_activity_fallback_preserves_activity_dto_not_full_progress_shape(self):
  app,store,route=self.route();first=route('personal')
  store.activity.side_effect=sqlite3.OperationalError('database is locked')
  value=route('personal',activity_only=True)
  self.assertIn('active',value);self.assertNotIn('progress',value);self.assertTrue(value['stale'])

 def test_parallel_progress_reads_return_snapshot_without_waiting_on_refresh(self):
  from threading import Event
  from concurrent.futures import ThreadPoolExecutor
  app,store,route=self.route();first=route('personal');started=Event();release=Event()
  def revision(_):
   started.set();release.wait(3);return ('revision',1,1)
  store.progress_revision.side_effect=revision
  with ThreadPoolExecutor(max_workers=1) as pool:
   future=pool.submit(route,'personal')
   try:
    self.assertTrue(started.wait(1));begin=time.monotonic();value=route('personal')
    self.assertLess(time.monotonic()-begin,.2);self.assertTrue(value['stale']);self.assertEqual(value['progress'],first['progress'])
   finally:release.set()
   future.result(timeout=2)
