from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.exceptions import RefreshError
from email_agent.application.continuous_mail import MailboxAuthorizationRequired


class GmailAuthenticator:
    """Handles OAuth authentication for one Gmail account."""

    SCOPES = [
        "https://www.googleapis.com/auth/gmail.readonly"
    ]

    def __init__(
        self,
        credentials_path: Path,
        token_path: Path,
    ):
        self.credentials_path = credentials_path
        self.token_path = token_path

    def token_revision(self):
        from email_agent.infrastructure.gmail.credential_file import revision
        return revision(self.token_path)

    def authenticate(self, allow_interactive: bool = False, refresh_request=None) -> Credentials:
        from email_agent.infrastructure.server_safety import require_mail_network
        require_mail_network()
        from email_agent.infrastructure.gmail.credential_file import token_lock,atomic_write,bounded_request,revoked
        with token_lock(self.token_path):
            if self.token_path.is_symlink():raise ValueError('Credential target must not be a symlink')
            if self.token_path.exists():self.token_path.chmod(0o600)
            expected=self.token_revision()
            credentials=Credentials.from_authorized_user_file(str(self.token_path),self.SCOPES) if self.token_path.exists() else None
            refreshed=False
            if credentials and credentials.expired and credentials.refresh_token:
                try:
                    credentials.refresh(bounded_request(refresh_request or Request()));refreshed=True
                except RefreshError as exc:
                    if not revoked(exc):raise
                    if not allow_interactive:raise MailboxAuthorizationRequired(expected) from exc
                    credentials=None
            if credentials and credentials.valid:
                if refreshed:atomic_write(self.token_path,credentials.to_json(),expected)
                return credentials
            if not allow_interactive:raise MailboxAuthorizationRequired(expected)
        # No token lock is held while the user is at Google.
        flow=InstalledAppFlow.from_client_secrets_file(str(self.credentials_path),self.SCOPES)
        credentials=flow.run_local_server(host='127.0.0.1',port=0,open_browser=False,access_type='offline',prompt='consent')
        if not credentials.refresh_token:raise ValueError('Offline renewal was not granted; existing token unchanged')
        with token_lock(self.token_path):atomic_write(self.token_path,credentials.to_json(),expected)
        return credentials
