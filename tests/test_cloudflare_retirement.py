import unittest
from email_agent.infrastructure.ai.hybrid_providers import JSONTransport,cloudflare_endpoint

class CloudflareRetirementTests(unittest.TestCase):
 def test_retired_model_is_unavailable_not_an_infinite_request_retry(self):
  transport=JSONTransport(cloudflare_endpoint('a'*32),'fake-key');transport.last_capacity={}
  for code,payload in [(410,{'errors':[{'code':5028,'message':'Retired'}]}),(404,{'errors':[{'code':5028,'message':'Retired'}]})]:
   failure=transport._failure(payload,code)
   self.assertEqual(failure.state,'model_unavailable')
   self.assertEqual(failure.safe_context['reason_class'],'model_retired')
 def test_unrelated_rejection_is_not_retirement(self):
  transport=JSONTransport(cloudflare_endpoint('a'*32),'fake-key');transport.last_capacity={}
  self.assertEqual(transport._failure({'errors':[{'code':999}]},400).state,'provider_request_rejected')
