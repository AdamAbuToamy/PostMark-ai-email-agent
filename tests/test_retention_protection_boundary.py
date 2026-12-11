import unittest,time
from unittest.mock import patch
from email_agent.application.promotional_cleanup import eligible_ad
from email_agent.domain.message import EmailMessage
class RetentionProtectionBoundaryTests(unittest.TestCase):
 def decision(self):return {'source':'automatic','retention':{'contract':'inbox-retention-1','action':'trash','confidence':.99,'protected_value':False,'advertising':True,'evidence':[{'quote':'fixture'}],'verified_at':time.time(),'reason':'fixture'}}
 def test_protected_order_updates_cannot_be_trashed_by_retention_override(self):
  for subject,body in [('Your order has been delivered','Your order has been delivered. Track your package.'),('Your invoice is ready','Your payment receipt and invoice are attached.'),('Security alert','A new sign-in to your account was detected.')]:
   with self.subTest(subject=subject):
    m=EmailMessage('fixture','personal','store@example.test',subject,0,('INBOX','CATEGORY_UPDATES'))
    allowed,reason=eligible_ad(m,self.decision(),[],0,body,True)
    self.assertFalse(allowed);self.assertEqual(reason,'Transactional or sensitive evidence protected')
 def test_verified_advertising_still_eligible(self):
  m=EmailMessage('fixture','personal','store@example.test','Special discount sale',0,('INBOX','CATEGORY_PROMOTIONS'))
  allowed,_=eligible_ad(m,self.decision(),[],0,'Special discount sale. Shop now and save 20%.',True)
  self.assertTrue(allowed)
 def test_review_invitation_is_not_a_transaction_solely_due_to_order_reference(self):
  from email_agent.application.local_understanding import understand
  for sender in ('merchant@example.test','another@different.test'):
   m=EmailMessage('fixture','personal',sender,'Order 123456: how did it go?',0,('INBOX','CATEGORY_UPDATES'))
   body='Review your order and earn rewards. Rate your purchase and tell us what you think.'
   self.assertTrue(understand(m,body).protected)  # Classification remains unchanged.
   self.assertTrue(eligible_ad(m,self.decision(),[],0,body,True)[0])
   for change in ({'confidence':.97},{'verified_at':time.time()-90000},{'evidence':[]},{'protected_value':True}):
    d=self.decision();d['retention'].update(change)
    self.assertFalse(eligible_ad(m,d,[],0,body,True)[0])
 def test_review_call_to_action_cannot_hide_actual_records(self):
  for subject,body in [
   ('Your 2 packages have delivery updates','Check the latest progress inside. Review your order and earn rewards.'),
   ('Order 123456: how did it go?','Review your order. Your order has been delivered. Tracking number 123456.'),
   ('Order 123456: how did it go?','Review your order. Invoice number 123. Total paid $20.00.'),
   ('Order 123456: how did it go?','Review your order. Your password has been changed.'),
   ('Order 123456: details','Here are your items. Optional offers below.')]:
   with self.subTest(subject=subject,body=body):
    m=EmailMessage('fixture','personal','merchant@example.test',subject,0,('INBOX','CATEGORY_UPDATES'))
    self.assertFalse(eligible_ad(m,self.decision(),[],0,body,True)[0])
 def test_campaigns_are_not_limited_to_review_requests_or_one_account(self):
  cases=[
   ('New course announcement','Join us for an optional public workshop. Register now for this advertised event.','news@campus.ac.il',()),
   ('קורס חדש לציבור','מוזמנים לאירוע פתוח. להרשמה ופרטים על ההצעה החדשה.','news@campus.ac.il',()),
   ('Weekly digest','Special offer on the optional subscription. Get a discount today.','news@merchant.test',(('list-id','<campaigns.example>'),)),
   ('Optional software upgrades','A paid plan offers additional tools. You can explore the optional features.','news@software.test',())]
  cases.append(('Public course announcement','A new optional workshop is open to all visitors. Tickets become available on Sunday.','news@campus.ac.il',()))
  for account in ('personal','university'):
   for subject,body,sender,headers in cases:
    with self.subTest(account=account,subject=subject):
     m=EmailMessage('fixture',account,sender,subject,0,('INBOX','CATEGORY_UPDATES'),headers)
     self.assertTrue(eligible_ad(m,self.decision(),[],0,body,True)[0])
 def test_campaign_markers_do_not_override_shipping_or_confirmed_enrollment(self):
  for subject,body,sender in [
   ('Package AE040571770 has an update','Check your package status. Special offer below.','news@merchant.test'),
   ('New course announcement','Join us. Your registration is confirmed. Your class schedule is attached.','news@campus.ac.il'),
   ('קורס חדש','מוזמנים. הרשמתך אושרה. פרטי הרישום שלך מצורפים.','news@campus.ac.il'),
   ('Weekly digest','Special offer. Invoice number 123. Total paid $20.00.','news@merchant.test')]:
   m=EmailMessage('fixture','personal',sender,subject,0,('INBOX',),(('list-id','<campaigns.example>'),))
   self.assertFalse(eligible_ad(m,self.decision(),[],0,body,True)[0])
 def test_subject_or_image_only_cannot_authorize_discarding_university_mail(self):
  m=EmailMessage('fixture','university','news@campus.ac.il','New course announcement',0,('INBOX',))
  for body in ('[image]','[image]<https://example.test/event>'):
   self.assertFalse(eligible_ad(m,self.decision(),[],0,body,True)[0])
if __name__=='__main__':unittest.main()
