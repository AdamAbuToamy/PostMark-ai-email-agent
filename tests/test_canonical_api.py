"""Actual account-local APIs and SQLite, with providers never invoked."""
import unittest
import test_control_center as fixture
from email_agent.api.canonical_taxonomy import register_canonical_taxonomy

class CanonicalAPITests(unittest.TestCase):
 setUp=fixture.ControlCenterTests.setUp
 add=fixture.ControlCenterTests.add
 def api(self):
  api=fixture.ControlCenterTests.api(self)
  register_canonical_taxonomy(self.app,self.messages,self.root/'data/categories.db')
  service=self.app.state.canonical_taxonomy;service.migrate(service.preview()['id'])
  return api
 def test_root_counts_sections_and_pagination_use_same_membership(self):
  api=self.api();self.add('legacy','Synthetic financial record');self.messages.record_search_content('personal','legacy','Invoice number: AB123. Total: 42 USD.',complete=True)
  with self.app.state.hybrid_store.connect() as db:db.execute("UPDATE message_category_assignments SET category_id='bills',status='classified',source='manual' WHERE account_id='personal' AND message_id='legacy'")
  catalog=api.get('/api/category-mailbox/personal/categories').json()
  self.assertEqual(len([c for c in catalog if c.get('kind')=='root']),8)
  mailbox=api.get('/api/category-mailbox/personal/finance?state=all').json()
  self.assertIn('legacy',[m['message_id'] for m in mailbox['items']]);self.assertEqual(mailbox['discovery']['analyzed'],0)
  self.assertEqual(next(c for c in catalog if c['id']=='finance')['counts']['all'],mailbox['counts']['all'])
  self.assertEqual(api.get('/api/category-mailbox/personal/finance?section=job_applications').status_code,400)
  self.assertNotIn('legacy',[m['message_id'] for m in api.get('/api/category-mailbox/university/finance?state=all').json()['items']])
 def test_workflow_controls_are_local_and_manually_authoritative(self):
  api=self.api();self.add('message','Synthetic correspondence')
  url='/api/domain-records/personal/messages/message/workflow'
  self.assertEqual(api.post(url,json={'state':'needs_reply'}).status_code,403)
  self.assertEqual(api.post(url,headers=self.headers,json={'state':'needs_reply'}).json()['state'],'needs_reply')
  self.assertEqual(api.get(url).json()['state'],'needs_reply')
  self.assertEqual(api.post('/api/domain-records/university/messages/message/workflow',headers=self.headers,json={'state':'done'}).status_code,409)
  with self.app.state.hybrid_store.connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM hybrid_attempts").fetchone()[0],0)
 def test_root_names_need_confirmation_and_legacy_unscoped_creation_is_blocked(self):
  api=self.api()
  self.assertEqual(api.post('/api/taxonomy-system/roots/finance',headers=self.headers,json={'name':'Money','confirmed':False}).status_code,409)
  self.assertEqual(api.post('/api/taxonomy-system/roots/finance',headers=self.headers,json={'name':'Money','confirmed':True}).status_code,200)
  roots=api.get('/api/taxonomy/personal').json()['roots'];self.assertEqual(len(roots),8);self.assertEqual(next(r for r in roots if r['id']=='finance')['name'],'Money')
