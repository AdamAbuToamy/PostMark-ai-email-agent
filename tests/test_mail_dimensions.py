"""Independent saved dimensions never manufacture a category or a workflow fact."""
import unittest
from datetime import date
from email_agent.application.mail_dimensions import dimensions

class DimensionTests(unittest.TestCase):
 def frame(self,**values):return dict(source='local',understood=True,confidence=.95,analysis_reason=None,**values)
 def test_receipt_and_shipping_are_independent_of_payment(self):
  f=self.frame(message_type='receipt',status='Shipped',dimensions={'payment_status':'paid'})
  d=dimensions(f,'shopping');self.assertEqual((d['document_type'],d['outcome'],d['payment_status']),('receipt','shipped','paid'))
  self.assertEqual(dimensions(f,'orders'),d)
 def test_negation_uncertainty_and_incomplete_content_are_not_statuses(self):
  for status in ('not delivered','will be delivered','unknown',None):self.assertEqual(dimensions(self.frame(status=status),'shopping')['outcome'],'unknown')
  self.assertEqual(dimensions(self.frame(status='delivered',workflow_needs_escalation=True),'shopping')['outcome'],'unknown')
  self.assertEqual(dimensions(self.frame(status='delivered'),'shopping',complete=False)['outcome'],'unknown')
 def test_saved_types_and_statuses_are_not_permanent_sections(self):
  for stage,want in [('Awaiting pickup','pickup'),('out_for_delivery','out_for_delivery'),('returned','returned'),('refund_completed','refunded')]:self.assertEqual(dimensions(self.frame(status=stage),'shopping')['outcome'],want)
  for raw in ('קבלה','إيصال','order_receipt'):self.assertEqual(dimensions(self.frame(message_type=raw),'shopping')['document_type'],'receipt')
 def test_bill_deadlines_require_a_parseable_date_and_do_not_erase_paid(self):
  frame=self.frame(status='Payment due',attributes={'due_date':'2026-11-03'})
  self.assertEqual(dimensions(frame,'finance',today=date(2026,11,1))['outcome'],'due_soon')
  self.assertEqual(dimensions(frame,'finance',today=date(2026,11,4))['outcome'],'overdue')
  frame['status']='Paid';self.assertEqual(dimensions(frame,'finance',today=date(2026,11,4))['outcome'],'paid')
 def test_topics_use_saved_meaning_not_sender_or_category_identity(self):
  for root,typ,want in [('education','assignment','assignments'),('education','exam_schedule','exams'),('security','verification_code','verification'),('people','personal_correspondence','conversations'),('promotions','newsletter','newsletters')]:self.assertEqual(dimensions(self.frame(message_type=typ),root)['topic'],want)
  self.assertEqual(dimensions(self.frame(message_type='unknown'),'education')['topic'],'unknown')
 def test_utility_and_subscription_receipts_are_purpose_views_not_vendor_categories(self):
  cases=[('electricity_invoice','Your electricity bill. Amount due: 50 USD.','electricity','invoice'),('water_bill_receipt','קבלה על חשבון מים. סכום ששולם: 50 ILS','water','receipt'),('receipt','Payment receipt\nSubscription renewal. Total paid: $10.','subscription_receipts','receipt')]
  for kind,body,topic,document in cases:
   result=dimensions(self.frame(message_type=kind),'finance',body=body)
   self.assertEqual((result['topic'],result['document_type']),(topic,document))
  self.assertEqual(dimensions(self.frame(message_type='promotion'),'promotions',body='Sale on electricity and water subscriptions')['topic'],'promotions')
 def test_explicit_local_payment_can_fill_unqualified_model_metadata(self):
  f=self.frame(message_type='unknown',document_quality_verified=False,workflow_needs_escalation=True)
  local=self.frame(category_hint='bills',message_type='Invoice',status='Paid')
  result=dimensions(f,'finance',local=local)
  self.assertEqual((result['document_type'],result['payment_status']),('invoice','paid'))
  self.assertEqual(dimensions(f,'shopping',local=local)['outcome'],'unknown')
 def test_pickup_code_requires_pickup_state_and_current_body(self):
  f=self.frame(message_type='pickup_notice',status='Awaiting pickup')
  result=dimensions(f,'shopping',body='Your parcel is ready for pickup. Pickup code: AB1234')
  self.assertEqual((result['topic'],result['pickup_code']),('pickup_with_code','AB1234'))
  self.assertNotIn('pickup_code',dimensions(self.frame(message_type='security_notice'),'security',body='Pickup code: AB1234'))
 def test_pickup_fact_is_independent_of_unrelated_footer_questions_and_model_quality(self):
  f=self.frame(message_type='unknown',workflow_needs_escalation=True)
  body='Your parcel is ready for pickup. Pickup code: AB1234. Need help? Contact support.'
  self.assertEqual(dimensions(f,'shopping',body=body)['pickup_code'],'AB1234')
  for body in ('If your parcel is ready for pickup, use pickup code AB1234.','Your parcel is not ready for pickup. Pickup code: AB1234.','Was your parcel delivered?'):
   result=dimensions(f,'shopping',body=body);self.assertEqual(result['outcome'],'unknown');self.assertNotIn('pickup_code',result)

 def test_future_shipping_does_not_become_a_completed_event(self):
  from email_agent.application.literal_mail_facts import facts
  cases=[('Order confirmed',"Your order is confirmed. We will let you know when your order is on the way.",'ordered'),('Ready to ship','Your order is packed and ready to be shipped out.','processing'),('Order update','Your order has shipped and will arrive tomorrow.','shipped'),('עדכון הזמנה','נודיע לך כאשר החבילה נשלחה.',None),('تحديث الطلب','سوف نخبرك عندما تم الشحن.',None)]
  for subject,body,expected in cases:
   with self.subTest(subject=subject):
    observed=facts(subject,body)
    self.assertEqual(observed['outcome'].known if 'outcome' in observed else None,expected)
 def test_future_shipping_is_not_reintroduced_by_facet_projection(self):
  frame=self.frame(message_type='unknown',status=None,workflow_needs_escalation=True)
  result=dimensions(frame,'shopping',body='Your order is packed and ready to be shipped out.',subject='Ready to ship')
  self.assertEqual((result['document_type'],result['outcome']),('order_updates','processing'))

 def test_repair_only_local_unqualified_fulfillment_and_is_idempotent(self):
  from email_agent.application.literal_mail_facts import repair_fulfillment
  frame=dict(source='mistral',status_source='local',status='shipped',workflow_quality_score=.7,dimensions={'workflow_stage':'shipped','document_type':'shipping_notice'},attributes={'section_name':'Shipment Confirmation'},document_quality_verified=False)
  fixed=repair_fulfillment(frame,'Order confirmed','Your order is confirmed. We will let you know when your order is on the way.')
  self.assertEqual(fixed['status'],'ordered');self.assertEqual(fixed['dimensions']['document_type'],'order_confirmation')
  self.assertEqual(fixed['attributes']['section_name'],'Order confirmation')
  self.assertEqual(frame['status'],'shipped')
  self.assertIsNone(repair_fulfillment(fixed,'Order confirmed','Your order is confirmed.'))
  self.assertIsNone(repair_fulfillment(dict(frame,workflow_quality_score=.99),'Order confirmed','Your order is confirmed.'))
  self.assertIsNone(repair_fulfillment(dict(frame,status_source='manual'),'Order confirmed','Your order is confirmed.'))
 def test_negative_readiness_does_not_become_processing(self):
  from email_agent.application.literal_mail_facts import facts
  self.assertNotIn('outcome',facts('Order update','Your order is not ready to ship.'))
