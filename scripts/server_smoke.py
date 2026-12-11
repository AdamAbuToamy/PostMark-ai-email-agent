"""Authenticated container smoke check using synthetic data only."""
import base64
import json
import os
import time
from urllib.parse import urlsplit
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def main():
    base = 'http://127.0.0.1:8000'
    password = Path(os.environ['EMAIL_AGENT_ADMIN_PASSWORD_FILE']).read_text().strip()
    value = base64.b64encode((os.environ.get('EMAIL_AGENT_ADMIN_USER', 'adam') + ':' + password).encode()).decode()
    deadline = time.monotonic() + 180
    while True:
        try:
            with urlopen(base + '/health', timeout=3) as response:
                assert response.status == 200
            break
        except OSError:
            if time.monotonic() >= deadline:raise
            time.sleep(1)
    for path in ('/', '/api/accounts', '/docs', '/openapi.json'):
        try:
            urlopen(base + path, timeout=5)
        except HTTPError as error:
            assert error.code == 401, (path, error.code)
        else:
            raise AssertionError('Unauthenticated route exposed: ' + path)
    navigation = {'Authorization': 'Basic ' + value, 'Sec-Fetch-Site': 'cross-site',
                  'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': 'document'}
    with urlopen(Request(base + '/', headers=navigation), timeout=10) as response:
        assert response.status == 200
    for mode, destination in (('cors', 'empty'), ('navigate', 'iframe')):
        request = Request(base + '/', headers={**navigation,
            'Sec-Fetch-Mode': mode, 'Sec-Fetch-Dest': destination})
        try:
            urlopen(request, timeout=5)
        except HTTPError as error:
            assert error.code == 403
        else:
            raise AssertionError('Cross-site fetch/embed exposed')
    for account in ('personal', 'university'):
        request = Request(base + '/api/messages?account_id=' + account, headers={'Authorization': 'Basic ' + value})
        with urlopen(request, timeout=10) as response:
            assert any(row['id'] == 'demo-' + account for row in json.load(response))
    public_origin = os.environ.get('EMAIL_AGENT_PUBLIC_ORIGIN')
    if public_origin:
        for path in ('/', '/api/accounts'):
            request = Request(base + path, headers={'Authorization':'Basic ' + value,
                'Host':urlsplit(public_origin).netloc})
            with urlopen(request, timeout=10) as response:
                assert response.status == 200
    print('PASS: health, authentication, external navigation, cross-site protection, both synthetic mailboxes')


if __name__ == '__main__':
    main()
