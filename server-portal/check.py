"""Exercise actual central login, application/API protection and logout. No mail changes."""
import argparse
import getpass
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import json
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Token(HTMLParser):
    value = None
    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == 'input' and data.get('name') == 'csrfmiddlewaretoken':
            self.value = data.get('value')


def check(origin, password, connect=None, require_app=True, restart=None):
    origin = origin.rstrip('/')
    target = (connect or origin).rstrip('/')
    cookies = CookieJar()
    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(cookies), NoRedirect())
    host = urlsplit(origin).netloc

    def request(path, expected, *, data=None, extra=None):
        headers = {'Host':host}
        if data is not None:
            headers.update({'Origin':origin, 'Content-Type':'application/x-www-form-urlencoded'})
        headers.update(extra or {})
        req = Request(target + path, headers=headers, data=urlencode(data).encode() if data is not None else None)
        try:
            with opener.open(req, timeout=20) as response:
                status, body, response_headers = response.status, response.read().decode(), response.headers
        except HTTPError as error:
            status, body, response_headers = error.code, error.read().decode(), error.headers
            error.close()
        if status not in expected:
            raise RuntimeError(f'{path}: expected {expected}, received HTTP {status}')
        if response_headers.get('WWW-Authenticate'):
            raise RuntimeError('Application must not request a second Basic login')
        if status == 302 and not response_headers.get('Location'):
            raise RuntimeError('A sign-in redirect must include its real Location header')
        return body, response_headers

    request('/', (302,))
    request('/apps/email-agent/', (302,))
    request('/apps/email-agent/api/accounts', (401,))
    request('/apps/email-agent/api/accounts', (401,), extra={'Authorization':'Basic Zm9yZ2VkOmZvcmdlZA=='})
    page, _ = request('/login/', (200,))
    token = Token();token.feed(page)
    if not token.value:
        raise RuntimeError('Login CSRF token missing')
    request('/login/', (302,), data={'username':'adam','password':password,'csrfmiddlewaretoken':token.value,'next':'/'})
    page, _ = request('/', (200,))
    session = next((cookie for cookie in cookies if cookie.name == 'server_portal_session'), None)
    if session is None or not session.has_nonstandard_attr('HttpOnly') or session.get_nonstandard_attr('SameSite') != 'Strict':
        raise RuntimeError('Session cookie must be opaque, HttpOnly and SameSite Strict')
    if require_app:
        app, _ = request('/apps/email-agent/', (200,))
        if '/apps/email-agent/assets/' not in app:
            raise RuntimeError('Email Agent must be built with the portal path prefix')
        rows, _ = request('/apps/email-agent/api/accounts', (200,))
        if not {'personal','university'} <= {row['id'] for row in json.loads(rows)}:
            raise RuntimeError('Account API coverage missing')
        baseline = {row['id']:row['message_count'] for row in json.loads(rows)}
        request('/apps/email-agent/api/health', (405,), data={})
        request('/apps/email-agent/api/health', (403,), data={}, extra={'Origin':'http://attacker.invalid'})
    if restart is not None:
        restart()
        request('/', (200,))
        rows, _ = request('/apps/email-agent/api/accounts', (200,))
        if not {'personal','university'} <= {row['id'] for row in json.loads(rows)}:
            raise RuntimeError('Persistent account data missing after recreation')
        if any(row['message_count'] < baseline[row['id']] for row in json.loads(rows)):
            raise RuntimeError('Message counts decreased after container recreation')
    token = Token();token.feed(page)
    if not token.value:
        raise RuntimeError('Logout CSRF token missing')
    replay = f'{session.name}={session.value}'
    request('/logout/', (302,), data={'csrfmiddlewaretoken':token.value})
    request('/', (302,))
    request('/apps/email-agent/api/accounts', (401,))
    request('/apps/email-agent/api/accounts', (401,), extra={'Cookie':replay})
    return 'PASS: central login, protected pages/APIs, no second login, request safety and logout/session revocation'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', default='http://adamserver')
    parser.add_argument('--connect', help='Preflight transport override; does not prove MagicDNS')
    parser.add_argument('--preflight', action='store_true', help='Test central authentication before attaching the app')
    args = parser.parse_args()
    password = getpass.getpass('Portal password (not SSH): ')
    print(check(args.origin, password, args.connect, require_app=not args.preflight))
    print('Checked actual short-name transport.' if not args.connect else 'Preflight only; short-name transport not verified.')
