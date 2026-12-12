import base64
import json
from pathlib import Path
import tempfile
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from unittest.mock import patch


class CentralAuthenticationTests(TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.state = Path(self.temporary.name)
        self.backend = self.state / 'backend'
        self.backend.write_text('synthetic-machine-credential-over-24-chars')
        self.override = override_settings(STATE=self.state, BACKEND_SECRET=self.backend,
            ALLOWED_HOSTS=['testserver'], ORIGIN='http://testserver', CSRF_TRUSTED_ORIGINS=['http://testserver'])
        self.override.enable();self.addCleanup(self.override.disable)
        self.password = 'twelve-chars'
        self.user = get_user_model().objects.create_user('adam', password=self.password)
        self.client = Client(enforce_csrf_checks=True)

    def token(self, path):
        import re
        page = self.client.get(path)
        return re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode())[1]

    def login(self):
        token = self.token('/login/')
        result = self.client.post('/login/', {'username':'adam','password':self.password,'csrfmiddlewaretoken':token}, HTTP_ORIGIN='http://testserver')
        self.assertEqual(result.status_code,302)
        return result

    def test_real_login_uses_hash_only_and_secure_session_flags_for_http(self):
        self.assertTrue(self.user.password.startswith('argon2$argon2id$'))
        self.assertNotIn(self.password,self.user.password)
        self.assertEqual(self.client.get('/').status_code,302)
        self.assertEqual(self.client.get('/auth/verify', HTTP_X_OWNER='adam').status_code,401)
        result = self.login()
        cookie = result.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie['httponly']);self.assertEqual(cookie['samesite'],'Strict')
        self.assertFalse(cookie['secure']);self.assertFalse(cookie['domain'])
        self.assertEqual(self.client.get('/auth/verify').status_code,204)

    def test_unconfigured_host_is_denied_before_authentication(self):
        self.assertEqual(self.client.get('/login/',HTTP_HOST='attacker.invalid').status_code,400)
        self.login()
        self.assertEqual(self.client.get('/auth/verify',HTTP_HOST='attacker.invalid').status_code,400)

    def test_wrong_password_never_creates_an_authenticated_session(self):
        token = self.token('/login/')
        response = self.client.post('/login/', {'username':'adam','password':'wrong password',
            'csrfmiddlewaretoken':token}, HTTP_ORIGIN='http://testserver')
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get('/auth/verify').status_code,401)

    def test_csrf_blocks_login_logout_and_app_mutations_from_other_origins(self):
        self.assertEqual(self.client.post('/login/',{'username':'adam','password':self.password}).status_code,403)
        self.login()
        self.assertEqual(self.client.get('/logout/').status_code,405)
        self.assertEqual(self.client.post('/logout/').status_code,403)
        self.assertEqual(self.client.get('/auth/verify',HTTP_X_PORTAL_METHOD='POST',HTTP_ORIGIN='http://attacker.invalid').status_code,403)
        self.assertEqual(self.client.get('/auth/verify',HTTP_X_PORTAL_METHOD='POST').status_code,403)
        self.assertEqual(self.client.get('/auth/verify',HTTP_X_PORTAL_METHOD='POST',HTTP_ORIGIN='http://testserver').status_code,204)

    def test_logout_revokes_replayed_session_and_password_change_revokes_sessions(self):
        self.login();old = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        token = self.token('/')
        self.assertEqual(self.client.post('/logout/', {'csrfmiddlewaretoken':token}, HTTP_ORIGIN='http://testserver').status_code,302)
        replay = Client();replay.cookies[settings.SESSION_COOKIE_NAME] = old
        self.assertEqual(replay.get('/auth/verify').status_code,401)
        self.login()
        self.user.set_password('another twelve character phrase');self.user.save()
        self.assertEqual(self.client.get('/auth/verify').status_code,401)

    def test_session_survives_new_client_and_backend_auth_is_not_user_password(self):
        self.login()
        restarted = Client();restarted.cookies = self.client.cookies
        response = restarted.get('/auth/verify')
        self.assertEqual(response.status_code,204)
        credential = base64.b64decode(response['X-Backend-Authorization'].split()[1]).decode()
        self.assertEqual(credential,'adam:'+self.backend.read_text())
        self.assertNotIn(self.password,credential)

    def test_no_fake_apps_and_unreachable_registered_app_is_not_online(self):
        self.login()
        self.assertNotContains(self.client.get('/'),'Email Agent')
        (self.state/'apps.json').write_text(json.dumps([{'id':'email-agent'}]))
        with patch('portal.views.build_opener') as opener:
            opener.return_value.open.side_effect=OSError()
            page=self.client.get('/')
        self.assertContains(page,'Email Agent');self.assertNotContains(page,'class="open"')

    def test_password_command_accepts_twelve_and_rejects_eleven(self):
        from django.core.management.base import CommandError
        import io
        old=self.user.password
        with patch('sys.stdin',io.StringIO('elevenchars\n')), self.assertRaises(CommandError):
            call_command('owner_password',stdin=True,stdout=io.StringIO())
        self.user.refresh_from_db();self.assertEqual(self.user.password,old)
        with patch('sys.stdin',io.StringIO('twelve-chars\n')):
            call_command('owner_password',stdin=True,stdout=io.StringIO())
        self.user.refresh_from_db();self.assertTrue(self.user.check_password('twelve-chars'))

    def test_preparation_refuses_unknown_existing_deployment(self):
        import importlib.util
        script=Path(__file__).resolve().parents[1]/'prepare.py'
        spec=importlib.util.spec_from_file_location('portal_prepare_test',script)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        email=self.state/'email';(email/'storage/config').mkdir(parents=True)
        (email/'storage/config/admin-password').write_text('synthetic-machine-key')
        target=self.state/'another-project';target.mkdir();(target/'keep.txt').write_text('preserve')
        with self.assertRaisesRegex(ValueError,'unknown deployment'):
            module.prepare(target,email)
        self.assertEqual((target/'keep.txt').read_text(),'preserve')
        self.assertEqual(list(target.iterdir()),[target/'keep.txt'])

    def test_approved_lan_alias_requires_its_own_exact_origin(self):
        self.login()
        with override_settings(ALLOWED_HOSTS=['testserver','192.168.10.97'],ADDITIONAL_ORIGINS=['http://192.168.10.97']):
            self.assertEqual(self.client.get('/auth/verify',HTTP_HOST='192.168.10.97',HTTP_X_PORTAL_METHOD='POST',HTTP_ORIGIN='http://192.168.10.97').status_code,204)
            self.assertEqual(self.client.get('/auth/verify',HTTP_HOST='192.168.10.97',HTTP_X_PORTAL_METHOD='POST',HTTP_ORIGIN='http://testserver').status_code,403)
