"""Bounded multi-message planning through the existing verified local tools."""
import json
import time
from typing import Protocol
from email_agent.application.hybrid_ai import message_languages,organization_schema
from email_agent.application.semantic_mail import SYSTEM,TAXONOMY_SYSTEM,SCHEMA,SEMANTIC_VERSION,digest,public_summary
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application.organization_contract import ORGANIZATION_PLANNING,FRESH_REVIEW_POLICY
from email_agent.application.local_organization_agent import LocalOrganizationAgent
from email_agent.application.evidence_references import request as reference_request


def root_scope_frames(frames,change,catalog):
    """Project a validated model plan's metadata; never invent message facts."""
    from email_agent.application.taxonomy_fit import novel_scope
    supporting=[dict(f,attributes=dict(f.get('attributes') or {})) for f in frames]
    if change.get('parent_id') is None and change.get('category_scope'):
        for frame in supporting:
            frame['attributes'].update(category_name=change['name'],category_scope=change['category_scope'],category_kind='domain')
    return supporting if novel_scope(supporting,catalog) else None


class GroupWorkPort(Protocol):
    def candidates(self,account:str): ...
    def excluded(self,account,id,key): ...
    def escalate(self,account,id,key,model,reason): ...
    def preference(self,account:str)->str: ...
    def resolve_semantic(self,account:str,id:str,complete:bool)->None: ...
    def group_candidates(self,account:str)->list[list[str]]: ...
    def claim_group(self,account:str,key:str)->bool: ...
    def claim_messages(self,account:str,ids:list[str])->bool: ...
    def release_messages(self,account:str,ids:list[str])->None: ...
    def finish_group(self,account:str,key:str,status:str,result:dict)->None: ...
    def task(self,account,id,status,reason,provider=None,model=None,**kwargs): ...


