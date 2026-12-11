import unittest
from email_agent.application.message_records import records,masked_fields
class GroundedRecordsTests(unittest.TestCase):
 def row(self,body,id='m'):return dict(account_id='personal',message_id=id,body=body,content_complete=True,sender='synthetic@example.invalid')
 def frame(self,category,attrs=None):return dict(understood=True,source='fixture',entity=None,attributes=attrs or {},dimensions={'primary_category':category})
 def test_multilingual_bills_separate_paid_unpaid_and_unknown(self):
  for body,expected in [('Invoice number: AB123. Total: 42 USD. Payment received.','Paid'),('חשבונית מספר AB123. סכום: 42 ILS. טרם שולם.','Payment due'),('فاتورة رقم AB123. المبلغ: 42 USD. غير مدفوعة.','Payment due'),('Invoice number: AB123. Total: 42 USD. Open the payment link.',None)]:
   with self.subTest(body=body):
    value=records(self.row(body),self.frame('finance'))[0]['fields'];self.assertEqual(value['payment_status'],expected);self.assertEqual(value['invoice_number'],'AB123');self.assertEqual(value['amount'],'42')
 def test_missing_unquoted_values_are_not_filled_or_links_followed(self):
  f=self.frame('finance',{'amount':'100','due_date':'2030-01-01','payment_link':'https://example.invalid/pay?token=private'})
  result=records(self.row('Your financial statement is attached.'),f)[0]['fields'];self.assertIsNone(result['amount']);self.assertIsNone(result['due_date']);self.assertIsNone(result['payment_host'])
  self.assertEqual(masked_fields({'invoice_number':'AB123456'})['invoice_number'],'…3456')
 def test_job_ads_are_not_applications_and_same_company_does_not_merge_positions(self):
  self.assertEqual(records(self.row('Apply now to our open jobs!'),self.frame('career')),[])
  a=records(self.row('Thank you for applying for the developer position. Your application was received.','a'),self.frame('career'))
  b=records(self.row('Thank you for applying for the developer position. Your application was received.','b'),self.frame('career'))
  self.assertTrue(a);self.assertNotEqual(a[0]['key'],b[0]['key'])
 def test_general_academic_notices_do_not_invent_course_names(self):
  self.assertEqual(records(self.row('University administration announces an office closure.'),self.frame('education')),[])
  course=records(self.row('Course CS123. The assignment deadline is announced.'),self.frame('education'))[0]
  self.assertEqual(course['fields']['course_id'],'CS123');self.assertIsNone(course['fields']['course_name'])
 def test_incomplete_or_uncertain_frames_cannot_create_records(self):
  row=self.row('Invoice number: AB123. Total: 42 USD.');row['content_complete']=False
  self.assertEqual(records(row,self.frame('finance')),[])
