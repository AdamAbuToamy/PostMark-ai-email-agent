"""Full review is not primary-category coverage; counts use one scoped population."""
import json,time,unittest
from unittest.mock import Mock,patch
import test_hybrid_api as fixture
from email_agent.infrastructure.database.control_center_store import SQLiteControlCenterStore
from email_agent.infrastructure.database.continuous_store import ContinuousStore
from email_agent.application.semantic_mail import SEMANTIC_VERSION
from email_agent.application.hybrid_organizer import HybridOrganizer

class ReviewProgressTests(unittest.TestCase):
 setUp=fixture.HybridAPITests.setUp
 api=fixture.HybridAPITests.api
 add=fixture.HybridAPITests.add
 def setup_review(self):
  self.api();self.work=self.app.state.hybrid_store
  from email_agent.infrastructure.database.canonical_taxonomy_store import SQLiteCanonicalTaxonomyStore
  SQLiteCanonicalTaxonomyStore(self.messages.database_path,self.root/'data/categories.db').initialize()
  self.organizer=self.app.state.hybrid_organizer.organizer
  self.status=SQLiteControlCenterStore(ContinuousStore(self.messages.database_path,self.messages))
  self.before=self.status.progress('personal')['review'];self.other_before=self.status.progress('university')['review']
 def seed(self,id,document=False,kind='receipt',workflow=False,manual=False,trash=False,body=True):
  self.add(id,'Synthetic evidence')
  if body:self.messages.record_search_content('personal',id,'Receipt for a synthetic service. Total paid: 10 USD.',complete=True)
  with self.work.connect() as db:
   db.execute("UPDATE message_category_assignments SET category_id='finance',status='classified',source=? WHERE message_id=?",('manual' if manual else 'automatic',id))
   if trash:db.execute("UPDATE messages SET label_ids='[\"TRASH\"]' WHERE message_id=?",(id,))
   db.execute("UPDATE mail_work SET status='done' WHERE message_id=? AND stage='local'",(id,))
  if body:
   row=self.organizer.store.message_row('personal',id)
   frame=dict(source='mistral',provider='mistral',model='synthetic-fixture',understood=True,quality_verified=True,confidence=.99,analysis_reason=None,sensitivities=[],evidence=[dict(field='excerpt',quote='Receipt for a synthetic service.')],attributes={},message_type=kind,dimensions=dict(primary_category='finance',document_type=kind),input_coverage=dict(body_complete=True),workflow_needs_escalation=workflow)
   if document:frame['document_quality_verified']=True
   self.organizer.store.put_frame(row,frame,SEMANTIC_VERSION)
 def test_primary_read_is_distinct_from_complete_grouping_and_partitions_reconcile(self):
  self.setup_review()
  for id,options in [('primary',{}),('complete',{'document':True}),('unknown',{'document':True,'kind':'unknown'}),('workflow',{'document':True,'workflow':True}),('body',{'body':False}),('manual',{'manual':True}),('trash',{'trash':True})]:self.seed(id,**options)
  p=self.status.progress('personal');r=p['review']
  self.assertEqual(r['total']-self.before['total'],5);self.assertEqual(r['analyzed']-self.before['analyzed'],4);self.assertEqual(r['complete']-self.before['complete'],1)
  self.assertEqual((r['needs_ai']-self.before['needs_ai'],r['needs_organization']-self.before['needs_organization']),(1,4))
  self.assertEqual((r['excluded_manual']-self.before['excluded_manual'],r['excluded_trash']-self.before['excluded_trash']),(1,1))
  self.assertEqual(sum(r[k] for k in ('needs_body','needs_primary','needs_details','waiting_grouping','complete')),r['total'])
  self.assertGreater(p['organized'],r['complete'])
  self.assertEqual(self.status.progress('university')['review'],self.other_before)
 def test_changed_body_no_longer_counts_as_analyzed(self):
  self.setup_review();self.seed('changed',document=True)
  self.assertEqual(self.status.progress('personal')['review']['complete'],1)
  self.messages.record_search_content('personal','changed','Changed current evidence requiring new analysis.',complete=True)
  r=self.status.progress('personal')['review'];self.assertEqual(r['analyzed'],self.before['analyzed']);self.assertEqual(r['needs_ai'],self.before['needs_ai']+1)
 def test_legacy_details_are_queued_once_without_resetting_retry_limits(self):
  self.setup_review();self.seed('legacy')
  with self.work.connect() as db:db.execute('DELETE FROM semantic_dimension_reviews')
  self.assertEqual(self.work.reconcile_dimensions('personal'),1)
  self.assertEqual(self.work.reconcile_dimensions('personal'),0)
  with self.work.connect() as db:db.execute("UPDATE semantic_dimension_reviews SET attempts=3,due=9999999999")
  self.assertEqual(self.work.reconcile_dimensions('personal'),0)
  with self.work.connect() as db:self.assertEqual(tuple(db.execute('SELECT attempts,due FROM semantic_dimension_reviews').fetchone()),(3,9999999999))
 def test_pending_details_receive_a_slot_even_with_primary_work_ready(self):
  self.setup_review();agent=self.app.state.hybrid_organizer
  with patch.object(self.work,'metadata_turn',return_value=True),patch.object(self.organizer.store,'local_policy',return_value={'enabled':True}),patch('email_agent.application.hybrid_metadata.HybridMetadataOrganizer.step',return_value={'status':'metadata_verified'}) as metadata,patch.object(agent,'step',side_effect=AssertionError('Primary lane must yield its periodic detail slot')):
   self.assertEqual(agent.batch('personal')['status'],'metadata_verified');metadata.assert_called_once()
