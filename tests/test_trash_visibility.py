"""Trash is a location view, not a deletion of historical classification."""
import unittest
from contextlib import closing
from test_batch3 import Base
from email_agent.domain.message import EmailMessage
from email_agent.domain.message_category import MessageCategoryAssignment

class TrashVisibilityTests(Base):
 def fixture(self):
  for id,labels in [('active',('INBOX',)),('trashed',('TRASH',))]:
   self.messages.save(EmailMessage(id,'personal','Synthetic <mail@example.test>','Synthetic invoice',100,labels))
   self.assignments.assign(MessageCategoryAssignment('personal',id,'bills','manual'))
 def test_legacy_category_list_counts_search_and_restore(self):
  self.fixture();before=self.assignments.message_details('personal','trashed')
  def mailbox():return self.management.mailbox('personal','bills',state='all')
  self.assertEqual([r['message_id'] for r in mailbox()['items']],['active'])
  self.assertEqual(mailbox()['counts']['all'],1)
  self.assertEqual(self.assignments.category_counts('personal')['bills']['all'],1)
  self.assertNotIn('trashed',[r['message_id'] for r in self.messages.search_local('personal')])
  self.assertNotIn('trashed',[r.id for r in self.messages.list_by_account('personal',include_trash=False)])
  self.assertIn('trashed',[r.id for r in self.messages.list_by_account('personal')])
  self.assertIn('trashed',[r['message_id'] for r in self.messages.search_local('personal',label='TRASH')])
  self.messages.update_labels('personal','trashed',('INBOX',))
  self.assertEqual(mailbox()['counts']['all'],2)
  self.assertEqual(self.assignments.message_details('personal','trashed')['category_id'],before['category_id'])
  self.assertEqual(self.assignments.message_details('personal','trashed')['source'],'manual')
 def test_canonical_root_facets_and_legacy_section_exclude_trash(self):
  self.fixture()
  from email_agent.application.canonical_taxonomy import CanonicalTaxonomy
  from email_agent.infrastructure.database.canonical_taxonomy_store import SQLiteCanonicalTaxonomyStore
  import sqlite3
  with closing(sqlite3.connect(self.messages.database_path)) as db, db:
   db.execute('CREATE TABLE semantic_frames(account_id TEXT,message_id TEXT,payload TEXT,input_fingerprint TEXT,PRIMARY KEY(account_id,message_id))')
   db.execute('CREATE TABLE semantic_profiles(account_id TEXT,category_id TEXT,definition TEXT)')
  s=SQLiteCanonicalTaxonomyStore(self.messages.database_path,self.root/'data/categories.db');s.initialize();service=CanonicalTaxonomy(s);service.migrate(service.preview()['id'])
  result=self.management.mailbox('personal','finance',state='all')
  self.assertEqual(result['total'],1);self.assertEqual(result['counts']['all'],1)
  self.assertEqual(sum(r['count'] for r in result['sections']),1)
  self.assertEqual(sum(r['count'] for r in result['document_counts']),1)
  self.assertEqual(next(c for c in self.management.categories('personal') if c['id']=='finance')['counts']['all'],1)
  self.assertEqual(self.management.mailbox('personal','bills',state='all')['total'],1)
  self.messages.update_labels('personal','trashed',('INBOX',))
  self.assertEqual(self.management.mailbox('personal','finance',state='all')['total'],2)
 def test_account_isolation_and_known_trash_even_with_inbox_label(self):
  self.messages.save(EmailMessage('same-id','personal','sender@example.test','Synthetic',100,('INBOX','TRASH')))
  self.messages.save(EmailMessage('same-id','university','sender@example.test','Synthetic',100,('INBOX',)))
  for account in ('personal','university'):self.assignments.assign(MessageCategoryAssignment(account,'same-id','bills','manual'))
  self.assertEqual(self.management.mailbox('personal','bills',state='all')['total'],0)
  self.assertEqual(self.management.mailbox('university','bills',state='all')['total'],1)
