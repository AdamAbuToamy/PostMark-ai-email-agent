import unittest,time,json
from copy import deepcopy
from email_agent.application.promotional_cleanup import eligible_ad
from email_agent.domain.message import EmailMessage
from email_agent.application.tag_analysis import validate,request
import test_tag_analysis as fixture

class AIRetentionTests(unittest.TestCase):
 def setUp(self):
  self.body='This is an unsolicited seasonal advertising offer. Save 20% on our optional product range.'
  self.message=EmailMessage('x','personal','advertiser@store.example','Optional seasonal offer',1,('INBOX','CATEGORY_PROMOTIONS'))
  self.decision=dict(category_id='organic-user-approved-root',source='automatic',status='classified',retention=dict(action='trash',confidence=.99,reason='Optional unsolicited advertisement with no retained obligation',evidence=[dict(quote=self.body)],verified_at=time.time()))
 def allowed(self,message=None,decision=None,include=True,body=None):return eligible_ad(message or self.message,decision or self.decision,[],int(time.time()*1000),self.body if body is None else body,include)[0]
 def test_historical_mail_requires_explicit_scope_and_fresh_ai_evidence(self):
  self.assertFalse(self.allowed(include=False));self.assertTrue(self.allowed())
  for change in [dict(action='keep'),dict(confidence=.9),dict(verified_at=time.time()-90000),dict(evidence=[])]:
   d=deepcopy(self.decision);d['retention'].update(change);self.assertFalse(self.allowed(decision=d))
 def test_manual_sensitive_important_and_missing_body_are_protected(self):
  self.assertFalse(self.allowed(decision={**self.decision,'source':'manual'}));self.assertFalse(self.allowed(body=''))
  self.assertFalse(self.allowed(body='Your invoice payment is due for your university tuition.'))
  self.assertFalse(self.allowed(message=EmailMessage('x','personal','a@store.example','Optional offer',1,('INBOX','IMPORTANT'))))
  self.assertFalse(self.allowed(message=EmailMessage('x','personal','a@store.example','Optional offer',1,('TRASH',))))
 def test_retention_proof_must_belong_to_current_message(self):
  cls=next(v for k,v in vars(fixture).items() if isinstance(v,type) and issubclass(v,unittest.TestCase) and k!='ClassificationContextSizeTests')
  case=cls();case.setUp();value=deepcopy(case.value)
  proof=value['analyses'][0]['evidence']
  value['analyses'][0]['retention']=dict(action='trash',confidence=.99,reason='Optional advertising',evidence=proof)
  self.assertEqual(validate(json.dumps(value),case.rows,case.summaries,case.context)[0].retention['action'],'trash')
  value['analyses'][0]['retention']['evidence']=[dict(source_id='foreign:excerpt:0')]
  with self.assertRaises(ValueError):validate(json.dumps(value),case.rows,case.summaries,case.context)

 def test_legacy_missing_retention_cannot_loop_under_active_historical_policy(self):
  cls=next(v for k,v in vars(fixture).items() if isinstance(v,type) and issubclass(v,unittest.TestCase) and k!='ClassificationContextSizeTests')
  case=cls();case.setUp()
  with self.assertRaises(ValueError):validate(json.dumps(case.value),case.rows,case.summaries,case.context,require_retention=True)

 def test_ai_alone_cannot_remove_ordinary_personal_correspondence(self):
  ordinary=EmailMessage('x','personal','person@example.org','A personal note',1,('INBOX',))
  self.assertFalse(self.allowed(message=ordinary))
