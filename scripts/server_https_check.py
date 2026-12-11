"""Verify the real private HTTPS URL from the host; never change mail or print secrets."""
import argparse
import base64
import json
import os
from pathlib import Path
import ssl
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        # Never forward the owner credential to a redirected destination.
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    settings = {}
    for line in (root / '.env').read_text().splitlines():
        name, separator, value = line.partition('=')
        if separator and name in ('EMAIL_AGENT_PUBLIC_ORIGIN', 'EMAIL_AGENT_ADMIN_USER'):
            settings[name] = value.strip().strip('\"\'')
    base = args.url.rstrip('/')
    parts = urlsplit(base)
    if (parts.scheme != 'https' or not parts.hostname or parts.username or parts.password
            or parts.path or parts.query or parts.fragment
            or base != settings.get('EMAIL_AGENT_PUBLIC_ORIGIN', '').rstrip('/')):
        parser.error('Use exactly the private HTTPS origin configured in .env; no credential was sent')
    password = (root / 'storage/config/admin-password').read_text().strip()
    user = settings.get('EMAIL_AGENT_ADMIN_USER', 'adam')
    authorization = 'Basic ' + base64.b64encode((user + ':' + password).encode()).decode()
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context()), NoRedirect())

    def check(path, expected, *, method='GET', owner=False, extra=None):
        headers = {'Authorization': authorization} if owner else {}
        headers.update(extra or {})
        request = Request(base + path, method=method, headers=headers)
        try:
            with opener.open(request, timeout=20) as response:
                status, body = response.status, response.read()
        except HTTPError as error:
            status, body = error.code, b''
            error.close()
        if status != expected:
            raise RuntimeError(f'{method} {path}: expected HTTP {expected}, received {status}')
        return body

    for path in ('/', '/api/accounts', '/docs'):
        check(path, 401)
    check('/', 200, owner=True, extra={'Sec-Fetch-Site':'cross-site',
        'Sec-Fetch-Mode':'navigate', 'Sec-Fetch-Dest':'document'})
    accounts = json.loads(check('/api/accounts', 200, owner=True, extra={'Origin':base}))
    if not {'personal', 'university'} <= {row['id'] for row in accounts}:
        raise RuntimeError('Both account slots must be present')
    # A deliberately nonexistent POST route tests origin admission without
    # approving an action, starting AI, or changing even local message state.
    check('/api/health', 405, method='POST', owner=True, extra={'Origin':base})
    check('/api/health', 403, method='POST', owner=True, extra={'Origin':'https://attacker.invalid'})
    check('/api/health', 403, method='POST', owner=True,
        extra={'Origin':base, 'Sec-Fetch-Site':'cross-site'})
    print('PASS: verified HTTPS certificate, owner login, both account APIs, link navigation and request protection')
    print('No Gmail request, model request or mailbox change was made.')


if __name__ == '__main__':
    main()
