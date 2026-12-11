import json,unittest
from email_agent.application.semantic_fit import fit_request,validate_fit

class FitWireLimitTests(unittest.TestCase):
 def test_request_explicitly_repeats_existing_current_source_limit(self):
  row=dict(account_id='personal',message_id='fixture',subject='Fixture subject',sender='sender@example.test',headers={},labels=[],body='Complete current fixture evidence',content_complete=True,decision=dict(category_id='fixture',source='automatic'))
  node=dict(name='Fixture purpose',purpose='One exact current purpose',kind='section')
  data,schema,_,_=fit_request({'m0':(row,node)},{})
  maximum=schema['properties']['assessments']['items']['properties']['checks']['items']['properties']['evidence']['maxItems']
  self.assertEqual(data['evidence_format']['max_current_spans_per_criterion'],maximum)
  self.assertEqual(maximum,3)
 def test_four_current_handles_are_still_rejected_not_silently_dropped(self):
  summary=dict(id='m0',excerpt='Complete current fixture evidence. '*30)
  value=dict(assessments=[dict(id='m0',verdict='fit',purpose='Exact current purpose',reason='Fixture supplied four valid handles',checks=[dict(criterion_id='definition',satisfied=True,evidence=['m0:excerpt:'+str(i) for i in range(4)])])])
  with self.assertRaisesRegex(ValueError,'Evidence'):
   validate_fit(json.dumps(value),[summary],{'m0':{'definition':dict(mode='required')}})
