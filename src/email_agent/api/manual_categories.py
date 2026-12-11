"""Local user-confirmed categories. These routes are not AI tools."""
import sqlite3
from fastapi import HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from email_agent.api.message_management import authorize_local_change
from email_agent.application.manual_categories import ManualCategories
from email_agent.infrastructure.database.manual_categories import SQLiteManualCategories

class CreateCategory(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=60)
    icon_key:str='folder-open'
    parent_id:str|None=None
    confirmed:StrictBool
    request_id:str=Field(min_length=16,max_length=80)
class RemoveCategory(BaseModel):
    model_config=ConfigDict(extra='forbid')
    fingerprint:str=Field(pattern=r'^[a-f0-9]{64}$')
    confirmed:StrictBool
    request_id:str=Field(min_length=16,max_length=80)
class UndoCategory(BaseModel):
    model_config=ConfigDict(extra='forbid')
    confirmed:StrictBool

def register_manual_categories(app,messages,categories):
    service=ManualCategories(SQLiteManualCategories(messages.database_path,categories));app.state.manual_categories=service
    def call(method,*args):
        try:return method(*args)
        except ValueError as exc:raise HTTPException(409,str(exc)) from exc
        except sqlite3.OperationalError as exc:raise HTTPException(503,'Local category storage is busy; retry the saved operation') from exc
    @app.post('/api/taxonomy/{account}/categories')
    def create(account:str,payload:CreateCategory,request:Request):
        authorize_local_change(request)
        return call(service.create,account,payload.name,payload.icon_key,payload.parent_id,payload.confirmed,payload.request_id)
    @app.get('/api/taxonomy/{account}/categories/{category}/removal-preview')
    def preview(account:str,category:str):return call(service.preview_removal,account,category)
    @app.post('/api/taxonomy/{account}/categories/{category}/remove')
    def remove(account:str,category:str,payload:RemoveCategory,request:Request):
        authorize_local_change(request)
        return call(service.remove,account,category,payload.fingerprint,payload.confirmed,payload.request_id)
    @app.post('/api/taxonomy/{account}/category-changes/{operation}/undo')
    def undo(account:str,operation:int,payload:UndoCategory,request:Request):
        authorize_local_change(request);return call(service.undo,account,operation,payload.confirmed)
    @app.get('/api/taxonomy/{account}/category-changes')
    def history(account:str):
        return call(service.history,account)
