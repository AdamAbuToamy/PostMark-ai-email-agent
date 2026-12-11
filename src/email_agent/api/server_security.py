"""Single-owner HTTP authentication, independent of client-supplied identity headers."""
import base64
import binascii
import hashlib
import hmac
import os
from pathlib import Path
import re
from starlette.responses import JSONResponse
from email_agent.infrastructure.server_safety import approved_request

# These handlers already validate an account-bound, expiring approval/approved job.
# Never give the AI/chat tool dispatcher or a general automation request this grant.
APPROVED_ROUTES = re.compile(
    r'^/api/(?:gmail/(?:personal|university)/actions/[^/]+/confirm|'
    r'bulk-mail/(?:personal|university)/[^/]+/step)$')


class ServerSecurity:
    def __init__(self, app, username, password_file):
        self.app = app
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
        if scope['method'] not in ('GET', 'HEAD', 'OPTIONS'):
            origin = headers.get(b'origin')
            expected = (scope['scheme'] + '://' + headers.get(b'host', b'').decode('latin1')).encode()
            if origin is not None and origin != expected:
                return await JSONResponse({'detail': 'Untrusted origin'}, 403)(scope, receive, send)
            if origin is not None:
                # Legacy route checks use the canonical inner loopback origin.
                # Normalize only AFTER authenticating and checking the real origin;
                # this also permits SSH forwards using a different local port.
                headers[b'origin'] = b'http://127.0.0.1:8000'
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
        password_file=os.environ.get('EMAIL_AGENT_ADMIN_PASSWORD_FILE', '/run/secrets/admin_password'))
