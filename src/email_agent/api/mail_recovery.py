"""Loopback-only controls for explicitly authorized Gmail Inbox recovery."""
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictBool
from email_agent.api.message_management import authorize_local_change


class RecoveryPolicy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: StrictBool
    confirmed: StrictBool


def register_mail_recovery(app, store, capabilities, validate_write=None, queue_status=None):
    def account(value):
        if value not in ('personal','university'):
            raise HTTPException(400,'Unknown account')

    @app.get('/api/mail-recovery/{account_id}')
    def status(account_id: str):
        account(account_id)
        cap=capabilities(account_id)
        extra=dict(queue=queue_status(account_id)) if queue_status is not None else {}
        if extra and not cap['gmail_modify']:
            extra['queue']['restore']['state']='authorization_required'
            extra['queue']['trash']['state']='authorization_required'
        return dict(store.policy(account_id),**extra,write_available=bool(cap['gmail_modify']),write_blocking_reason=cap.get('write_blocking_reason'))

    @app.post('/api/mail-recovery/{account_id}/policy')
    def configure(account_id: str, payload: RecoveryPolicy, request: Request):
        authorize_local_change(request)
        account(account_id)
        from email_agent.infrastructure.server_safety import server_mode
        if server_mode() and payload.enabled:
            raise HTTPException(403,'Server deployment requires individual approved restore actions')
        if payload.confirmed is not True:
            raise HTTPException(400,'Explicit recovery policy confirmation required')
        if payload.enabled and not capabilities(account_id)['gmail_modify']:
            raise HTTPException(409,'Gmail write authorization is required; read-only credentials remain unchanged')
        if payload.enabled and validate_write is not None:
            try:validate_write(account_id)
            except PermissionError as exc:raise HTTPException(409,'Gmail write authorization expired or was revoked; reconnect write access before enabling recovery') from exc
            except Exception as exc:raise HTTPException(503,'Gmail authorization could not be checked; recovery was not enabled') from exc
        store.configure(account_id,payload.enabled,'settings:automatic-gmail-recovery-v1')
        return status(account_id)
