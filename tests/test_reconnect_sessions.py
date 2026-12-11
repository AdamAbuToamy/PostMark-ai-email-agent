import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from email_agent.infrastructure.gmail.reconnect_session import ReconnectSession
from email_agent.infrastructure.gmail.auth import GmailAuthenticator
from email_agent.infrastructure.gmail.capabilities import MODIFY_SCOPE


class ReconnectSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        (self.root/'tokens').mkdir();self.read=self.root/'tokens/personal.json';self.write=self.root/'tokens/personal.modify.json'
        self.read.write_text('old readonly');self.write.write_text('old modify')
        self.flows=[]
        def factory(path,scopes,**kwargs):
            flow=Mock();flow.authorization_url.return_value=('https://accounts.google.com/fixture','state-'+str(len(self.flows)))
            flow.credentials.valid=True;flow.credentials.refresh_token='fixture-refresh';flow.credentials.scopes=scopes;flow.credentials.granted_scopes=scopes
            flow.credentials.has_scopes.return_value=True;flow.credentials.to_json.return_value=json.dumps(dict(scopes=scopes))
            flow.oauth2session.token={};self.flows.append(flow);return flow
        p=patch('email_agent.infrastructure.gmail.reconnect_session.InstalledAppFlow.from_client_secrets_file',side_effect=factory);p.start();self.addCleanup(p.stop)
        p=patch('email_agent.infrastructure.gmail.reconnect_session.GmailClient');self.client=p.start();self.addCleanup(p.stop)
        self.client.return_value.get_profile.return_value=dict(emailAddress='owner@example.test')
        self.activate=Mock();self.session=ReconnectSession(self.root,'personal','owner@example.test','http://localhost:5555/callback',self.activate)

    def start(self):return self.session.start(self.session.ticket)

    def test_one_account_link_chains_exact_separate_grants_and_activates_only_after_both(self):
        self.start();self.session.complete('state-0','code')
        self.assertEqual(json.loads(self.read.read_text())['scopes'],GmailAuthenticator.SCOPES)
        self.assertEqual(self.write.read_text(),'old modify');self.activate.assert_not_called()
        self.session.complete('state-1','code')
        self.assertEqual(json.loads(self.write.read_text())['scopes'],[MODIFY_SCOPE]);self.activate.assert_called_once_with('personal')
        self.assertTrue(self.session.status()['cleanup_enabled'])

    def test_wrong_ticket_state_and_replayed_callback_never_write(self):
        with self.assertRaises(PermissionError):self.session.start('wrong')
        self.start()
        with self.assertRaises(PermissionError):self.session.complete('foreign','code')
        self.session.complete('state-0','code')
        with self.assertRaises(PermissionError):self.session.complete('state-0','code')
        self.assertEqual(self.write.read_text(),'old modify')

    def test_wrong_google_account_preserves_both_files(self):
        self.start();self.client.return_value.get_profile.return_value=dict(emailAddress='wrong@example.test')
        with self.assertRaisesRegex(ValueError,'Wrong Google account'):self.session.complete('state-0','code')
        self.assertEqual(self.read.read_text(),'old readonly');self.assertEqual(self.write.read_text(),'old modify')

    def test_broad_or_missing_offline_grant_never_replaces_readonly_file(self):
        self.start();self.flows[0].credentials.granted_scopes=[MODIFY_SCOPE]
        with self.assertRaises(ValueError):self.session.complete('state-0','code')
        self.assertEqual(self.read.read_text(),'old readonly');self.activate.assert_not_called()

    def test_cancelled_consent_preserves_original_tokens_and_does_not_activate(self):
        self.start();self.session.complete('state-0',error='access_denied')
        self.assertEqual(self.read.read_text(),'old readonly');self.assertEqual(self.write.read_text(),'old modify')
        self.activate.assert_not_called()

    def test_repeated_start_reuses_pending_grant_instead_of_issuing_more_tokens(self):
        self.start();self.start();self.start();self.assertEqual(len(self.flows),1)
        self.assertEqual(self.flows[0].authorization_url.call_args.kwargs['access_type'],'offline')
        self.assertEqual(self.flows[0].authorization_url.call_args.kwargs['include_granted_scopes'],'false')

    def test_time_limited_refresh_metadata_is_reported_without_credentials(self):
        self.start();self.flows[0].oauth2session.token=dict(refresh_token_expires_in=604800,refresh_token='never-report-this')
        self.session.complete('state-0','code')
        self.assertEqual(self.session.status()['refresh_grant_expires_in']['readonly'],604800)
        self.assertNotIn('never-report-this',json.dumps(self.session.status()))

    def test_activation_failure_keeps_verified_grants_and_records_pending_activation(self):
        self.start();self.session.complete('state-0','code');self.activate.side_effect=TimeoutError()
        self.session.complete('state-1','code')
        self.assertTrue(self.session.connected);self.assertFalse(self.session.cleanup_enabled)
        self.assertEqual(json.loads(self.write.read_text())['scopes'],[MODIFY_SCOPE])
