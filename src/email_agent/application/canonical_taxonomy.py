"""Non-destructive taxonomy migration and explicit structural decisions."""
from typing import Protocol
from email_agent.domain.canonical_taxonomy import PRIMARY_CATEGORIES,PRIMARY_IDS,LEGACY_PRIMARY,primary_id

class TaxonomyPort(Protocol):
    def inventory(self)->list[dict]: ...
    def save_preview(self,plan:dict)->dict: ...
    def migrate(self,id:str)->dict: ...
    def rollback(self,id:str)->dict: ...
    def snapshot(self,account:str)->dict: ...
    def customize_root(self,id:str,name:str,confirmed:bool)->dict: ...
    def map_section(self,account:str,id:str,parent:str,confirmed:bool)->dict: ...

class CanonicalTaxonomy:
    def __init__(self,store:TaxonomyPort):self.store=store

    def preview(self):
        inventory=self.store.inventory();mapped=[];review=[]
        for c in inventory:
            if c['id'] in PRIMARY_IDS or c['id']=='other':continue
            parent=LEGACY_PRIMARY.get(c['id']) if c['source']=='system' else None
            evidence=c.get('verified_parents',[])
            if not parent and c['source'] not in ('manual','approved') and len(evidence)==1:parent=primary_id(evidence[0])
            # Existing generated categories use source=approved too; preserving them
            # for explicit review is safer than inferring who originally approved them.
            if parent:mapped.append(dict(id=c['id'],parent_id=parent,basis='historical_product_identity'))
            else:review.append(dict(id=c['id'],candidate_parent=primary_id(evidence[0]) if len(evidence)==1 else None,reason='Explicit parent choice required; current assignments retained'))
        return self.store.save_preview(dict(roots=[dict(id=c.id,name=c.name,icon_key=c.icon,purpose=c.purpose) for c in PRIMARY_CATEGORIES],mapped=mapped,review=review,assignments_migrated=0,assignments_preserved=sum(c['assignments'] for c in inventory),categories_retained=len(inventory),rollback_available=True))

    def migrate(self,id):return self.store.migrate(id)
    def rollback(self,id):return self.store.rollback(id)
    def snapshot(self,account):
        self.account(account);return self.store.snapshot(account)
    @staticmethod
    def account(account):
        if account not in ('personal','university'):raise ValueError('Unknown account')
    def map_section(self,account,id,parent,confirmed):
        self.account(account)
        if not isinstance(parent,str) or not parent or parent==id or id in PRIMARY_IDS or id=='other':raise ValueError('Choose an existing parent or a new sidebar category')
        if confirmed is not True:raise ValueError('Explicit structural confirmation required')
        return self.store.map_section(account,id,parent,confirmed)
    def customize_root(self,id,name,confirmed):
        if id not in PRIMARY_IDS or confirmed is not True or not isinstance(name,str) or not 1<=len(name.strip())<=80:raise ValueError('Confirm a valid canonical category name')
        return self.store.customize_root(id,name.strip(),confirmed)
