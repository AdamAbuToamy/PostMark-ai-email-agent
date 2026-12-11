"""One explicit account handoff; readonly and modify grants remain separate."""
import hmac
import json
import secrets
import threading
import urllib.request
from google_auth_oauthlib.flow import InstalledAppFlow
from email_agent.infrastructure.gmail.auth import GmailAuthenticator
from email_agent.infrastructure.gmail.capabilities import MODIFY_SCOPE
from email_agent.infrastructure.gmail.client import GmailClient
from email_agent.infrastructure.gmail.credential_file import revision,token_lock,atomic_write


class ReconnectSession:
    def __init__(self,root,account,expected_email,callback,activate):
        if account not in ('personal','university'):raise ValueError('Unknown account')
        if expected_email.count('@')!=1 or any(c.isspace() for c in expected_email):raise ValueError('Expected mailbox identity required')
        self.root,self.account,self.email,self.callback=root,account,expected_email.casefold(),callback
        self.activate=activate;self.ticket=secrets.token_urlsafe(24);self.lock=threading.Lock()
        self.phase='readonly';self.pending=None;self.connected=False;self.cleanup_enabled=False
        self.error=None;self.grant_expiry={}

    def start(self,ticket):
        if not isinstance(ticket,str) or not hmac.compare_digest(ticket,self.ticket):raise PermissionError('Invalid reconnect ticket')
        with self.lock:
            if self.connected:return None
            return self._begin()

    def _begin(self):
        if self.pending:return self.pending['url']
        scopes=GmailAuthenticator.SCOPES if self.phase=='readonly' else [MODIFY_SCOPE]
        path=self.root/'tokens'/f"{self.account}{'' if self.phase=='readonly' else '.modify'}.json"
        flow=InstalledAppFlow.from_client_secrets_file(str(self.root/'credentials.json'),scopes,autogenerate_code_verifier=True)
        flow.redirect_uri=self.callback
        url,state=flow.authorization_url(access_type='offline',prompt='consent',login_hint=self.email,include_granted_scopes='false')
        self.pending=dict(url=url,state=state,flow=flow,path=path,revision=revision(path),scopes=scopes)
        self.error=None
        return url

    def accepts(self,state):
        return bool(isinstance(state,str) and self.pending and hmac.compare_digest(state,self.pending['state']))

    def complete(self,state,code=None,error=None):
        with self.lock:
            if not self.accepts(state):raise PermissionError('Unbound or already consumed OAuth state')
            pending=self.pending;self.pending=None
            if error:
                self.error='consent_declined';return None
            if not isinstance(code,str) or not code:raise ValueError('Missing authorization code')
            flow=pending['flow']
            flow.fetch_token(code=code,timeout=20)
            fresh=flow.credentials;granted=fresh.granted_scopes or fresh.scopes
            if not fresh.valid or not fresh.refresh_token or set(granted)!=set(pending['scopes']) or not fresh.has_scopes(pending['scopes']):
                raise ValueError('A valid separate offline grant is required; existing credentials preserved')
            client=GmailClient(fresh,max_attempts=2,timeout=12)
            if client.get_profile()['emailAddress'].casefold()!=self.email:
                raise ValueError('Wrong Google account; existing credentials preserved')
            with token_lock(pending['path']):atomic_write(pending['path'],fresh.to_json(),pending['revision'])
            expiry=flow.oauth2session.token.get('refresh_token_expires_in')
            self.grant_expiry[self.phase]=expiry if type(expiry) in (int,float) else None
            if self.phase=='readonly':
                self.phase='modify';return self._begin()
            self.connected=True
            try:self.activate(self.account);self.cleanup_enabled=True
            except Exception as exc:self.error='cleanup_activation_'+type(exc).__name__
            return None

    def status(self):
        return dict(account=self.account,connected=self.connected,phase=self.phase,cleanup_enabled=self.cleanup_enabled,
            error=self.error,refresh_grant_expires_in=self.grant_expiry)


def enable_existing_cleanup(account,base='http://127.0.0.1:8000'):
    """Task consent authorizes automatic Trash with the existing account scope."""
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(base+'/api/cleanup/'+account,timeout=20) as response:settings=json.load(response)
    if settings.get('gmail_modify') is not True:raise PermissionError('Fresh Gmail modify grant was not recognized')
    policy=settings['policy']
    payload=dict(enabled=True,mode='automatic',approved=True,exclusions=policy['exclusions'],
        include_existing=bool(policy.get('include_existing')),expected_revision=policy['revision'])
    request=urllib.request.Request(base+'/api/cleanup/'+account,data=json.dumps(payload).encode(),
        headers={'Content-Type':'application/json','X-Email-Agent-Action':'message-management'},method='POST')
    with opener.open(request,timeout=20) as response:result=json.load(response)
    if not result['policy']['enabled'] or result['policy']['mode']!='automatic':raise RuntimeError('Cleanup activation was not verified')
