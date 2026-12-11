import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from email_agent.workers import server_oauth
from email_agent.infrastructure.gmail.auth import GmailAuthenticator
from email_agent.infrastructure.gmail.capabilities import MODIFY_SCOPE


class ServerOAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/'tokens').mkdir()
        self.readonly=self.root/'tokens/personal.json';self.readonly.write_text('old readonly')
        self.modify=self.root/'tokens/personal.modify.json';self.modify.write_text('old modify')

    def run_cli(self,modify=False,email='owner@example.invalid',error=None):
        scope=[MODIFY_SCOPE] if modify else GmailAuthenticator.SCOPES
        credentials=Mock(valid=True,refresh_token='synthetic-refresh',granted_scopes=scope)
        credentials.to_json.return_value='{"synthetic":"new"}'
        flow=Mock();flow.run_local_server.return_value=credentials
        if error:flow.run_local_server.side_effect=error
        with patch.dict(os.environ,{'EMAIL_AGENT_PROJECT_ROOT':str(self.root),'EMAIL_AGENT_DEPLOYMENT':'server','EMAIL_AGENT_DRY_RUN':'false'}), \
             patch.object(sys,'argv',['server_oauth','--account','personal','--email','owner@example.invalid']+(['--modify'] if modify else [])), \
             patch('google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file',return_value=flow) as factory, \
             patch('email_agent.infrastructure.gmail.client.GmailClient') as client,contextlib.redirect_stdout(io.StringIO()):
            client.return_value.get_profile.return_value={'emailAddress':email}
            server_oauth.main()
        return factory,flow

    def test_default_is_separate_readonly_identity_verified_offline_grant(self):
        factory,flow=self.run_cli()
        self.assertEqual(factory.call_args.args[1],GmailAuthenticator.SCOPES)
        self.assertEqual(flow.run_local_server.call_args.kwargs['host'],'127.0.0.1')
        self.assertEqual(flow.run_local_server.call_args.kwargs['bind_addr'],'0.0.0.0')
        self.assertEqual(flow.run_local_server.call_args.kwargs['port'],61333)
        self.assertFalse(flow.run_local_server.call_args.kwargs['open_browser'])
        self.assertEqual(self.readonly.read_text(),'{"synthetic":"new"}')
        self.assertEqual(self.modify.read_text(),'old modify')

    def test_explicit_modify_does_not_replace_readonly_or_enable_cleanup(self):
        factory,_=self.run_cli(modify=True)
        self.assertEqual(factory.call_args.args[1],[MODIFY_SCOPE])
        self.assertEqual(self.readonly.read_text(),'old readonly')
        self.assertEqual(self.modify.read_text(),'{"synthetic":"new"}')

    def test_wrong_mailbox_or_timeout_preserves_existing_grants(self):
        with self.assertRaisesRegex(ValueError,'Wrong mailbox'):self.run_cli(email='different@example.invalid')
        with self.assertRaises(TimeoutError):self.run_cli(error=TimeoutError('synthetic timeout'))
        self.assertEqual(self.readonly.read_text(),'old readonly');self.assertEqual(self.modify.read_text(),'old modify')

    def test_dry_run_never_starts_google_authorization(self):
        with patch.dict(os.environ,{'EMAIL_AGENT_DEPLOYMENT':'server','EMAIL_AGENT_DRY_RUN':'true'}), \
             patch.object(sys,'argv',['server_oauth','--account','personal','--email','owner@example.invalid']), \
             patch('google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file') as flow, \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):server_oauth.main()
            flow.assert_not_called()
