import json,unittest
import test_tag_store as fixture
from email_agent.application.tag_analysis import request
from email_agent.domain.category_icons import CATEGORY_ICON_LIBRARY

class ModelIconTests(unittest.TestCase):
 def setUp(self):
  self.fixture=fixture.TagStoreTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
  self.store=self.fixture.store;self.semantic=self.fixture.base.store
  self.fixture.save(self.fixture.rows[:3]);self.context=self.store.context('personal');self.root=self.context['roots'][0]['id']
 def choose(self,key='flask-conical',context=None,id=None):
  self.store.record_icons('personal',json.dumps(dict(icon_choices=[dict(concept_id=id or self.root,icon_key=key)])),context or self.context,None)
 def test_model_catalog_matches_frontend_and_is_part_of_authorized_batch(self):
  from pathlib import Path
  text=Path('frontend/src/components/categoryIcons.ts').read_text()
  for key in CATEGORY_ICON_LIBRARY:self.assertIn(key,text)
  _,data,schema=request('personal',self.fixture.rows[:2],self.context)
  self.assertEqual(data['icon_library'],CATEGORY_ICON_LIBRARY)
  from email_agent.application.tag_wire_ids import identifiers
  self.assertIn(identifiers(self.context)[self.root],data['icon_review_targets'])
  self.assertNotIn(self.root,data['icon_review_targets'])
  self.assertIn('icon_choices',schema['properties'])
 def test_model_icon_survives_publication_and_updates_existing_fallback(self):
  self.choose();ids=[r['message_id'] for r in self.fixture.rows[:3]]
  id=self.store.propose_node('personal',[self.root],ids);proposal=next(p for p in self.semantic.proposals('personal') if p['id']==id)
  result=self.fixture.base.engine.decide('personal',id,proposal['fingerprint'],True)
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT icon_key FROM taxonomy.categories WHERE id=?',(result['category_ids'][0],)).fetchone()[0],'flask-conical')
 def test_invalid_or_foreign_icon_choices_are_ignored_without_changing_mail(self):
  before=self.store.current_records('personal')
  self.choose('not-an-icon');self.choose(id='foreign-account-concept')
  self.assertEqual(self.store.current_records('personal'),before)
  self.assertIsNone(self.store.context('personal')['roots'][0]['icon_key'])
 def test_stale_definition_cannot_receive_an_icon_from_old_model_context(self):
  with self.semantic.connect() as db,db:db.execute("UPDATE tag_concepts SET scope='A different current meaning' WHERE id=?",(self.root,))
  self.choose()
  self.assertIsNone(self.store.context('personal')['roots'][0]['icon_key'])
 def test_existing_custom_icon_is_preserved(self):
  ids=[r['message_id'] for r in self.fixture.rows[:3]];id=self.store.propose_node('personal',[self.root],ids)
  proposal=next(p for p in self.semantic.proposals('personal') if p['id']==id)
  result=self.fixture.base.engine.decide('personal',id,proposal['fingerprint'],True);category=result['category_ids'][0]
  with self.semantic.connect() as db,db:db.execute("UPDATE taxonomy.categories SET icon_key='shield' WHERE id=?",(category,))
  self.choose()
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT icon_key FROM taxonomy.categories WHERE id=?',(category,)).fetchone()[0],'shield')

 def test_model_choice_updates_an_existing_folder_without_touching_assignments(self):
  ids=[r['message_id'] for r in self.fixture.rows[:3]];id=self.store.propose_node('personal',[self.root],ids)
  proposal=next(p for p in self.semantic.proposals('personal') if p['id']==id)
  category=self.fixture.base.engine.decide('personal',id,proposal['fingerprint'],True)['category_ids'][0]
  with self.semantic.connect() as db:before=[tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
  self.choose()
  with self.semantic.connect() as db:
   self.assertEqual(db.execute('SELECT icon_key FROM taxonomy.categories WHERE id=?',(category,)).fetchone()[0],'flask-conical')
   self.assertEqual(before,[tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')])
