"""Category reads never initialize/write; fresh previews exclude archived evidence."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from fastapi import FastAPI
from fastapi.testclient import TestClient
from email_agent.api.categories import register_category_routes
from email_agent.infrastructure.database.sqlite_category_repository import SQLiteCategoryRepository
from email_agent.infrastructure.database.organization_store import SQLiteOrganizationStore
import test_fresh_organization as fixture

class CategoryReadTests(unittest.TestCase):
 def test_proposals_and_catalog_remain_read_only_after_startup(self):
  with tempfile.TemporaryDirectory() as directory:
   app=FastAPI();register_category_routes(app,Path(directory))
   with patch.object(SQLiteCategoryRepository,'initialize',side_effect=AssertionError('Read must not initialize schema')),TestClient(app) as client:
    self.assertEqual(client.get('/api/categories/proposals').status_code,200)
    self.assertEqual(client.get('/api/categories?account=personal').status_code,200)

class FreshPreviewTests(fixture.FreshInboxTests):
 def test_group_preview_uses_current_review_evidence_only(self):
  self.start();management=Mock();management.protection_key.return_value='fixture';management.protection_snapshot.return_value={}
  store=SQLiteOrganizationStore(self.path,management)
  rows,total=store.snapshot('personal',10000)
  self.assertEqual((len(rows),total),(0,0))
  self.frames();rows,total=store.snapshot('personal',10000)
  self.assertEqual((len(rows),total),(4,4))

class CategoryScopeTests(unittest.TestCase):
 def test_supplier_specific_orders_are_internal_not_root_categories(self):
  from email_agent.domain.mail_understanding import Understanding,Fact,CategoryCandidate,propose_category
  rows=tuple(Understanding('personal',str(i),'fixture',primary=Fact(None,'model',True),entity=Fact('Example Shop','model',True),document=Fact('order_confirmation','model',True),complete=True) for i in range(3))
  self.assertIsNone(propose_category(CategoryCandidate('Example Shop orders','Purchases from one supplier','domain',None,True),rows))
  self.assertIsNotNone(propose_category(CategoryCandidate('Orders','Purchases and fulfilment across suppliers','domain',None,True),rows))

class ProgressCacheTests(unittest.TestCase):
 def test_recent_snapshot_does_not_recompute_heavy_progress(self):
  import test_live_progress_repair as fixture
  case=fixture.LiveProgressRepairTests();app,store,route=case.route()
  store.progress_revision.return_value=(1,0)
  with patch('email_agent.api.control_center.time.time',return_value=100):first=route('personal')
  def headline(account,*,light=False):
   raise AssertionError('Unchanged revision must reuse the verified status without rescanning counters')
  store.counters.side_effect=headline
  with patch('email_agent.api.control_center.time.time',return_value=101):second=route('personal')
  self.assertEqual(second['progress'],first['progress']);self.assertEqual(second['observed_at'],100);self.assertEqual(second['new_mail'],first['new_mail'])
  store.progress_revision.return_value=(2,0)
  store.counters.side_effect=lambda _:dict(new_mail=2,awaiting_analysis=3,cleanup_candidates=0,latest_classification=None,progress={'total':10,'organized':7},activity={'active':[]})
  with patch('email_agent.api.control_center.time.time',return_value=102):changed=route('personal')
  self.assertEqual(changed['new_mail'],2);self.assertEqual(changed['observed_at'],102)

class RoutingAggregateTests(unittest.TestCase):
 def test_timestamp_buckets_preserve_counts_expiry_and_earliest_resume(self):
  import sqlite3
  from email_agent.infrastructure.database.activity_store import read_runtime
  with sqlite3.connect(':memory:') as db:
   db.row_factory=sqlite3.Row
   db.executescript('''CREATE TABLE hybrid_tasks(account_id,message_id,status);
CREATE TABLE hybrid_routing(account_id,message_id,reason_code,resume_at,checked_at);
CREATE TABLE hybrid_attempts(id,account_id,provider,model,status,created_at,seconds,usage,error,task_key,worker_id,lease_until);
CREATE TABLE hybrid_events(id,event,detail);
CREATE TABLE hybrid_attempt_messages(attempt_id,account_id,message_id);
CREATE TABLE automation_accounts(account_id,enabled);
CREATE TABLE local_organization_policy(account_id,enabled);
CREATE TABLE hybrid_health(provider,model,last_error,until,disabled);
CREATE TABLE hybrid_providers(provider,enabled);
CREATE TABLE hybrid_account_providers(account_id,provider,enabled);
INSERT INTO automation_accounts VALUES('personal',1);
INSERT INTO local_organization_policy VALUES('personal',1);''')
   for i in range(100):
    db.execute("INSERT INTO hybrid_tasks VALUES('personal',?,'waiting_cloud')",(str(i),))
    db.execute("INSERT INTO hybrid_routing VALUES('personal',?,'ready',NULL,?)",(str(i),950+i/100))
   db.execute("INSERT INTO hybrid_tasks VALUES('personal','stale','waiting_cloud'),('personal','expired','waiting_cloud'),('personal','later','waiting_cloud'),('personal','first','waiting_cloud'),('personal','approval','awaiting_category_approval')")
   db.executemany("INSERT INTO hybrid_routing VALUES('personal',?,?,?,?)",[('stale','ready',None,900),('expired','provider_cooldown',999,990),('later','provider_cooldown',1200,990),('first','provider_cooldown',1100,990)])
   result=read_runtime(db,'personal',1000)
   self.assertEqual(result['queued'],105);self.assertEqual(result['waiting_reasons'],{'ready':100,'awaiting_readiness':2,'provider_cooldown':2,'awaiting_category_approval':1})
   self.assertEqual(result['wait_detail']['code'],'ready')
