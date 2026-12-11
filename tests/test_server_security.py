import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from email_agent.api.server_security import ServerSecurity
from email_agent.infrastructure.server_safety import approved_request, require_mail_write
from email_agent.infrastructure.gmail.client import GmailClient


class ServerSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.password = 'fixture-owner-password-32-characters'
        secret = Path(self.tmp.name) / 'password'
        secret.write_text(self.password)
        self.app = FastAPI()
        @self.app.get('/health')
        def health(): return {'status': 'ok'}
        @self.app.api_route('/', methods=['GET', 'HEAD'])
        def home(): return {'page': 'home'}
        @self.app.get('/api/messages')
        def read(): return ['synthetic']
        @self.app.post('/api/gmail/personal/actions/a/confirm')
        def confirm():
            require_mail_write()
            return {'approved_context': approved_request.get()}
        @self.app.post('/api/organizer/personal/automation-step')
        def automatic(): return {'approved_context': approved_request.get()}
        self.app.add_middleware(ServerSecurity, username='adam', password_file=secret)
        self.client = TestClient(self.app, client=('192.0.2.1', 4000))
        self.auth = ('adam', self.password)

    def test_all_private_surfaces_require_real_authentication(self):
        for path in ('/', '/api/messages', '/docs', '/openapi.json', '/assets/example.js'):
            self.assertEqual(self.client.get(path, headers={'X-Owner': 'adam', 'X-Forwarded-For': '127.0.0.1'}).status_code, 401)
        self.assertEqual(self.client.get('/health').status_code, 200)
        self.assertEqual(self.client.get('/api/messages', auth=self.auth).json(), ['synthetic'])
        self.assertEqual(self.client.get('/api/messages', auth=('adam','wrong')).status_code, 401)
        self.assertEqual(self.client.get('/api/messages', headers={'Authorization':'Basic !!!!'}).status_code, 401)

    def test_csrf_and_automatic_context_are_denied(self):
        self.assertEqual(self.client.post('/api/gmail/personal/actions/a/confirm', auth=self.auth,
            headers={'Origin':'https://attacker.invalid'}).status_code, 403)
        self.assertEqual(self.client.get('/api/messages', auth=self.auth, headers={'Sec-Fetch-Site':'cross-site'}).status_code,403)
        result=self.client.post('/api/organizer/personal/automation-step', auth=self.auth)
        self.assertFalse(result.json()['approved_context'])
        self.assertFalse(approved_request.get())

    def test_only_approved_action_request_can_reach_mutation_boundary(self):
        with patch.dict(os.environ, {'EMAIL_AGENT_DEPLOYMENT':'server','EMAIL_AGENT_DRY_RUN':'false'}):
            self.assertTrue(self.client.post('/api/gmail/personal/actions/a/confirm',auth=self.auth).json()['approved_context'])
            with self.assertRaises(PermissionError): require_mail_write()
        self.assertFalse(approved_request.get())

    def test_external_link_can_open_authenticated_document(self):
        headers={'Sec-Fetch-Site':'cross-site','Sec-Fetch-Mode':'navigate','Sec-Fetch-Dest':'document'}
        self.assertEqual(self.client.get('/',headers=headers).status_code,401)
        for method in ('GET','HEAD'):
            with self.subTest(method=method):
                self.assertEqual(self.client.request(method,'/',auth=self.auth,headers=headers).status_code,200)
        self.assertFalse(approved_request.get())

    def test_external_navigation_exception_never_allows_writes_or_embeds(self):
        headers={'Sec-Fetch-Site':'cross-site','Sec-Fetch-Mode':'navigate','Sec-Fetch-Dest':'document'}
        endpoint='/api/gmail/personal/actions/a/confirm'
        self.assertEqual(self.client.post(endpoint,auth=self.auth,headers=headers).status_code,403)
        for mode,destination in (('cors','empty'),('no-cors','image'),('navigate','iframe')):
            with self.subTest(mode=mode,destination=destination):
                self.assertEqual(self.client.get('/',auth=self.auth,headers={**headers,
                    'Sec-Fetch-Mode':mode,'Sec-Fetch-Dest':destination}).status_code,403)
        self.assertFalse(approved_request.get())

    def test_gmail_egress_blocks_dry_run_and_unapproved_background(self):
        client=GmailClient.__new__(GmailClient)
        request=Mock(method='POST')
        with patch('email_agent.infrastructure.gmail.client.execute') as wire:
            with patch.dict(os.environ, {'EMAIL_AGENT_DEPLOYMENT':'server','EMAIL_AGENT_DRY_RUN':'false'}):
                with self.assertRaises(PermissionError):client._execute(request)
            with patch.dict(os.environ, {'EMAIL_AGENT_DEPLOYMENT':'server','EMAIL_AGENT_DRY_RUN':'true'}):
                token=approved_request.set(True)
                try:
                    with self.assertRaises(PermissionError):client._execute(request)
                    with self.assertRaises(PermissionError):client._execute(Mock(method='GET'))
                finally:approved_request.reset(token)
            wire.assert_not_called()

    def test_missing_or_short_owner_password_fails_closed(self):
        short=Path(self.tmp.name)/'short';short.write_text('short')
        with self.assertRaises(ValueError):ServerSecurity(self.app,'adam',short)
        with self.assertRaises(FileNotFoundError):ServerSecurity(self.app,'adam',Path(self.tmp.name)/'missing')

    def test_invalid_dry_run_value_cannot_silently_enable_real_mail(self):
        from email_agent.infrastructure.server_safety import dry_run
        with patch.dict(os.environ,{'EMAIL_AGENT_DEPLOYMENT':'server','EMAIL_AGENT_DRY_RUN':'typo'}):
            with self.assertRaises(ValueError):dry_run()

    def test_configured_private_https_host_and_origin_reach_inner_loopback(self):
        from starlette.middleware.trustedhost import TrustedHostMiddleware
        from fastapi import Request
        app=FastAPI()
        @app.api_route('/',methods=['GET','PATCH'])
        async def inner(request: Request):
            return {'host':request.headers['host'],'origin':request.headers.get('origin')}
        app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1'])
        app.add_middleware(ServerSecurity,username='adam',password_file=Path(self.tmp.name)/'password',
            public_origin='https://postmark.synthetic.ts.net')
        client=TestClient(app)
        headers={'Host':'postmark.synthetic.ts.net','Origin':'https://postmark.synthetic.ts.net'}
        self.assertEqual(client.get('/',headers=headers).status_code,401)
        self.assertEqual(client.get('/',headers=headers,auth=self.auth).status_code,200)
        response=client.patch('/',headers=headers,auth=self.auth)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json(),{'host':'127.0.0.1:8000','origin':'http://127.0.0.1:8000'})
        for origin in ('https://attacker.invalid','http://postmark.synthetic.ts.net'):
            self.assertEqual(client.patch('/',headers={**headers,'Origin':origin},auth=self.auth).status_code,403)
        self.assertEqual(client.patch('/',auth=self.auth,headers={
            'Host':'127.0.0.1:8000','Origin':'https://postmark.synthetic.ts.net',
            'X-Forwarded-Host':'postmark.synthetic.ts.net','X-Forwarded-Proto':'https'}).status_code,403)
        self.assertEqual(client.patch('/',auth=self.auth,headers={
            'Host':'127.0.0.1:8000','Origin':'http://127.0.0.1:8000'}).status_code,200)

    def test_public_origin_configuration_fails_closed(self):
        secret=Path(self.tmp.name)/'password'
        for origin in ('http://server.ts.net','https://owner:secret@server.ts.net',
                       'https://server.ts.net/path','https://server.ts.net?x=y',
                       'https://server.ts.net#fragment','https://*.ts.net','https://server.ts.net:99999'):
            with self.subTest(origin=origin),self.assertRaises(ValueError):
                ServerSecurity(self.app,'adam',secret,public_origin=origin)
