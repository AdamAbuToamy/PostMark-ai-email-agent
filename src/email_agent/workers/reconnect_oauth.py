"""Explicit readonly reconnection with an expected mailbox identity check."""
from email.utils import parseaddr
from google_auth_oauthlib.flow import InstalledAppFlow
from email_agent.infrastructure.gmail.auth import GmailAuthenticator
from email_agent.infrastructure.gmail.client import GmailClient


def reconnect_readonly(root, account, expected_email, *, open_browser=False):
    if account not in ('personal','university'):
        raise ValueError('Unknown account')
    expected=expected_email.strip().casefold()
    if parseaddr(expected)[1]!=expected or expected.count('@')!=1 or any(c.isspace() for c in expected):
        raise ValueError('Explicit expected mailbox email required')
    target=root/'tokens'/f'{account}.json'
    if not target.is_file():
        raise ValueError('Reconnect requires an existing account token')
    from email_agent.infrastructure.gmail.credential_file import revision,token_lock,atomic_write
    expected_revision=revision(target)
    flow=InstalledAppFlow.from_client_secrets_file(str(root/'credentials.json'),GmailAuthenticator.SCOPES)
    fresh=flow.run_local_server(host='127.0.0.1',port=0,open_browser=open_browser,prompt='consent',login_hint=expected,timeout_seconds=900)
    if not fresh.refresh_token:raise ValueError('Offline renewal was not granted; existing token unchanged')
    if not fresh.has_scopes(GmailAuthenticator.SCOPES):
        raise ValueError('Readonly scope not granted; existing token unchanged')
    granted=fresh.granted_scopes or fresh.scopes
    if set(granted)!=set(GmailAuthenticator.SCOPES):
        raise ValueError('A separate readonly grant is required; existing token unchanged')
    if GmailClient(fresh).get_profile()['emailAddress'].casefold()!=expected:
        raise ValueError('Wrong Google account; existing token unchanged')
    with token_lock(target):atomic_write(target,fresh.to_json(),expected_revision)
