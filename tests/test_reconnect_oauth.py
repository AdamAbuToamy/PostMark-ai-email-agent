import pathlib,tempfile,unittest,json
from unittest.mock import Mock,patch
from email_agent.workers.reconnect_oauth import reconnect_readonly
from email_agent.infrastructure.gmail.auth import GmailAuthenticator
from email_agent.infrastructure.gmail.capabilities import MODIFY_SCOPE

class ReconnectTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=pathlib.Path(self.temp.name);(self.root/'tokens').mkdir()
  self.token=self.root/'tokens/personal.json';self.token.write_text('existing readonly');self.modify=self.root/'tokens/personal.modify.json';self.modify.write_text('existing modify')
  self.fresh=Mock();self.fresh.has_scopes.return_value=True;self.fresh.granted_scopes=GmailAuthenticator.SCOPES;self.fresh.to_json.return_value=json.dumps(dict(token='synthetic',scopes=GmailAuthenticator.SCOPES))
  self.flow=patch('email_agent.workers.reconnect_oauth.InstalledAppFlow');self.flows=self.flow.start();self.addCleanup(self.flow.stop);self.flows.from_client_secrets_file.return_value.run_local_server.return_value=self.fresh
  self.client=patch('email_agent.workers.reconnect_oauth.GmailClient');self.clients=self.client.start();self.addCleanup(self.client.stop);self.clients.return_value.get_profile.return_value=dict(emailAddress='owner@example.test')
 def test_matching_identity_atomically_updates_only_readonly_token(self):
  reconnect_readonly(self.root,'personal','owner@example.test')
  self.assertEqual(json.loads(self.token.read_text())['scopes'],GmailAuthenticator.SCOPES);self.assertEqual(self.modify.read_text(),'existing modify');self.assertEqual(self.token.stat().st_mode&0o777,0o600)
  self.flows.from_client_secrets_file.assert_called_once_with(str(self.root/'credentials.json'),GmailAuthenticator.SCOPES)
 def test_wrong_identity_leaves_both_tokens_unchanged(self):
  self.clients.return_value.get_profile.return_value=dict(emailAddress='wrong@example.test')
  with self.assertRaisesRegex(ValueError,'Wrong Google account'):reconnect_readonly(self.root,'personal','owner@example.test')
  self.assertEqual(self.token.read_text(),'existing readonly');self.assertEqual(self.modify.read_text(),'existing modify')
 def test_broad_grant_cannot_replace_readonly_credentials(self):
  self.fresh.granted_scopes=[MODIFY_SCOPE]
  with self.assertRaisesRegex(ValueError,'separate readonly'):reconnect_readonly(self.root,'personal','owner@example.test')
  self.assertEqual(self.token.read_text(),'existing readonly');self.clients.assert_not_called()
 def test_declined_or_expired_consent_preserves_existing_token(self):
  self.flows.from_client_secrets_file.return_value.run_local_server.side_effect=TimeoutError()
  with self.assertRaises(TimeoutError):reconnect_readonly(self.root,'personal','owner@example.test')
  self.assertEqual(self.token.read_text(),'existing readonly')
 def test_unknown_account_or_ambiguous_email_never_starts_oauth(self):
  for account,email in [('other','owner@example.test'),('personal','Owner <owner@example.test>'),('personal','not-an-address')]:
   with self.assertRaises(ValueError):reconnect_readonly(self.root,account,email)
  self.flows.from_client_secrets_file.assert_not_called()