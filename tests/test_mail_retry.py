import unittest,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from email_agent.application.mail_retry import retry_seconds
from email_agent.infrastructure.gmail.request_policy import RequestGate,GmailCooldownError

class MailRetryTests(unittest.TestCase):
 def test_provider_retry_after_and_gate_deadline_are_preserved(self):
  self.assertEqual(retry_seconds(SimpleNamespace(retry_at=4600),now=1000),3600)
  self.assertEqual(retry_seconds(SimpleNamespace(resp={'retry-after':'1800'}),now=1000),1800)
  self.assertEqual(retry_seconds(TimeoutError(),now=1000),60)
 def test_long_gmail_cooldown_is_reported_without_sleeping_inside_a_worker(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'gate';path.write_text('4600');sleep=Mock();gate=RequestGate(path,clock=lambda:1000,sleep=sleep)
   with self.assertRaises(GmailCooldownError) as error:
    with gate.request():self.fail('No request during known cooldown')
   self.assertEqual(error.exception.retry_at,4600);sleep.assert_not_called()
