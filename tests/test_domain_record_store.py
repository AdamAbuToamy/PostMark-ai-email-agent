"""Real SQLite revisions, chronological updates and manual overrides; no providers."""
import unittest
import test_local_organization_agent as fixture
from email_agent.application.canonical_taxonomy import CanonicalTaxonomy
from email_agent.infrastructure.database.canonical_taxonomy_store import SQLiteCanonicalTaxonomyStore
from email_agent.infrastructure.database.domain_record_store import SQLiteDomainRecords
from email_agent.application.message_records import DomainRecords
from email_agent.application.semantic_mail import local_frame,SEMANTIC_VERSION

class RecordStoreTests(unittest.TestCase):
 setUp=fixture.LocalAgentTests.setUp
 add=fixture.LocalAgentTests.add
 def setup_store(self):
  c=SQLiteCanonicalTaxonomyStore(self.path,self.root/'data/categories.db');c.initialize();service=CanonicalTaxonomy(c);service.migrate(service.preview()['id'])
  self.records=SQLiteDomainRecords(self.path,self.store);self.records.initialize();self.record_service=DomainRecords(self.records)
 def bill(self,id,body):
  self.add(id,'Synthetic financial record');self.messages.record_search_content('personal',id,body,complete=True)
  row=self.store.message_row('personal',id);frame=local_frame(row);frame.update(source='local',understood=True,analysis_reason=None,quality_verified=True,suggested_category_id='finance',confidence=.95)
  self.store.put_frame(row,frame,SEMANTIC_VERSION)
 def test_unchanged_frame_does_not_repeat_history_and_manual_status_wins(self):
  self.setup_store();self.bill('bill','Invoice number: AB123. Total: 42 USD. Payment received.')
  self.assertEqual(self.records.reconcile('personal'),1);self.assertEqual(self.records.reconcile('personal'),0)
  record=self.record_service.list('personal','bill')[0]
  self.record_service.override('personal',record['id'],'payment_status','unpaid')
  self.bill('followup','Invoice number: AB123. Total: 42 USD. Payment received.')
  self.records.reconcile('personal');self.assertEqual(self.record_service.list('personal','bill')[0]['fields']['payment_status'],'unpaid')
  with self.assertRaises(ValueError):self.record_service.override('university',record['id'],'payment_status','paid')
 def test_semantic_revision_same_second_is_not_lost(self):
  self.setup_store();self.bill('bill','Invoice number: AB123. Total: 42 USD. Payment received.');self.records.reconcile('personal')
  row=self.store.message_row('personal','bill');frame=dict(row['semantic']);frame.setdefault('dimensions',{})['document_type']='invoice';self.store.put_frame(row,frame,SEMANTIC_VERSION)
  self.assertEqual(self.records.reconcile('personal'),1);self.assertEqual(self.records.reconcile('personal'),0)
 def test_manual_workflow_is_account_scoped_and_never_changes_category(self):
  self.setup_store();self.bill('bill','Invoice number: AB123. Total: 42 USD. Payment received.')
  before=self.store.message_row('personal','bill')['decision']
  self.assertEqual(self.record_service.set_workflow('personal','bill','needs_reply')['state'],'needs_reply')
  self.records.reconcile('personal');self.assertEqual(self.record_service.workflow('personal','bill')['state'],'needs_reply')
  self.assertEqual(self.store.message_row('personal','bill')['decision'],before)
  with self.assertRaises(ValueError):self.record_service.workflow('university','bill')
  with self.assertRaises(ValueError):self.record_service.set_workflow('personal','bill','sent')
 def test_different_invoice_issuers_do_not_merge_identical_invoice_numbers(self):
  from email_agent.application.message_records import records
  a=dict(account_id='personal',message_id='a',body='Invoice number: AB123. Payment received.',sender='billing@one.invalid',content_complete=True)
  b={**a,'message_id':'b','sender':'billing@two.invalid'};f=dict(understood=True,dimensions={'primary_category':'finance'})
  self.assertNotEqual(records(a,f)[0]['key'],records(b,f)[0]['key'])
