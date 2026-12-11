"""Actual SQLite/API projection preserves legacy membership and manual choices."""
import unittest,json
import test_canonical_api as fixture
from email_agent.application.semantic_mail import SEMANTIC_VERSION,local_frame
from email_agent.application.control_center import pending_reason,organization_state

class CategoryDimensionTests(unittest.TestCase):
 setUp=fixture.CanonicalAPITests.setUp
 add=fixture.CanonicalAPITests.add
 api=fixture.CanonicalAPITests.api
 def seed(self,kind='receipt',stage='Shipped'):
  self.add('parcel','Synthetic shipping evidence');self.messages.record_search_content('personal','parcel','Your order has shipped. Payment receipt attached.',complete=True)
  store=self.app.state.semantic_organizer.store
  with store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id='orders',source='manual',status='classified' WHERE message_id='parcel'")
  row=store.message_row('personal','parcel');f=local_frame(row);f.update(source='local',understood=True,confidence=.95,analysis_reason=None,status=stage,message_type=kind,dimensions={'document_type':kind,'workflow_stage':stage.lower(),'payment_status':'paid'})
  store.put_frame(row,f,SEMANTIC_VERSION)
 def test_root_section_document_and_status_can_be_filtered_together(self):
  api=self.api();self.seed()
  result=api.get('/api/category-mailbox/personal/shopping?state=all&section=orders&document=receipt&outcome=shipped').json()
  self.assertEqual(result['total'],1);item=result['items'][0]
  self.assertEqual((item['primary_category_id'],item['section_category_id'],item['facets']['document_type'],item['facets']['outcome']),('shopping','orders','receipt','shipped'))
  self.assertEqual(item['classification_status'],'classified')
  self.assertEqual(api.get('/api/category-mailbox/personal/shopping?document=receipt&outcome=delivered').json()['total'],0)
  self.assertEqual(api.get('/api/category-mailbox/university/shopping?document=receipt&outcome=shipped').json()['total'],0)
  with self.app.state.hybrid_store.connect() as db:self.assertEqual(db.execute("SELECT source FROM message_category_assignments WHERE message_id='parcel'").fetchone()[0],'manual')
 def test_manual_record_status_is_preserved_in_filters_and_invalidates_cache(self):
  api=self.api();self.seed()
  with self.app.state.hybrid_store.connect() as db:
   db.execute("UPDATE message_category_assignments SET category_id='bills' WHERE message_id='parcel'")
   db.execute("INSERT INTO domain_records(account_id,record_key,kind,payload) VALUES('personal','bill-record','bill',?)",(json.dumps({'fields':{},'sources':[{'message_id':'parcel'}]}),))
   db.execute("INSERT INTO domain_record_overrides VALUES('personal','bill-record','payment_status',?)",(json.dumps('unpaid'),))
  self.assertEqual(api.get('/api/category-mailbox/personal/finance?outcome=unpaid').json()['total'],1)
  with self.app.state.hybrid_store.connect() as db:db.execute("UPDATE domain_record_overrides SET value=? WHERE record_key='bill-record'",(json.dumps('paid'),))
  self.assertEqual(api.get('/api/category-mailbox/personal/finance?outcome=unpaid').json()['total'],0)
  result=api.get('/api/category-mailbox/personal/finance?outcome=paid').json();self.assertEqual(result['total'],1);self.assertEqual(result['items'][0]['facets']['payment_status'],'paid')
 def test_changed_body_invalidates_cached_facets_without_reclassification(self):
  api=self.api();self.seed();url='/api/category-mailbox/personal/shopping?document=receipt&outcome=shipped'
  self.assertEqual(api.get(url).json()['total'],1)
  self.messages.record_search_content('personal','parcel','Order not shipped. Previous message was incorrect.',complete=True)
  self.assertEqual(api.get(url).json()['total'],0)
  with self.app.state.hybrid_store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM hybrid_attempts').fetchone()[0],0)
 def test_expired_cooldown_and_stale_busy_are_not_live_wait_reasons(self):
  self.assertEqual(pending_reason('waiting_cloud','provider_cooldown',99,98,100),'awaiting_readiness')
  self.assertEqual(pending_reason('waiting_cloud','provider_busy',None,10,100),'awaiting_readiness')
  self.assertEqual(organization_state(True,[],3,{'quality_escalation':3}),'Needs stronger evidence')
  self.assertEqual(organization_state(True,[{}],3,{'provider_cooldown':3}),'Processing')
 def test_monitor_and_control_use_same_account_scoped_runtime(self):
  api=self.api()
  control=api.get('/api/control/personal?activity_only=true').json()
  monitor=api.get('/api/hybrid/personal/organization-monitor').json()
  self.assertEqual(control['state'],monitor['runtime_state']);self.assertEqual(control['wait_detail'],monitor['wait_detail'])

 def test_single_verified_shipment_does_not_create_an_automatic_section(self):
  api=self.api();self.seed(kind='shipment_notice')
  with self.app.state.semantic_organizer.store.connect() as db:
   raw=db.execute("SELECT payload FROM semantic_frames WHERE message_id='parcel'").fetchone()[0]
   frame=json.loads(raw);frame.update(quality_verified=True)
   db.execute("UPDATE semantic_frames SET payload=? WHERE message_id='parcel'",(json.dumps(frame),))
  result=api.get('/api/category-mailbox/personal/shopping?state=all').json()
  # The explicit legacy Orders membership stays untouched.
  self.assertEqual(result['items'][0]['section_id'],'orders')
  from email_agent.infrastructure.database.canonical_mailbox import canonical_mailbox
  store=self.app.state.semantic_organizer.store
  with store.connect() as db:path=db.execute('PRAGMA database_list').fetchone()[2]
  result=canonical_mailbox(path,'personal','orders',['orders'],'all','','newest',0,50)
  item=next(i for i in result['items'] if i['message_id']=='parcel')
  self.assertEqual(item['section_id'],'unresolved')
  self.assertEqual(item['facets']['outcome'],'shipped')
  other=api.get('/api/category-mailbox/university/shopping?state=all').json()
  self.assertNotIn('parcel',[i['message_id'] for i in other['items']])