class HybridGroupOrganizer:
    def __init__(self,work:GroupWorkPort,organizer,inference,gate):
        self.work,self.organizer,self.inference,self.gate=work,organizer,inference,gate

    def step(self,account,budget_seconds=85,provider=None):
        if budget_seconds<5 or not self.organizer.store.local_policy(account)['enabled']:return None
        if getattr(self.organizer.store,'rebuild',lambda _:None)(account):return None  # Direct per-message review owns this account.
        if not callable(getattr(self.work,'group_candidates',None)):return None
        # No body/context construction when none of the authorized models has
        # measured taxonomy capability. Ordinary classification still proceeds.
        capability='section_proposal' if getattr(self.organizer.store,'canonical_mode',lambda:False)() else 'taxonomy'
        qualified=any((not provider or m.provider==provider) and any(q.get(capability,0)>=.9 for q in m.task_quality.values()) for m in self.work.candidates(account))
        report=getattr(self.work,'group_state',lambda *args:None)
        report(account,provider or 'all','scheduled' if qualified else 'no_authorized_taxonomy_capability')
        if not qualified:return None
        catalog=self.organizer.store.model_catalog(account)
        for ids in self.work.group_candidates(account):
            rows=[self.organizer.store.message_row(account,id) for id in ids]
            if len(rows)<3 or any(not r or not r['content_complete'] or r['decision']['source']=='manual' or r['input_fingerprint']!=row_fingerprint(r) for r in rows):continue
            mapped={'m'+str(i):r for i,r in enumerate(rows)}
            summaries=[public_summary(r,alias,'full') for alias,r in mapped.items()]
            data=dict(messages=summaries,catalog=[{k:c[k] for k in ('id','name','observed_types','kind','parent_id','purpose') if k in c} for c in catalog],local_organization=dict(standing_local_consent=True,tools=sorted(LocalOrganizationAgent.READS|LocalOrganizationAgent.WRITES),planning=ORGANIZATION_PLANNING))
            system=TAXONOMY_SYSTEM
            if rows[0].get('rebuild_id'):
                data.update(review_id=rows[0]['rebuild_id'],rejected_categories=[item for row in rows for item in row.get('rejected_categories',[])])
                system+=' '+FRESH_REVIEW_POLICY+' In a create change, a new root uses parent_id null and the same broad category name/scope as its supporting frames.'
            schema=organization_schema(data,SCHEMA)
            source_references=bool(rows[0].get('rebuild_id'))
            if source_references:
                data,schema=reference_request(data,schema)
                system+=' Evidence format override: return evidence items containing only source_id from the supplied labelled spans, never copied quotes. Include an excerpt source_id for each complete message. The server resolves exact original text; invented or cross-message handles are rejected.'
            identity={**data,'catalog':[{k:c[k] for k in ('id','name')} for c in catalog]}
            key='group:'+digest([SEMANTIC_VERSION,system,schema,identity,[row_fingerprint(r) for r in rows]])
            bound=len((system+json.dumps(data,ensure_ascii=False)+json.dumps(schema)).encode())+512
            languages=tuple(sorted({lang for s in summaries for lang in message_languages(s['excerpt']+' '+s['history_context'])}))
            candidates=self.inference.options(account,key,languages,bound,self.work.preference(account),capability,provider=provider)
            from email_agent.application.hybrid_organizer import HybridOrganizer
            rejection_key=key
            previous={pair for row in rows for pair in self.work.excluded(account,row['message_id'],rejection_key)}
            excluded=[(m.provider,m.model) for m in candidates if (m.provider,m.model) in previous or not all(m.task_quality.get(lang,{}).get(capability,0)>=.9 for lang in languages) or capability=='section_proposal' and not self.work.proposal_qualified(m,languages)]
            eligible=[m for m in candidates if (m.provider,m.model) not in excluded]
            if not eligible:continue
            model=eligible[0]
            key='group:'+digest([key,model.provider,model.model,model.fingerprint])
            if not self.work.claim_messages(account,ids):continue
            if not self.work.claim_group(account,key):
                self.work.release_messages(account,ids);continue
            model=eligible[0]
            for id in ids:self.work.task(account,id,'local_processing' if model.provider=='ollama' else 'cloud_processing','Reading a coherent collection',model.provider,model.model)
            try:
                response,model=self.inference.run(account,key,ids,system,data,schema,languages,self.work.preference(account),capability,excluded=excluded,budget_seconds=budget_seconds,provider=provider)
                frames,changes,issues=self.gate.accept(response.text,summaries,mapped,catalog,model,source_references=source_references)
                group_verified={alias for alias,f in frames.items() if f.get('understood') and f.get('quality_verified') and not f.get('analysis_reason')}
                changes=[change for change in changes if set(change['message_ids'])<=group_verified]
                # Section planning must not erase an already saved primary decision.
                if capability=='section_proposal':
                    from copy import deepcopy
                    for alias,row in mapped.items():
                        if alias in group_verified:
                            frames[alias]['proposed_primary_missing']=frames[alias].get('suggested_category_id') in (None,'other')
                            frames[alias]['section_proposal_source']={'provider':model.provider,'model':model.model}
                        if row['decision']['category_id']=='other' or row['decision']['status']!='classified' or not row.get('semantic'):continue
                        # A validated missing-purpose decision must reach proposal
                        # evaluation; stale primary metadata cannot erase it.
                        if alias in group_verified and frames[alias].get('proposed_primary_missing'):continue
                        retained=deepcopy(row['semantic']);retained['suggested_category_id']=row['decision']['category_id']
                        if alias in group_verified:
                            attrs=frames[alias].get('attributes') or {}
                            retained.setdefault('attributes',{}).update({k:v for k,v in attrs.items() if k in ('category_name','category_scope')})
                            retained['section_proposal_quality_verified']=True
                            retained['proposed_primary_missing']=frames[alias].get('suggested_category_id') in (None,'other')
                            retained['section_proposal_source']={'provider':model.provider,'model':model.model}
                        frames[alias]=retained
                    safe_changes=[]
                    for change in changes:
                        supporting=[dict(frames[a],account_id=account,message_id=mapped[a]['message_id']) for a in change['message_ids']]
                        if change['action']=='create' and all(f.get('proposed_primary_missing') for f in supporting):
                            scoped=root_scope_frames(supporting,change,catalog)
                            if scoped is None:continue
                            for alias,frame in zip(change['message_ids'],scoped):frames[alias]['attributes']=frame['attributes']
                            change={**change,'publication_kind':'category'}
                        safe_changes.append(change)
                    changes=safe_changes
                result=self.organizer.apply_validated(account,mapped,summaries,frames,changes,model.provider)
                moved=0;verified=0
                for alias,row in mapped.items():
                    after=self.organizer.store.message_row(account,row['message_id']);frame=frames.get(alias) or {}
                    placed=bool(after and after['decision']['category_id']!='other' and after['decision']['source']!='manual')
                    changed=bool(placed and after['decision']['category_id']!=row['decision']['category_id']);moved+=int(changed and row['decision']['category_id']=='other')
                    understood=bool(frame.get('understood') and frame.get('quality_verified') and not frame.get('analysis_reason') and (capability=='section_proposal' or not frame.get('workflow_needs_escalation')) and after and after['input_fingerprint']==row_fingerprint(after))
                    verified+=int(alias in group_verified)
                    if alias not in group_verified:
                        from email_agent.application.hybrid_organizer import HybridOrganizer
                        self.work.escalate(account,row['message_id'],rejection_key,model,'Collection needs independent quality escalation')
                    self.work.resolve_semantic(account,row['message_id'],understood)
                    status='classified' if placed and understood else 'analyzed_other' if understood else 'waiting_cloud'
                    if row.get('rebuild_id') and self.organizer.store.pending_category_proposal(account,row['message_id']):status='awaiting_category_approval'
                    self.work.task(account,row['message_id'],status,'Awaiting your category decision' if status=='awaiting_category_approval' else 'Verified collection organization' if changed else 'Collection examined; further evidence or a grouped decision may be needed',model.provider,model.model)
                result.update(status='group_partial' if verified!=len(rows) or issues else 'group_organized' if moved else 'group_analyzed',provider=model.provider,model=model.model,moved=moved,issues=len(issues))
                self.work.record_organization_result(account,key,model,verified==len(rows) and not issues,moved)
                self.work.finish_group(account,key,'done' if verified==len(rows) and not issues else 'partial',result)
                return result
            except Exception as exc:
                from email_agent.application.model_errors import classify_error
                failure=classify_error(exc)
                for row in rows:
                    if isinstance(exc,(ValueError,TypeError,KeyError)):self.work.escalate(account,row['message_id'],rejection_key,model,'Section planning evidence failed validation')
                    retained=capability=='section_proposal' and row['decision']['category_id']!='other' and row['decision']['status']=='classified'
                    self.work.task(account,row['message_id'],'classified' if retained else 'waiting_cloud','Primary classification retained; section planning will resume' if retained else 'Collection retained for bounded retry',due=0 if retained else time.time()+300)
                self.work.finish_group(account,key,'retry',dict(reason=failure.state))
                return dict(status='group_waiting',reason=failure.state)
        report(account,provider or 'all','no_eligible_cluster_with_current_capacity')
        return None
