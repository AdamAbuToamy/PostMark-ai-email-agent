import json
from pathlib import Path
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock,patch
from google.auth.exceptions import RefreshError
from email_agent.infrastructure.private_files import is_private
from email_agent.infrastructure.gmail.auth import GmailAuthenticator
from email_agent.infrastructure.gmail.capabilities import AccountGmail
from email_agent.infrastructure.gmail.credential_file import atomic_write,token_lock,revision,TokenChangedError,bounded_request


class CredentialPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'tokens').mkdir()
        self.path=self.root/'tokens/personal.json';self.path.write_text('old readonly')
        self.modify=self.root/'tokens/personal.modify.json';self.modify.write_text('old modify')

    def fresh(self,expired=True):
        value=Mock(expired=expired,valid=True,refresh_token='fixture-refresh')
        value.has_scopes.return_value=True;value.to_json.return_value='new private credential'
        return value

    def test_valid_load_does_not_rewrite_token_or_change_revision(self):
        before=self.path.stat().st_mtime_ns
        with patch('email_agent.infrastructure.gmail.auth.Credentials.from_authorized_user_file',return_value=self.fresh(False)):
            GmailAuthenticator(self.root/'credentials.json',self.path).authenticate()
        self.assertEqual(self.path.read_text(),'old readonly');self.assertEqual(self.path.stat().st_mtime_ns,before)

    def test_readonly_refresh_is_atomic_and_persists_without_touching_modify(self):
        value=self.fresh()
        with patch('email_agent.infrastructure.gmail.auth.Credentials.from_authorized_user_file',return_value=value):
            GmailAuthenticator(self.root/'credentials.json',self.path).authenticate()
        self.assertEqual(self.path.read_text(),'new private credential');self.assertEqual(self.modify.read_text(),'old modify')
        self.assertTrue(is_private(self.path))

    def test_modify_refresh_persists_without_touching_readonly(self):
        value=self.fresh()
        with patch('email_agent.infrastructure.gmail.capabilities.Credentials.from_authorized_user_file',return_value=value),patch('email_agent.infrastructure.gmail.capabilities.GmailClient'):
            AccountGmail(self.root).client('personal',write=True)
        self.assertEqual(self.modify.read_text(),'new private credential');self.assertEqual(self.path.read_text(),'old readonly')
        self.assertTrue(is_private(self.modify))

    def test_transient_write_refresh_is_not_misreported_as_revoked_permission(self):
        value=self.fresh();value.refresh.side_effect=RefreshError('temporary',{'error':'temporarily_unavailable'})
        gateway=AccountGmail(self.root)
        with patch('email_agent.infrastructure.gmail.capabilities.Credentials.from_authorized_user_file',return_value=value):
            with self.assertRaises(RefreshError):gateway.client('personal',write=True)
            self.assertTrue(gateway.capabilities('personal')['gmail_modify'])
        self.assertEqual(self.modify.read_text(),'old modify');self.assertEqual(gateway._write_failures,{})

    def test_newer_grant_cannot_be_overwritten_by_an_old_refresh(self):
        before=revision(self.path);self.path.write_text('newer user grant')
        with token_lock(self.path),self.assertRaises(TokenChangedError):atomic_write(self.path,'older response',before)
        self.assertEqual(self.path.read_text(),'newer user grant')

    def test_failed_publication_preserves_original_file_and_removes_only_owned_temporary(self):
        with token_lock(self.path),patch('email_agent.infrastructure.gmail.credential_file.os.replace',side_effect=OSError('fixture')):
            with self.assertRaises(OSError):atomic_write(self.path,'replacement',revision(self.path))
        self.assertEqual(self.path.read_text(),'old readonly')
        self.assertEqual(list(self.path.parent.glob('.personal.json.*')),[])

    def test_parallel_readers_refresh_once_then_reuse_the_persisted_grant(self):
        self.path.write_text(json.dumps(dict(expired=True)))
        calls=[]
        def load(path,*args):
            value=self.fresh(json.loads(Path(path).read_text())['expired'])
            value.to_json.return_value=json.dumps(dict(expired=False))
            def refresh(request):calls.append(True);time.sleep(.02)
            value.refresh.side_effect=refresh
            return value
        auth=GmailAuthenticator(self.root/'credentials.json',self.path)
        with patch('email_agent.infrastructure.gmail.auth.Credentials.from_authorized_user_file',side_effect=load),ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _:auth.authenticate(),range(4)))
        self.assertEqual(len(calls),1);self.assertFalse(json.loads(self.path.read_text())['expired'])

    def test_refresh_transport_is_bounded_and_does_not_forward_secrets_on_redirect(self):
        delegate=Mock();bounded_request(delegate)('https://oauth2.googleapis.com/token',timeout=200)
        self.assertEqual(delegate.call_args.kwargs['timeout'],20)
        self.assertFalse(delegate.call_args.kwargs['allow_redirects'])
