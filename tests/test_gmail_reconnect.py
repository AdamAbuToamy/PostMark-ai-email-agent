"""Readonly reauthorization and restart-safe background auth waits; no network."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from google.auth.exceptions import RefreshError
from email_agent.infrastructure.gmail.auth import GmailAuthenticator
from email_agent.application.continuous_mail import MailboxAuthorizationRequired
import test_continuous_mail as fixture


class AuthenticationTests(unittest.TestCase):
    def test_revoked_background_grant_never_opens_interactive_flow_or_overwrites_token(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);token=root/'token.json';token.write_text('private fixture')
            old=Mock(expired=True,refresh_token='fixture');old.refresh.side_effect=RefreshError('revoked',{'error':'invalid_grant'})
            with patch('email_agent.infrastructure.gmail.auth.Credentials.from_authorized_user_file',return_value=old),patch('email_agent.infrastructure.gmail.auth.InstalledAppFlow') as flow:
                with self.assertRaises(MailboxAuthorizationRequired):GmailAuthenticator(root/'credentials.json',token).authenticate()
                flow.from_client_secrets_file.assert_not_called()
            self.assertEqual(token.read_text(),'private fixture')

    def test_explicit_reconnect_replaces_revoked_readonly_grant(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);token=root/'token.json';token.write_text('old fixture')
            old=Mock(expired=True,refresh_token='fixture');old.refresh.side_effect=RefreshError('revoked',{'error':'invalid_grant'})
            new=Mock();new.to_json.return_value='new fixture'
            with patch('email_agent.infrastructure.gmail.auth.Credentials.from_authorized_user_file',return_value=old),patch('email_agent.infrastructure.gmail.auth.InstalledAppFlow') as flow:
                flow.from_client_secrets_file.return_value.run_local_server.return_value=new
                self.assertIs(GmailAuthenticator(root/'credentials.json',token).authenticate(True),new)
                self.assertEqual(flow.from_client_secrets_file.call_args.args[1],['https://www.googleapis.com/auth/gmail.readonly'])
            self.assertEqual(token.read_text(),'new fixture');self.assertEqual(token.stat().st_mode&0o077,0)

    def test_transient_refresh_failure_does_not_require_reconnect(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);token=root/'token.json';token.write_text('fixture')
            old=Mock(expired=True,refresh_token='fixture');old.refresh.side_effect=RefreshError('temporary',{'error':'temporarily_unavailable'})
            with patch('email_agent.infrastructure.gmail.auth.Credentials.from_authorized_user_file',return_value=old),patch('email_agent.infrastructure.gmail.auth.InstalledAppFlow') as flow:
                with self.assertRaises(RefreshError):GmailAuthenticator(root/'credentials.json',token).authenticate(True)
                flow.from_client_secrets_file.assert_not_called()


class PersistentRecoveryTests(fixture.ContinuousTests):
    # Inherit the existing full pipeline regressions, adding the auth boundary.
    def test_reconnect_wait_survives_restart_and_only_changed_token_resumes(self):
        from email_agent.infrastructure.database.continuous_store import ContinuousStore
        self.seed(1);self.prepare();self.work.authorization_required('personal','old')
        restored=ContinuousStore(self.work.path,self.messages)
        self.assertTrue(restored.authorization_blocked('personal','old'))
        self.assertFalse(restored.read_ready('personal'))
        self.assertTrue(restored.enabled('personal'))
        self.assertFalse(restored.authorization_blocked('personal','new'))
        self.assertTrue(restored.read_ready('personal'))
        self.assertFalse(restored.sync_enabled('university'))

    def test_auth_failure_does_not_consume_message_retry_or_stop_local_work(self):
        self.seed(1);self.prepare();self.work.seed('personal')
        item=self.work.claim('personal','body');self.work.failed(item,MailboxAuthorizationRequired('unchanged'))
        self.assertFalse(self.work.read_ready('personal'))
        with self.work.connect() as db:
            row=db.execute("SELECT status,attempts,error_kind FROM mail_work WHERE stage='body'").fetchone()
            self.assertEqual(tuple(row),('retry',0,'gmail_reconnect_required'))
        self.pipeline.step('personal',0,1,10)
        self.reader.read.assert_not_called()

    def test_new_mail_delta_becomes_ready_local_and_semantic_work(self):
        self.seed(1);self.prepare()
        with self.work.connect() as db:db.execute("INSERT INTO automation_delta(account_id,start_history_id) VALUES('personal','100')")
        self.work.commit_delta('personal','100',None,dict(history=[dict(id='110',messagesAdded=[dict(message={'id':'fresh'})])],historyId='110'))
        from email_agent.domain.message import EmailMessage
        import time
        self.reader.get_metadata.return_value=EmailMessage('fresh','personal','fixture@example.invalid','A new message requiring semantic analysis',int(time.time()*1000),('INBOX',))
        self.reader.read.return_value={'body':'A complete unfamiliar update whose purpose needs evaluated semantic analysis.','complete':True,'headers':{}}
        self.pipeline.step('personal',1,1,10)
        self.reader.get_metadata.assert_called_once_with('personal','fresh')
        self.reader.read.assert_called_once_with('fresh')
        self.assertTrue(self.work.has_body('personal','fresh'))
        from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore
        hybrid=SQLiteHybridStore(self.work.path);hybrid.initialize();hybrid.reconcile_other('personal')
        self.assertIn('fresh',hybrid.task_rows('personal',['fresh']))
        with self.work.connect() as db:
            self.assertEqual(db.execute("SELECT status FROM mail_work WHERE account_id='personal' AND message_id='fresh' AND stage='semantic'").fetchone()[0],'pending')
        from email_agent.application.hybrid_ai import ModelCapability,InferenceResult
        from email_agent.application.hybrid_organizer import HybridOrganizer
        cap=ModelCapability('mistral','fixture',64000,structured=True,free=True,validated=True,quality={'en':1},workflow_quality={'en':1},fingerprint='fixture')
        hybrid.register(cap,time.time()+86400);hybrid.configure('mistral',True)
        hybrid.record_model_check('personal',cap,{'passed':True,'source':'fixture'},'fixture')
        hybrid.grant('personal','mistral',['fixture'],1,100000,2048,1,'Synthetic test consent')
        self.store.local_policy('personal',True,True,'Synthetic local consent')
        frame=dict(id='m0',category_id='promotions',primary_intent='Newsletter',message_type='newsletter',status=None,entity=None,sensitivities=['promotional'],confidence=.98,evidence=[{'source_id':'m0:excerpt:0'}],attributes=[],related_ids=[])
        provider=Mock();provider.analyze.return_value=InferenceResult(json.dumps({'frames':[frame],'changes':[]}),cap.provider,cap.model,{},.1)
        agent=HybridOrganizer(hybrid,self.engine,lambda _:provider)
        self.assertEqual(agent.step('personal',provider='mistral')['status'],'classified')
        self.assertEqual(self.store.message_row('personal','fresh')['decision']['category_id'],'promotions')
        agent.step('personal',provider='mistral');provider.analyze.assert_called_once()


class AuthorizationAPITests(unittest.TestCase):
    import test_hybrid_api as api_fixture
    setUp=api_fixture.HybridAPITests.setUp
    api=api_fixture.HybridAPITests.api
    add=api_fixture.HybridAPITests.add

    def test_expired_authorization_returns_actionable_error_without_provider_payload(self):
        from email_agent.api.app import create_app
        from fastapi.testclient import TestClient
        app=create_app(repository=self.messages,gmail_gateway=Mock())
        client=TestClient(app,client=('127.0.0.1',1234));self.addCleanup(client.close)
        def missing_authorization():raise MailboxAuthorizationRequired('private-revision')
        from fastapi.routing import APIRoute
        # The factory already mounted the SPA catch-all. Place this fixture
        # endpoint before it so the test exercises the auth exception handler.
        app.router.routes.insert(0,APIRoute('/api/fixture-auth',missing_authorization))
        response=client.get('/api/fixture-auth')
        self.assertEqual(response.status_code,401)
        self.assertEqual(response.json()['code'],'gmail_reconnect_required')
        self.assertNotIn('private-revision',response.text)

    def content_client(self, error=None):
        from email_agent.api.app import create_app
        from fastapi.testclient import TestClient
        gateway=Mock();gateway.client.side_effect=error or MailboxAuthorizationRequired('private-revision')
        client=TestClient(create_app(repository=self.messages,gmail_gateway=gateway),client=('127.0.0.1',1234))
        self.addCleanup(client.close)
        return client,gateway

    def test_saved_complete_body_is_readable_without_gmail_and_without_reclassification(self):
        from email_agent.domain.message import EmailMessage
        self.messages.save(EmailMessage('saved-auth','personal','saved@example.test','Stored notice'))
        self.messages.record_search_content('personal','saved-auth','Current complete saved text.',complete=True)
        client,gateway=self.content_client()
        with patch.object(client.app.state.message_classifier,'classify') as classify:
            response=client.get('/api/messages/personal/saved-auth/content')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['body'],'Current complete saved text.')
        self.assertEqual(response.json()['source'],'local_copy')
        self.assertTrue(response.json()['gmail_reconnect_required'])
        self.assertNotIn('private-revision',response.text)
        classify.assert_not_called();gateway.client.assert_called_once_with('personal')

    def test_unverified_preview_never_substitutes_for_complete_mail(self):
        from email_agent.domain.message import EmailMessage
        self.messages.save(EmailMessage('preview-auth','personal','s','s'))
        self.messages.record_search_content('personal','preview-auth','Only a snippet')
        client,_=self.content_client()
        response=client.get('/api/messages/personal/preview-auth/content')
        self.assertEqual(response.status_code,401)
        self.assertEqual(response.json()['code'],'gmail_reconnect_required')
        self.assertNotIn('Only a snippet',response.text)

    def test_complete_copy_cannot_leak_across_accounts(self):
        from email_agent.domain.message import EmailMessage
        self.messages.save(EmailMessage('owned-auth','personal','s','s'))
        self.messages.record_search_content('personal','owned-auth','Private saved body',complete=True)
        client,gateway=self.content_client()
        response=client.get('/api/messages/university/owned-auth/content')
        self.assertEqual(response.status_code,404)
        gateway.client.assert_not_called()

    def test_corrupted_local_copy_is_not_returned_as_complete(self):
        from email_agent.domain.message import EmailMessage
        import sqlite3
        self.messages.save(EmailMessage('corrupt-auth','personal','s','s'))
        self.messages.record_search_content('personal','corrupt-auth','Original text',complete=True)
        with sqlite3.connect(self.messages.database_path) as db:
            db.execute("UPDATE message_search_content SET body_text='Unverified replacement' WHERE message_id='corrupt-auth'")
        client,_=self.content_client()
        self.assertEqual(client.get('/api/messages/personal/corrupt-auth/content').status_code,401)

    def test_gmail_http_unauthorized_also_uses_verified_local_copy(self):
        from email_agent.domain.message import EmailMessage
        from googleapiclient.errors import HttpError
        import httplib2
        self.messages.save(EmailMessage('http-auth','personal','s','s'))
        self.messages.record_search_content('personal','http-auth','Saved HTTP fixture',complete=True)
        client,_=self.content_client(HttpError(httplib2.Response({'status':'401'}),b'{}'))
        response=client.get('/api/messages/personal/http-auth/content')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['body'],'Saved HTTP fixture')
