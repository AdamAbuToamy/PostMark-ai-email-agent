"""Explicit headless Gmail authorization over an operator's SSH tunnel."""
import argparse
import os
from email_agent.infrastructure.runtime_paths import project_root
from email_agent.infrastructure.gmail.auth import GmailAuthenticator
from email_agent.infrastructure.gmail.capabilities import MODIFY_SCOPE
from email_agent.infrastructure.gmail.credential_file import token_lock, revision, atomic_write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account', choices=('personal', 'university'), required=True)
    parser.add_argument('--email', required=True, help='Expected Gmail mailbox address')
    parser.add_argument('--modify', action='store_true', help='Separately approve a gmail.modify grant; automatic writes stay disabled')
    args = parser.parse_args()
    from email_agent.infrastructure.server_safety import dry_run
    if dry_run():
        parser.error('Set EMAIL_AGENT_DRY_RUN=false before explicitly connecting a real mailbox')
    os.umask(0o077)
    root = project_root()
    path = root / 'tokens' / (args.account + ('.modify' if args.modify else '') + '.json')
    before = revision(path)
    from google_auth_oauthlib.flow import InstalledAppFlow
    scopes = [MODIFY_SCOPE] if args.modify else GmailAuthenticator.SCOPES
    flow = InstalledAppFlow.from_client_secrets_file(str(root / 'credentials.json'), scopes,
        autogenerate_code_verifier=True)
    credentials = flow.run_local_server(host='127.0.0.1', bind_addr='0.0.0.0', port=61333,
        open_browser=False, timeout_seconds=300, access_type='offline', prompt='consent',
        login_hint=args.email, include_granted_scopes='false')
    if not credentials.valid or not credentials.refresh_token or set(credentials.granted_scopes or credentials.scopes) != set(scopes):
        raise ValueError('A separate offline grant is required; old credentials preserved')
    # Verify identity before persisting either grant. This is a read-only request.
    from email_agent.infrastructure.gmail.client import GmailClient
    if GmailClient(credentials, max_attempts=2, timeout=12).get_profile()['emailAddress'].casefold() != args.email.casefold():
        raise ValueError('Wrong mailbox; old credentials preserved')
    with token_lock(path):
        atomic_write(path, credentials.to_json(), before)
    print('Gmail connected: ' + args.account + (' (manual actions authorized)' if args.modify else ' (read-only)'))


if __name__ == '__main__':
    main()
