"""Shared operational DTO for the full UI and native tray; local controls only."""
from fastapi import HTTPException,Request
from fastapi.responses import JSONResponse
import copy
from contextlib import contextmanager
import logging
import sqlite3
import threading
import time
from pydantic import BaseModel,ConfigDict
from typing import Literal
from email_agent.application.control_center import ControlCenter
from email_agent.infrastructure.database.control_center_store import SQLiteControlCenterStore
from email_agent.infrastructure.database.continuous_store import ContinuousStore
from email_agent.api.message_management import authorize_local_change


class SyncControl(BaseModel):
    model_config=ConfigDict(extra='forbid')
    action:Literal['resume','pause','retry']


def register_control_center(app,messages,activity_registry=None):
    work=ContinuousStore(messages.database_path,messages);work.initialize()
    service=ControlCenter(SQLiteControlCenterStore(work,activity_registry))
    snapshots={};engines={};revisions={};locks={a:threading.Lock() for a in ('personal','university')}

    @contextmanager
    def refresh_slot(account):
        acquired=locks[account].acquire(blocking=False)
        try:yield acquired
        finally:
            if acquired:locks[account].release()

    def invalidate(account=None):
        for scope in (account,) if account else ('personal','university'):
            with locks[scope]:snapshots.pop(scope,None)
    app.state.invalidate_control_snapshot=invalidate

    @app.get('/api/control/{account}')
    def overview(account:str,activity_only:bool=False,include_mail:bool=False):
        try:
            service.account(account)
            if activity_only or include_mail:
                value=service.store.activity(account,light=True,include_mail=include_mail)
                return JSONResponse(value,headers={'Cache-Control':'no-store'}) if include_mail else value
            with refresh_slot(account) as refreshing:
                saved=snapshots.get(account)
                if not refreshing:
                    if not saved:raise HTTPException(503,'Progress snapshot is being refreshed; retry automatically')
                    result=copy.deepcopy(saved);result['stale']=True;return result
                try:revision=service.store.progress_revision(account)
                except sqlite3.OperationalError:
                    if not saved:raise HTTPException(503,'Progress read delayed by SQLite; retry automatically')
                    result=copy.deepcopy(saved);result['stale']=True;return result
                if saved and isinstance(revision,tuple) and revision[0] is not None and revisions.get(account)==revision and time.time()-saved['observed_at']<5:
                    result=copy.deepcopy(saved)
                    return result
                try:result=service.overview(account)
                except sqlite3.OperationalError:
                    if not saved:raise HTTPException(503,'Progress read delayed by SQLite; retry automatically')
                    result=copy.deepcopy(saved);result['stale']=True;return result
                result.update(observed_at=time.time(),stale=False,stale_sections=[])
                if result['activity'].get('policy'):
                    result['engine']=service.store.tag_engine(account,result['activity'])
                    error=result['sync'].get('last_error') or ''
                    result['account_connection']='Disconnected' if any(k in error.lower() for k in ('invalid_grant','authentication','unauthorized')) else 'Reconnecting' if any(k in error.lower() for k in ('network','connect','timeout','transport')) else 'Connected' if result['sync']['last_success'] else 'Unknown'
                    snapshots[account]=copy.deepcopy(result);revisions[account]=revision
                    return result
                try:
                    state=app.state.ai_status_snapshot(account)
                    if not isinstance(state,dict) or not all(k in state for k in ('local','cloud','preference','free_only','organization_enabled','local_policy','work','providers')):raise RuntimeError('Invalid provider status contract')
                    engines[account]=copy.deepcopy(state)
                except Exception as exc:
                    logging.getLogger(__name__).warning('provider_status_read_failed account=%s error_type=%s correlation=status:%s',account,type(exc).__name__,account)
                    result['stale_sections'].append('engine')
                    state=engines.get(account,dict(local='Unknown',cloud='Unknown',preference='unknown',free_only=None,organization_enabled=None,local_policy={'enabled':None},work={},providers=[]))
                result['engine']={k:state.get(k) for k in ('local','cloud','preference','free_only','organization_enabled','local_policy','work')}
                try:result['activity'].update(service.store.activity(account,light=True))
                except Exception as exc:
                    logging.getLogger(__name__).warning('activity_read_failed account=%s error_type=%s correlation=status:%s',account,type(exc).__name__,account)
                    result['stale_sections'].append('activity')
                providers=state['providers']
                local=next((p for p in providers if p['provider']=='ollama'),None)
                result['engine']['local_enabled']=bool(local['enabled']) if local else None
                from email_agent.infrastructure.ai.resource_monitor import resources
                resource_state=resources.cached or {}
                result['engine']['local_throttled']=resource_state.get('local_throttled')
                result['engine']['local_resource_measured_at']=resource_state.get('measured_at')
                result['engine']['cloud_state']='Available' if state['cloud']=='Available' else 'Rate limited' if any(p['readiness']=='Available later' for p in providers if p['provider']!='ollama') else 'Awaiting authorization' if any(p['readiness']=='Awaiting account permission' for p in providers if p['configured']) else 'Unavailable'
                error=result['sync'].get('last_error') or ''
                result['account_connection']='Disconnected' if any(k in error.lower() for k in ('invalid_grant','authentication','unauthorized')) else 'Reconnecting' if any(k in error.lower() for k in ('network','connect','timeout','transport')) else 'Connected' if result['sync']['last_success'] else 'Unknown'
                snapshots[account]=copy.deepcopy(result)
                revisions[account]=revision
                return result
        except sqlite3.OperationalError:
            saved=snapshots.get(account)
            if saved:
                result=copy.deepcopy(saved['activity'] if activity_only or include_mail else saved);result['stale']=True
                return JSONResponse(result,headers={'Cache-Control':'no-store'}) if include_mail else result
            raise HTTPException(503,'Progress read delayed by SQLite; retry automatically')
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc

    @app.get('/api/worker-health')
    def worker_health():
        return dict(observed_at=time.time(),workers={name:dict(value) for name,value in dict(getattr(app.state,'ai_worker_health',{})).items()})

    @app.post('/api/control/{account}/sync')
    def control(account:str,payload:SyncControl,request:Request):
        authorize_local_change(request)
        try:return service.sync(account,payload.action)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
