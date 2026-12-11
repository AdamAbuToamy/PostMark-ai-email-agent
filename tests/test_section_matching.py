import unittest
from email_agent.application.section_matching import match_sections

class SectionMatchingTests(unittest.TestCase):
 def test_singletons_and_pairs_do_not_create_sections(self):
  assigned,names=match_sections([(str(i),{'section_label':'Group '+str(i//2)}) for i in range(6)])
  self.assertEqual((assigned,names),({},{}))
 def test_small_groups_reuse_shared_document_evidence(self):
  rows=[(str(i),{'section_label':'Different '+str(i//2),'document_type':'shipping_notice','outcome':'shipped'}) for i in range(6)]
  assigned,names=match_sections(rows)
  self.assertEqual(len(names),1);self.assertEqual(len(assigned),6)
 def test_competing_groups_choose_one_and_do_not_leave_messages_unsectioned(self):
  rows=[(str(i),{'section_label':'Shipped' if i%2 else 'Shipping notice','document_type':'shipping_notice','outcome':'shipped'}) for i in range(6)]
  assigned,names=match_sections(rows)
  self.assertEqual(len(names),1);self.assertEqual(len(assigned),6)
 def test_removes_small_groups_after_resolving_overlap(self):
  rows=[(str(i),{'section_label':'Purchase records' if i<3 else 'Special records','document_type':'receipt'}) for i in range(5)]
  assigned,names=match_sections(rows)
  self.assertEqual(len(assigned),5);self.assertEqual(len(names),1)
 def test_unknown_evidence_is_not_forced_into_any_group(self):
  assigned,names=match_sections([(str(i),{'document_type':'unknown','outcome':'unknown'}) for i in range(4)])
  self.assertFalse(assigned);self.assertFalse(names)

 def test_more_than_eight_supported_groups_are_not_silently_discarded(self):
  rows=[(str(i),{'section_label':'Distinct topic '+str(i//3)}) for i in range(30)]
  assigned,names=match_sections(rows)
  self.assertEqual(len(assigned),30);self.assertEqual(len(names),10)
 def test_pickup_is_not_stranded_by_other_large_groups(self):
  rows=[('large-'+str(i),{'section_label':'Topic '+str(i//10)}) for i in range(90)]
  rows += [('pickup-'+str(i),{'document_type':'pickup_notice','outcome':'pickup','section_label':'Pickup confirmations'}) for i in range(3)]
  assigned,names=match_sections(rows)
  self.assertTrue(all('pickup-'+str(i) in assigned for i in range(3)))
  self.assertEqual(len({assigned['pickup-'+str(i)] for i in range(3)}),1)
  self.assertEqual(names[assigned['pickup-0']],'Delivery & collection')
 def test_synonymous_model_groups_merge_without_claiming_new_facts(self):
  rows=[(str(i),{'section_label':name}) for i,name in enumerate(['Shipments','Shipment confirmations','Shipping updates','Shipped','Shipping notice','Shipping'])]
  assigned,names=match_sections(rows)
  self.assertEqual(len(assigned),6);self.assertEqual(len(names),1)
  self.assertTrue(all('document_type' not in f for _,f in rows))

 def test_fulfillment_stages_and_languages_share_one_section_with_distinct_tags(self):
  labels=['Shipping','Shipment confirmations','Delivery Updates','Ready for pickup','מוכן לאיסוף','جاهز للاستلام','تم الاستلام','Delivered','done','מוכן']
  rows=[(str(i),{'section_label':name,'document_type':'pickup_notice' if i%2 else 'shipping_notice','outcome':'pickup' if i%2 else 'shipped'}) for i,name in enumerate(labels)]
  original=[dict(f) for _,f in rows]
  assigned,names=match_sections(rows)
  self.assertEqual(len(assigned),10);self.assertEqual(set(names.values()),{'Delivery & collection'})
  self.assertEqual([f for _,f in rows],original)
 def test_orders_reviews_and_support_synonyms_do_not_create_microgroups(self):
  labels=['Order Confirmation/Updates','Order Confirmation & Status','Order Closures','Review Requests','Order Reviews','Review Prompts','Customer Service','Customer Support','Dispute Resolutions']
  assigned,names=match_sections([(str(i),{'section_label':name}) for i,name in enumerate(labels)])
  self.assertEqual(len(assigned),9);self.assertEqual(set(names.values()),{'Order confirmations & updates','Reviews & feedback','Support & disputes'})
 def test_done_alone_cannot_become_delivery_evidence_or_a_section(self):
  assigned,names=match_sections([(str(i),{'section_label':'done'}) for i in range(3)])
  self.assertEqual((assigned,names),({},{}))

 def test_meaningful_specializations_and_academic_reviews_are_not_customer_feedback(self):
  from email_agent.application.section_matching import group_meaning
  for name in ('Water bills','Electricity invoices','Peer review','Community service'):
   meaning=group_meaning(name)
   self.assertNotIn(meaning[0],{'reviews','support','payments'})
