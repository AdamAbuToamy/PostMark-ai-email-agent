"""Bounded category reads; synthetic DBs, no workers, Gmail or model calls."""
import json,unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock,patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
import test_root_consolidation as fixture
from email_agent.api.canonical_taxonomy import scope_readiness,register_canonical_taxonomy


class TaxonomyReadTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.RootConsolidationTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.store=self.case.store;self.evidence=self.case.evidence
 def drafts(self):
  ids=[]
  for root in self.case.roots:
   messages=[r['message_id'] for r in self.evidence.current_records('personal',root)]
   ids.append(self.evidence.propose_node('personal',[root],messages))
  return [p for p in self.store.proposals('personal') if p['id'] in ids]
 def client(self):
  app=FastAPI();app.state.semantic_organizer=SimpleNamespace(store=self.store)
  register_canonical_taxonomy(app,self.case.fixture.base.base.messages,self.store.categories)
  return TestClient(app)
 def test_historical_cards_never_open_scope_check_connections(self):
  store=Mock()
  old=dict(status='applied',payload=dict(source='tag_pipeline',action='create',tag_path=['retired']))
  self.assertEqual(scope_readiness(store,'personal',[old]*2000),{})
  store.connect.assert_not_called()
 def test_duplicate_drafts_check_each_root_once_with_one_connection(self):
  choices=self.drafts();self.case.enable()
  with patch.object(self.store,'connect',wraps=self.store.connect) as connect:
   result=scope_readiness(self.store,'personal',choices*200)
  self.assertEqual(connect.call_count,1)
  self.assertEqual(result,{r:False for r in self.case.roots})
 def test_active_query_excludes_historical_payloads_without_losing_history(self):
  choices=self.drafts()
  before_active={p['id'] for p in self.store.proposals('personal',active_only=True)}
  before_all=len(self.store.proposals('personal'))
  with self.store.connect() as db,db:
   old=choices[0]
   for i in range(200):
    db.execute("INSERT INTO semantic_taxonomy_proposals(id,account_id,proposal_key,payload,fingerprint,status) VALUES(?,?,?,?,?,'applied')",('history-'+str(i),'personal','history-'+str(i),json.dumps(old['payload']),old['fingerprint']))
  active=self.store.proposals('personal',active_only=True)
  self.assertEqual({p['id'] for p in active},before_active)
  self.assertTrue({p['id'] for p in choices}<=before_active)
  self.assertEqual(len(self.store.proposals('personal')),before_all+200)
 def test_api_active_read_preserves_scope_gates_and_historical_access(self):
  choices=self.drafts();self.case.enable()
  with self.store.connect() as db,db:
   old=choices[0]
   db.execute("INSERT INTO semantic_taxonomy_proposals(id,account_id,proposal_key,payload,fingerprint,status) VALUES('historic','personal','historic',?,?,'applied')",(json.dumps(old['payload']),old['fingerprint']))
  client=self.client()
  active=client.get('/api/taxonomy/personal?active_only=true')
  self.assertEqual(active.status_code,200)
  self.assertTrue(all(not p['scope_review_ready'] for p in active.json()['proposals']))
  self.assertNotIn('historic',{p['id'] for p in active.json()['proposals']})
  self.assertIn('historic',{p['id'] for p in client.get('/api/taxonomy/personal').json()['proposals']})
 def test_category_counts_use_one_aggregation_and_keep_label_rules(self):
  self.case.publish()
  with self.store.connect() as db,db:
   db.execute("UPDATE messages SET label_ids=? WHERE account_id='personal' AND message_id='review-0'",(json.dumps(['TRASH']),))
   db.execute("UPDATE messages SET label_ids=? WHERE account_id='personal' AND message_id='review-3'",(json.dumps(['SPAM']),))
  client=self.client();canonical=client.app.state.canonical_taxonomy.store
  connect=canonical.connect;queries=[]
  @contextmanager
  def traced():
   with connect() as db:
    db.set_trace_callback(queries.append);yield db
  with patch.object(canonical,'connect',traced):
   result=canonical.snapshot('personal')
  counts={r['id']:r['count'] for r in result['roots']}
  paths=self.evidence.published_paths('personal')
  self.assertEqual(counts[paths[(self.case.roots[0],)]],2)
  self.assertEqual(counts[paths[(self.case.roots[1],)]],3)
  self.assertEqual(sum('COUNT(*)' in q and 'message_category_assignments' in q for q in queries),1)



 def test_combined_unpublished_drafts_are_one_named_category_proposal(self):
  originals={p['id'] for p in self.drafts()};self.case.enable()
  proposal,_,_=self.case.proposal();before=self.case.assignments()
  response=self.client().get('/api/taxonomy/personal?active_only=true')
  self.assertEqual(response.status_code,200)
  choices=response.json()['proposals'];combined=next(p for p in choices if p['id']==proposal['id'])
  self.assertEqual(combined['name'],proposal['payload']['name'])
  self.assertEqual(combined['merge_kind'],'combine_proposals')
  self.assertEqual(combined['merge_roots'],[])
  self.assertFalse(originals.intersection(p['id'] for p in choices))
  self.assertEqual(self.case.assignments(),before)

 def test_existing_category_merge_retains_real_published_source_ids(self):
  self.case.publish();self.case.enable();proposal,_,_=self.case.proposal()
  response=self.client().get('/api/taxonomy/personal?active_only=true')
  self.assertEqual(response.status_code,200)
  value=response.json();combined=next(p for p in value['proposals'] if p['id']==proposal['id'])
  roots={r['id'] for r in value['roots']}
  self.assertEqual(combined['merge_kind'],'existing_categories')
  self.assertEqual(len(combined['merge_roots']),2)
  self.assertTrue(all(s['category_id'] in roots for s in combined['merge_sources']))


if __name__=='__main__':unittest.main()
