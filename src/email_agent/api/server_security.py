"""Single-owner HTTP authentication, independent of client-supplied identity headers."""
import base64
import binascii
import hashlib
import hmac
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from starlette.responses import JSONResponse
from email_agent.infrastructure.server_safety import approved_request

# These handlers already validate an account-bound, expiring approval/approved job.
# Never give the AI/chat tool dispatcher or a general automation request this grant.
APPROVED_ROUTES = re.compile(
    r'^/api/(?:gmail/(?:personal|university)/actions/[^/]+/confirm|'
    r'bulk-mail/(?:personal|university)/[^/]+/step)$')


class ServerSecurity:
    def __init__(self, app, username, password_file, public_origin=None):
        self.app = app
        self.public_origin = self.public_host = None
        if public_origin:
            origin = urlsplit(public_origin)
            if (origin.scheme != 'https' or not origin.hostname or not origin.netloc.isascii()
                    or origin.username is not None or origin.password is not None
                    or origin.path not in ('', '/') or origin.query or origin.fragment
                    or not re.fullmatch(r'[A-Za-z0-9.-]+', origin.hostname)):
                raise ValueError('Public origin must be one exact HTTPS hostname, without credentials or a path')
            port = origin.port  # Reject malformed ports before accepting configuration.
            if port is not None and not 1 <= port <= 65535:
                raise ValueError('Invalid public HTTPS port')
            self.public_host = origin.hostname.lower() + (f':{port}' if port not in (None, 443) else '')
            self.public_origin = 'https://' + self.public_host
        password = Path(password_file).read_text(encoding='utf-8').strip()
        if not username or len(password) < 24:
            raise ValueError('Server requires an owner username and a password of at least 24 characters')
        self.expected = hashlib.sha256((username + ':' + password).encode()).digest()

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            if scope['type'] == 'websocket':
                await send({'type': 'websocket.close', 'code': 1008})
                return
            return await self.app(scope, receive, send)
        if scope['path'] == '/health' and scope['method'] in ('GET', 'HEAD'):
            return await self.app(scope, receive, send)
        headers = dict(scope['headers'])
        raw = headers.get(b'authorization', b'')
        try:
            kind, value = raw.split(b' ', 1)
            decoded = base64.b64decode(value, validate=True) if kind.lower() == b'basic' and len(value) <= 2048 else b''
        except (ValueError, binascii.Error):
            decoded = b''
        if not hmac.compare_digest(hashlib.sha256(decoded).digest(), self.expected):
            response = JSONResponse({'detail': 'Owner authentication required'}, 401,
                headers={'WWW-Authenticate': 'Basic realm="Postmark", charset="UTF-8"', 'Cache-Control': 'no-store'})
            return await response(scope, receive, send)
        # A link from another site opens an authenticated document navigation.
        # Keep blocking cross-site fetches, embeds and every unsafe method.
        document_navigation = (
            scope['method'] in ('GET', 'HEAD')
            and headers.get(b'sec-fetch-mode') == b'navigate'
            and headers.get(b'sec-fetch-dest') == b'document'
        )
        if headers.get(b'sec-fetch-site') == b'cross-site' and not document_navigation:
            return await JSONResponse({'detail': 'Cross-site request denied'}, 403)(scope, receive, send)
        host = headers.get(b'host', b'').decode('latin1')
        public_request = self.public_host is not None and host.lower() == self.public_host
        if scope['method'] not in ('GET', 'HEAD', 'OPTIONS'):
            origin = headers.get(b'origin')
            expected = (self.public_origin if public_request else scope['scheme'] + '://' + host).encode()
            if origin is not None and origin != expected:
                return await JSONResponse({'detail': 'Untrusted origin'}, 403)(scope, receive, send)
            if origin is not None:
                # Legacy route checks use the canonical inner loopback origin.
                # Normalize only AFTER authenticating and checking the real origin;
                # this also permits SSH forwards using a different local port.
                headers[b'origin'] = b'http://127.0.0.1:8000'
        if public_request:
            # TLS terminates at the operator's private proxy. Accept only the
            # configured hostname after real owner authentication; never derive
            # trust or the expected Origin from forwarding/identity headers.
            headers[b'host'] = b'127.0.0.1:8000'
        # The inner API intentionally stays loopback-only. Only this authenticated
        # boundary supplies its trusted peer; forwarding headers are never trusted.
        scope = dict(scope, client=('127.0.0.1', 0), headers=list(headers.items()))
        token = approved_request.set(scope['method'] == 'POST' and bool(APPROVED_ROUTES.fullmatch(scope['path'])))
        try:
            await self.app(scope, receive, send)
        finally:
            approved_request.reset(token)


def install_server_security(app):
    app.add_middleware(ServerSecurity, username=os.environ.get('EMAIL_AGENT_ADMIN_USER', 'adam'),
        password_file=os.environ.get('EMAIL_AGENT_ADMIN_PASSWORD_FILE', '/run/secrets/admin_password'),
        public_origin=os.environ.get('EMAIL_AGENT_PUBLIC_ORIGIN'))
