"""Server egress boundary; existing local deployments keep their saved policy."""
from contextvars import ContextVar
import os

approved_request = ContextVar('approved_mail_request', default=False)


def server_mode():
    return os.environ.get('EMAIL_AGENT_DEPLOYMENT') == 'server'


def dry_run():
    if not server_mode():
        return False
    value = os.environ.get('EMAIL_AGENT_DRY_RUN', 'true').strip().lower()
    if value not in ('true', 'false'):
        raise ValueError('EMAIL_AGENT_DRY_RUN must be true or false')
    return value == 'true'


def require_mail_write():
    if server_mode() and (dry_run() or not approved_request.get()):
        raise PermissionError('Server mail changes require an approved action; dry-run never changes mail')


def require_mail_network():
    if dry_run():
        raise PermissionError('Dry-run does not contact Gmail; use synthetic demo data')
