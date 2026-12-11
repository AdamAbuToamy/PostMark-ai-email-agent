"""Composition and transport for canonical roots and explicit section approval."""
import json
from typing import Literal
from fastapi import BackgroundTasks,HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from email_agent.application.canonical_taxonomy import CanonicalTaxonomy
from email_agent.infrastructure.database.canonical_taxonomy_store import SQLiteCanonicalTaxonomyStore
from email_agent.api.message_management import authorize_local_change

class CatalogReviewRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    confirmed:StrictBool
    stage:Literal['catalog','validation']='catalog'

class RootChange(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=80)
    confirmed:StrictBool
class ParentChoice(BaseModel):
    model_config=ConfigDict(extra='forbid')
    parent_id:str
    confirmed:StrictBool
class SectionRevision(BaseModel):
    model_config=ConfigDict(extra='forbid')
    fingerprint:str
    name:str=Field(min_length=1,max_length=60)
    parent_id:str
    use_existing:str|None=None
class ApprovalItem(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id:str
    fingerprint:str
class SectionApproval(BaseModel):
    enqueue:StrictBool=False
    model_config=ConfigDict(extra='forbid')
    items:list[ApprovalItem]=Field(min_length=1,max_length=50)
    approved:StrictBool
    confirmed:StrictBool

def merge_preview(plan,categories):
    if plan.get('action')!='merge_roots':return {}
    catalog={c['id']:c for c in categories};sources=[]
    for before in plan.get('expected_roots',[]):
        category=catalog.get(before.get('category_id'))
        published=before.get('state')=='published' and category is not None
        missing=bool(before.get('category_id')) and not published
        sources.append(dict(id=before['id'],name=category['name'] if published else before['name'],category_id=before.get('category_id') if published else None,state='unavailable' if missing else 'published' if published else 'proposed',unchanged=not published or before['name']==category['name']))
    target=next((s for s in sources if s['id']==plan.get('merge_target')),None)
    count=sum(s['state']=='published' for s in sources)
    kind='existing_categories' if count==len(sources) and count else 'expand_category' if count else 'combine_proposals'
    ready=bool(target and sources and all(s['state']!='unavailable' and s['unchanged'] for s in sources) and (not count or target['state']=='published'))
    return dict(merge_sources=sources,merge_target=target,merge_kind=kind,merge_preview_ready=ready)



def scope_readiness(store,account,proposals):
    """One connection per response, never one connection per historical card."""
    from email_agent.infrastructure.database.root_consolidation_store import reviewed,comparison_context
    wanted={p['payload']['tag_path'][0] for p in proposals
        if p['status'] in ('suggested','deferred','approved','validation_pending','needs_review')
        and p['payload'].get('source')=='tag_pipeline'
        and p['payload'].get('action')=='create'
        and len(p['payload'].get('tag_path',[]))==1}
    if not wanted:return {}
    with store.connect() as db:
        context=comparison_context(db,account)
        return {root['id']:reviewed(db,account,root,context) for root in context['roots']
            if root['state']=='collecting' and root['id'] in wanted}


def register_canonical_taxonomy(app,messages,categories):
    store=SQLiteCanonicalTaxonomyStore(messages.database_path,categories);store.initialize();service=CanonicalTaxonomy(store)
    app.state.canonical_taxonomy=service
    from email_agent.application.message_records import DomainRecords
    from email_agent.infrastructure.database.domain_record_store import SQLiteDomainRecords
    record_store=SQLiteDomainRecords(messages.database_path,app.state.semantic_organizer.store);record_store.initialize()
    record_service=DomainRecords(record_store);app.state.domain_records=record_service;app.state.domain_record_store=record_store
    def execute(call,*args):
        try:return call(*args)
        except ValueError as exc:raise HTTPException(409,str(exc)) from exc
    @app.get('/api/taxonomy/{account}')
    def snapshot(account:str,summary_only:bool=False,active_only:bool=False):
        if summary_only:
            execute(service.account,account)
            return app.state.semantic_organizer.store.proposal_notifications(account)
        result=execute(service.snapshot,account)
        organizer=app.state.semantic_organizer
        states={'suggested':'proposed','deferred':'draft','approved':'approved','dismissed':'rejected','applied':'published','undone':'rolled_back','superseded':'superseded'}
        proposals=[]
        choices=organizer.store.proposals(account,current_only=True,active_only=active_only)
        readiness=scope_readiness(organizer.store,account,choices)
        from email_agent.infrastructure.database.merge_review_store import reviewed_choice
        with organizer.store.connect() as db:
            merge_approvals={p['id']:reviewed_choice(db,dict(p,payload=json.dumps(p['payload']))) for p in choices if p['status'] in ('suggested','deferred','approved','validation_pending') and p['payload'].get('action')=='merge_roots'}
            merge_scopes={p['id']:bool(db.execute('SELECT 1 FROM tag_merge_validations WHERE proposal_id=? AND fingerprint=? AND accepted=1',(p['id'],p['fingerprint'])).fetchone()) for p in choices if p['payload'].get('action')=='merge_roots'}
        for p in choices:
            plan=p['payload'];ops=plan.get('operations',[]);parent=plan.get('parent_id')
            state=states.get(p['status'],'draft')
            scope_ready=p['status']!='validation_pending'
            if plan.get('source')=='tag_pipeline' and plan.get('action')=='create' and len(plan.get('tag_path',[]))==1:
                scope_ready=scope_ready and readiness.get(plan['tag_path'][0],True)
            if state=='proposed' and not parent and plan.get('publication_kind')!='category':state='draft'
            if state=='published' and plan.get('reused_existing'):state='merged_into_existing'
            preview=merge_preview(plan,result['roots']+result['sections'] if p['status']=='applied' else result['roots'])
            approval_ready=merge_approvals.get(p['id'])
            if preview and not preview['merge_preview_ready']:approval_ready=False
            if state=='draft' and approval_ready:state='proposed'
            if preview:scope_ready=scope_ready and preview['merge_preview_ready']
            if preview:scope_ready=scope_ready and merge_scopes[p['id']]
            profile_only=bool(ops) and all(o.get('kind')=='profile' and o.get('id')=='other' for o in ops) and not plan.get('assignments')
            proposals.append(dict(**preview,approval_ready=approval_ready,scope_review_ready=scope_ready,merge_roots=[] if preview.get('merge_kind')=='combine_proposals' else plan.get('merge_root_names',[]),merge_reason=(plan.get('merge_scope','')+' '+plan.get('reason','')).strip() if plan.get('action')=='merge_roots' else None,converted_from_category=plan.get('converted_from_category',False),requires_approval=not profile_only and (bool(plan.get('requires_approval')) or any(o.get('kind')=='create' and not o.get('parent_id') or o.get('kind')=='rename' and not parent for o in ops)),source=plan.get('source'),review_policy=plan.get('review_policy'),supporting_count=plan.get('supporting_count',len(plan.get('evidence_fingerprints',{}))),proposal_kind=plan.get('publication_kind','section' if parent else 'unresolved'),id=p['id'],name=plan['name'],parent_id=parent,icon_key=next((o.get('icon_key') for o in ops if o['kind']=='create'),'folder-open'),state=state,fingerprint=p['fingerprint'],count=plan.get('affected',0),evidence_count=plan.get('supporting_count',len(plan.get('evidence_fingerprints',{}))) if plan.get('review_policy')=='direct-review-1' and p['status'] in ('suggested','approved') else len(plan.get('evidence_fingerprints',{})),summary='Supporting messages; review the parent and scope before publication',existing_considered=[c['id'] for c in plan.get('expected_categories',[])],duplicate_risk='review' if not parent else 'checked',uncertainty='Parent unresolved' if not parent and plan.get('publication_kind')!='category' else None,message_ids=list(plan.get('evidence_fingerprints',{})),category_ids=plan.get('category_ids',[])))
        result['proposals']=proposals
        from email_agent.application.root_scope import ROOT_SCOPE_CONTRACT
        result['root_scope_contract']=ROOT_SCOPE_CONTRACT
        result['review_policy_contract']='fair-maintenance-retention-2'
        result['proposal_read_contract']='current-comparisons-single-draft-2'
        result['active_only']=active_only
        result['merge_execution_contract']='immediate-parent-refinement-2'
        from email_agent.application.catalog_review import CONTRACT
        result['catalog_review_contract']=CONTRACT if getattr(getattr(app.state,'tag_pipeline',None),'catalog_review',None) is not None else None
        return result
    @app.get('/api/taxonomy/{account}/review-catalog')
    def catalog_requests(account:str):
        execute(service.account,account)
        pipeline=getattr(app.state,'tag_pipeline',None)
        reviewer=getattr(pipeline,'catalog_review',None)
        return dict(requests=reviewer.requests(account) if reviewer else [])

    @app.post('/api/taxonomy/{account}/review-catalog')
    def review_catalog(account:str,payload:CatalogReviewRequest,request:Request):
        authorize_local_change(request);execute(service.account,account)
        if not payload.confirmed:raise HTTPException(400,'Confirm this single free catalog review')
        pipeline=getattr(app.state,'tag_pipeline',None)
        if pipeline is None:raise HTTPException(409,'Catalog review is unavailable')
        return execute(pipeline.review_published_catalog,account,payload.stage,45)

    @app.get('/api/taxonomy/{account}/proposals/{id}/evidence')
    def evidence(account:str,id:str,offset:int=0):
        return execute(app.state.semantic_organizer.proposal_evidence,account,id,offset)

    @app.post('/api/taxonomy-system/migrations/preview')
    def preview(request:Request):
        authorize_local_change(request);return execute(service.preview)
    @app.post('/api/taxonomy-system/migrations/{id}/apply')
    def apply_migration(id:str,request:Request):
        authorize_local_change(request);return execute(service.migrate,id)
    @app.post('/api/taxonomy-system/migrations/{id}/rollback')
    def rollback(id:str,request:Request):
        authorize_local_change(request);return execute(service.rollback,id)
    @app.post('/api/taxonomy-system/roots/{id}')
    def customize(id:str,payload:RootChange,request:Request):
        authorize_local_change(request);return execute(service.customize_root,id,payload.name,payload.confirmed)
    @app.post('/api/taxonomy/{account}/legacy/{id}/parent')
    def parent(account:str,id:str,payload:ParentChoice,request:Request):
        authorize_local_change(request);return execute(service.map_section,account,id,payload.parent_id,payload.confirmed)
    @app.post('/api/taxonomy/{account}/proposals/{id}/revise')
    def revise(account:str,id:str,payload:SectionRevision,request:Request):
        authorize_local_change(request);execute(service.account,account)
        return execute(app.state.semantic_organizer.store.revise_proposal,account,id,payload.fingerprint,payload.name,payload.parent_id,payload.use_existing)
    @app.post('/api/taxonomy/{account}/proposals/decide')
    def decide(account:str,payload:SectionApproval,request:Request,background_tasks:BackgroundTasks):
        authorize_local_change(request);execute(service.account,account)
        if not payload.confirmed:raise HTTPException(409,'Confirm the exact selected section previews')
        if len({i.id for i in payload.items})!=len(payload.items):raise HTTPException(400,'Duplicate proposal IDs')
        results=[]
        for item in payload.items:
            try:results.append(dict(id=item.id,**app.state.semantic_organizer.decide(account,item.id,item.fingerprint,payload.approved,**({'enqueue':True} if payload.enqueue else {}))))
            except ValueError as exc:results.append(dict(id=item.id,status='failed',reason=str(exc)))
        if any(r.get('queued') for r in results):background_tasks.add_task(getattr(app.state,'publish_approved',app.state.semantic_organizer.publish_approved),account)
        pipeline=getattr(app.state,'tag_pipeline',None)
        if payload.approved and pipeline is not None and any(r.get('review_pending') for r in results):pipeline.review_published_catalog(account,'validation')
        return dict(results=results)

    @app.get('/api/domain-records/{account}')
    def records(account:str,kind:str|None=None):return execute(record_service.list,account,kind)
    class RecordStatus(BaseModel):
        model_config=ConfigDict(extra='forbid')
        field:str=Field(min_length=1,max_length=40)
        value:str=Field(min_length=1,max_length=80)
    @app.post('/api/domain-records/{account}/{id}/status')
    def record_status(account:str,id:str,payload:RecordStatus,request:Request):
        authorize_local_change(request);return execute(record_service.override,account,id,payload.field,payload.value)
    class CourseAlias(BaseModel):
        model_config=ConfigDict(extra='forbid')
        alias:str=Field(min_length=1,max_length=120)
        course_id:str=Field(min_length=1,max_length=120)
        name:str=Field(min_length=1,max_length=120)
        confirmed:StrictBool
    @app.post('/api/domain-records/{account}/course-alias')
    def course_alias(account:str,payload:CourseAlias,request:Request):
        authorize_local_change(request);return execute(record_service.course_alias,account,payload.alias,payload.course_id,payload.name,payload.confirmed)
    class ImportantContact(BaseModel):
        model_config=ConfigDict(extra='forbid')
        address:str=Field(min_length=3,max_length=254)
        name:str=Field(default='',max_length=80)
        confirmed:StrictBool
    @app.post('/api/domain-records/{account}/important-contact')
    def contact(account:str,payload:ImportantContact,request:Request):
        authorize_local_change(request);return execute(record_service.contact,account,payload.address,payload.name,payload.confirmed)

    class WorkflowChange(BaseModel):
        model_config=ConfigDict(extra='forbid')
        state:str=Field(max_length=30)
    @app.get('/api/domain-records/{account}/messages/{id}/workflow')
    def message_workflow(account:str,id:str):return execute(record_service.workflow,account,id)
    @app.post('/api/domain-records/{account}/messages/{id}/workflow')
    def set_message_workflow(account:str,id:str,payload:WorkflowChange,request:Request):
        authorize_local_change(request);return execute(record_service.set_workflow,account,id,payload.state)
