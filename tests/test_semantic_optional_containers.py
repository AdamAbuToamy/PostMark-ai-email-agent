"""Only redundant empty containers normalize; actual facts/actions remain strict."""
import json,unittest
from email_agent.application.provider_qualification import request_data
from email_agent.application.semantic_mail import validate_batch,local_frame

class OptionalContainerTests(unittest.TestCase):
    def setUp(self):
        self.rows,self.summaries,*_=request_data([dict(id='synthetic-security',subject='Password changed',body='Your password was changed. Secure your account if this was not you.')])
        self.frame=dict(id='m0',primary_intent='Account security notice',message_type='security_notice',category_id='security',status=None,entity=None,sensitivities=['security'],confidence=.98,evidence=[dict(field='excerpt',quote='Your password was changed.')],attributes=[],related_ids=[])
    def validate(self):
        return validate_batch(json.dumps(dict(frames=[self.frame],changes=[])),self.summaries,{'m0':local_frame(self.rows['m0'])},['other','security'])
    def test_empty_nested_action_and_blank_optional_quote_are_noops(self):
        self.frame['changes']=[];self.frame['evidence'].insert(0,dict(field='subject',quote=''))
        frames,changes,issues=self.validate()
        self.assertEqual(issues,[]);self.assertEqual(changes,[])
        self.assertEqual(frames['m0']['evidence'],[dict(field='excerpt',quote='Your password was changed.')])
        self.assertNotIn('changes',frames['m0'])
    def test_empty_only_evidence_still_fails(self):
        self.frame['evidence']=[dict(field='excerpt',quote='')]
        frames,_,issues=self.validate();self.assertEqual(frames,{});self.assertTrue(issues)
    def test_fabricated_nonempty_quote_still_fails(self):
        self.frame['evidence']+=[dict(field='subject',quote=''),dict(field='excerpt',quote='A fabricated offer of employment')]
        frames,_,issues=self.validate();self.assertEqual(frames,{});self.assertIn('evidence_quote_not_in_input',[i['code'] for i in issues])
    def test_nested_nonempty_actions_and_unknown_fields_still_fail(self):
        for key,value in [('changes',[{'action':'create'}]),('unexpected',[])]:
            with self.subTest(key=key):
                self.frame[key]=value;frames,_,issues=self.validate();self.assertEqual(frames,{});self.assertTrue(issues);self.frame.pop(key)
    def test_quote_count_limit_cannot_be_bypassed_with_empty_entries(self):
        self.frame['evidence']+=[dict(field='subject',quote='')]*4
        frames,_,issues=self.validate();self.assertEqual(frames,{});self.assertTrue(issues)
    def test_null_optional_metadata_does_not_block_primary_or_invent_submission(self):
        self.frame['attributes']=[dict(key='application_context',value=None),dict(key='payment_status',value=None)]
        frames,_,issues=self.validate();self.assertFalse(issues)
        self.assertNotIn('application_context',frames['m0']['attributes'])
        self.assertNotIn('payment_status',frames['m0']['attributes'])
if __name__=='__main__':unittest.main()
