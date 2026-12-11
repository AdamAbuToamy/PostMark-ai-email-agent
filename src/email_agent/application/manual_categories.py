"""Explicit local category management, independent of Gmail and model calls."""
import re
from typing import Protocol
from email_agent.domain.canonical_taxonomy import PRIMARY_IDS
from email_agent.domain.category_icons import validate_category_icon


class ManualCategoryPort(Protocol):
    def create(self,account,name,icon,parent,request_id): ...
    def preview_removal(self,account,category): ...
    def remove(self,account,category,fingerprint,request_id): ...
    def undo(self,account,operation): ...
    def history(self,account): ...


class ManualCategories:
    def __init__(self,store:ManualCategoryPort):self.store=store

    @staticmethod
    def account(account):
        if account not in ('personal','university'):raise ValueError('Unknown account')

    @staticmethod
    def request(value):
        if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9-]{16,80}',value):raise ValueError('A valid operation identifier is required')

    def create(self,account,name,icon,parent,confirmed,request_id):
        self.account(account);self.request(request_id)
        if confirmed is not True:raise ValueError('Confirm this local category creation')
        if not isinstance(name,str) or not 1<=len(name.strip())<=60:raise ValueError('Choose a category name of 1–60 characters')
        validate_category_icon(icon)
        return self.store.create(account,name.strip(),icon,parent or None,request_id)

    def preview_removal(self,account,category):
        self.account(account)
        if category in PRIMARY_IDS or category=='other':raise ValueError('Built-in categories remain available; custom categories and sections can be removed')
        return self.store.preview_removal(account,category)

    def remove(self,account,category,fingerprint,confirmed,request_id):
        self.account(account);self.request(request_id)
        if category in PRIMARY_IDS or category=='other':raise ValueError('Built-in categories cannot be removed')
        if confirmed is not True:raise ValueError('Confirm the exact category removal and local message reassignment')
        return self.store.remove(account,category,fingerprint,request_id)

    def undo(self,account,operation,confirmed):
        self.account(account)
        if confirmed is not True:raise ValueError('Confirm undo of this local change')
        return self.store.undo(account,operation)

    def history(self,account):
        self.account(account);return self.store.history(account)
