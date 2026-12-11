"""An approved label is not a catch-all; grounding and capabilities still apply."""
import unittest
from email_agent.application.organization_decision import category_family,scope_conflict

class CategoryScopeIntegrityTests(unittest.TestCase):
 def setUp(self):
  self.catalog=[dict(id='custom-promo',name='Promotions & Newsletters',kind='root'),dict(id='codes',name='Verification',kind='section',parent_id='custom-promo')]
 def test_exact_known_root_name_has_scope_even_without_a_learned_profile(self):
  self.assertEqual(category_family('custom-promo',self.catalog),'promotions')
  self.assertEqual(category_family('codes',self.catalog),'promotions')
  self.assertIsNone(category_family('other',[dict(id='other',name='Other')]))
 def test_verified_orders_and_security_cannot_be_put_in_promotions_or_its_sections(self):
  for kind in ('order_confirmation','pickup_notice','security_notice','invoice'):
   f=dict(quality_verified=True,document_quality_verified=True,message_type=kind)
   self.assertTrue(scope_conflict(f,'custom-promo',self.catalog))
   self.assertTrue(scope_conflict(f,'codes',self.catalog))
 def test_unknown_or_unqualified_document_claim_does_not_invent_a_conflict(self):
  self.assertFalse(scope_conflict(dict(quality_verified=True,document_quality_verified=False,message_type='invoice'),'custom-promo',self.catalog))
  self.assertFalse(scope_conflict(dict(quality_verified=True,document_quality_verified=True,message_type='newsletter'),'custom-promo',self.catalog))
 def test_legacy_category_hint_is_not_independently_verified_document_evidence(self):
  f=dict(quality_verified=True,document_quality_verified=True,message_type='event_announcement',category_hint='education')
  self.assertFalse(scope_conflict(f,'custom-promo',self.catalog))
 def test_utility_invoice_cannot_pass_as_an_order_but_mixed_order_mail_is_not_promo(self):
  from email_agent.application.direct_review import conflict_reason
  frame=dict(attributes={'category_domain':'shopping'},primary_intent='A promotional offer')
  self.assertEqual(conflict_reason(frame,dict(subject='Your electricity bill',excerpt='Electricity invoice. Amount due 50 USD.')), 'utility_bill_is_finance_not_an_order')
  self.assertIsNone(conflict_reason(frame,dict(subject='Order confirmation',excerpt='Thank you for your order. A discount code is also included.')))
  self.assertEqual(conflict_reason(frame,dict(subject='Special offer',excerpt='Special offer: items in your cart. Complete your purchase.')), 'promotional_intent_and_offer_evidence_conflict_with_order')
