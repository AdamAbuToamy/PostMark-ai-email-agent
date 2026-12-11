"""Lossless normalization of real JSON-object provider quotation lengths."""
import json
import unittest
from email_agent.application.semantic_mail import validate_batch,local_frame


class LiteralEvidenceTests(unittest.TestCase):
    def validate(self,quote,body=None,other=None):
        body=quote if body is None else body
        row=dict(account_id='personal',message_id='m',subject='',sender='',headers={},body=body,labels=[],content_complete=True,decision={})
        summary=dict(id='m0',subject='',excerpt=body,history_context='')
        evidence=[dict(field='excerpt',quote=quote)]+(other or [])
        frame=dict(id='m0',category_id='other',primary_intent='Correspondence',message_type='Message',status=None,entity=None,sensitivities=[],confidence=.96,evidence=evidence,attributes=[],related_ids=[])
        return validate_batch(json.dumps(dict(frames=[frame],changes=[])),[summary],{'m0':local_frame(row)},['other'])

    def test_long_literal_quote_is_split_without_losing_any_text(self):
        for quote in ('Payment received. '*25,'تم استلام الدفعة. '*25,'התשלום התקבל. '*25):
            frames,_,issues=self.validate(quote)
            self.assertEqual(issues,[])
            evidence=frames['m0']['evidence']
            self.assertTrue(all(0<len(e['quote'])<=180 for e in evidence))
            self.assertEqual(''.join(e['quote'] for e in evidence),quote)

    def test_long_fabricated_quote_is_rejected(self):
        frames,_,issues=self.validate('Payment received. '*25,body='Payment is still unpaid.')
        self.assertEqual(frames,{})
        self.assertTrue(issues)

    def test_overlong_evidence_keeps_original_rejection_instead_of_truncating(self):
        for quote,other in [('x'*721,[]),('x'*541,[dict(field='excerpt',quote='x')])]:
            frames,_,issues=self.validate(quote,other=other)
            self.assertFalse(frames)
            self.assertTrue(issues)

    def test_short_fabricated_and_spliced_quotes_still_rejected(self):
        for quote in ('Paid in full','Payment ... received'):
            frames,_,issues=self.validate(quote,body='Payment was not received')
            self.assertFalse(frames)
            self.assertEqual(issues[0]['code'],'evidence_quote_not_in_input')
