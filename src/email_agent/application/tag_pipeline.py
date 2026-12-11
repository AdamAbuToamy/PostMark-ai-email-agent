"""Bounded small-batch readings; AI catalog retrieval and evidence build navigation."""
from collections import defaultdict
from threading import Lock
from copy import deepcopy
import json
import time
from typing import Protocol
from email_agent.application import tag_analysis
from email_agent.application.hybrid_ai import HybridInference,ModelFailure,message_languages
from email_agent.application.semantic_mail import digest
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.domain.mail_tags import TaggedMessage,supported_paths


class TagEvidence(Protocol):
    def active(self,account:str)->bool: ...
    def hold_unreadable(self,account:str,row:dict)->bool: ...
    def retry_state(self,account:str,rows:list[dict])->dict: ...
    def reject_analysis(self,account:str,row:dict,model,reason:str)->float: ...
    def claim(self,account:str)->str|None: ...
    def release(self,account:str,owner:str)->None: ...
    def context(self,account:str)->dict: ...
    def select(self,account:str,limit:int=2)->list[dict]: ...
    def current_records(self,account:str,root:str|None=None)->list[dict]: ...
    def published_paths(self,account:str)->dict: ...
    def assigned_targets(self,account:str,ids:list[str])->dict[str,str]: ...
    def contract_exclusions(self,account:str)->list[tuple[str,str]]: ...
    def record_contract_result(self,model,accepted:bool)->None: ...
    def organization_revision(self,account:str)->str: ...
    def organization_checkpoint(self,account:str,revision:str|None=None)->str|None: ...
    def propose_node(self,account:str,path:list[str],ids:list[str])->str|None: ...
    def apply_automatic(self,account:str,id:str)->dict: ...
    def save(self,account:str,rows:list,analyses:list,provider:str,model:str,attempt_id:int|None=None)->int: ...
    def rename_roots(self,account:str,analyses:list)->None: ...
    def record_root_review(self,account:str,raw:str,context:dict,attempt_id:int|None)->None: ...
    def record_icons(self,account:str,raw:str,context:dict,attempt_id:int|None)->None: ...
    def icon_review_due(self,account:str,revision:str)->bool: ...
    def finish_icon_review(self,account:str,revision:str)->None: ...
    def finalize_root_merges(self,account:str)->None: ...
    def resume_root_merges(self,account:str)->None: ...
    def idle_root_review(self,account:str)->tuple[dict,str]|None: ...
    def finish_idle_root_review(self,account:str,revision:str,complete:bool)->None: ...


class TagPipeline:
    def __init__(self,evidence:TagEvidence,work,inference:HybridInference,mailbox_review=None,review_catalog=False,merge_review=None,retention_review=None,catalog_review=None):
        self.evidence,self.work,self.inference=evidence,work,inference
        self.mailbox_review=mailbox_review
        self.review_catalog=review_catalog
        self.merge_review=merge_review
        self.retention_review=retention_review
        self.catalog_review=catalog_review
        self._guards_lock=Lock();self._account_guards={}

    def organize(self,account):
        from email_agent.application.organization_contract import PublicationBusy
        try:return self._organize(account)
        except PublicationBusy:
            # The durable proposal and old checkpoint remain for retry. A
            # publication lock is not an AI failure or a reason to stop reading.
            return dict(proposed=0,assigned=0,publication_waiting=True)

    def _organize(self,account):
        deadline=time.monotonic()+5
        self.evidence.resume_root_merges(account)
        self.evidence.finalize_root_merges(account)
        revision=self.evidence.organization_revision(account)
        if self.evidence.organization_checkpoint(account)==revision:return dict(proposed=0,assigned=0)
        records=self.evidence.current_records(account)
        roots=defaultdict(list)
        for r in records:roots[r['root_id']].append(r['message_id'])
        proposed=assigned=0
        published=self.evidence.published_paths(account)
        # No root appears for a lone message; proposals keep their evidence IDs.
        for root,ids in roots.items():
            if time.monotonic()>=deadline:return dict(proposed=proposed,assigned=assigned,publication_waiting=True)
            if (root,) not in published and len(ids)>=3:
                proposal=self.evidence.propose_node(account,[root],ids)
                if proposal:
                    proposed+=1
                    assigned+=self.evidence.apply_automatic(account,proposal).get('affected',0)
        published=self.evidence.published_paths(account)
        tagged=[TaggedMessage(r['message_id'],r['root_id'],r['relationship_id'],r['purpose_id']) for r in records if (r['root_id'],) in published]
        paths=supported_paths(tagged,published=frozenset(published))
        groups=defaultdict(list)
        for id,path in paths.items():groups[path].append(id)
        # A supported child is published only after its parent. Reflow uses saved
        # readings, never another AI request for messages supporting the new node.
        for depth in (2,3):
            nodes=defaultdict(list)
            for path,ids in groups.items():
                if len(path)>=depth:nodes[path[:depth]].extend(ids)
            for path,ids in nodes.items():
                if time.monotonic()>=deadline:return dict(proposed=proposed,assigned=assigned,publication_waiting=True)
                if path in published or path[:-1] not in published:continue
                id=self.evidence.propose_node(account,list(path),ids)
                if id:
                    result=self.evidence.apply_automatic(account,id);assigned+=result.get('affected',0)
                    published=self.evidence.published_paths(account)
        assigned_before={r['message_id']:r['current_category'] for r in self.evidence.current_records(account)}
        for path,ids in groups.items():
            if path not in published:continue
            ids=[id for id in ids if assigned_before.get(id)!=published[path]]
            for start in range(0,len(ids),50):
                if time.monotonic()>=deadline:return dict(proposed=proposed,assigned=assigned,publication_waiting=True)
                proposal=self.evidence.propose_node(account,list(path),ids[start:start+50])
                if proposal:assigned+=self.evidence.apply_automatic(account,proposal).get('affected',0)
        self.evidence.organization_checkpoint(account,revision)
        return dict(proposed=proposed,assigned=assigned)

    def review_idle(self,account,budget_seconds,provider):
        pending=self.evidence.idle_root_review(account)
        if not pending:return dict(status='awaiting_evidence_or_approval',accepted=0)
        context,revision=pending
        context={**context,'roots':[r for r in context['roots'] if r.get('support',0)>=3 or r.get('state')=='published']}
        ids=list(dict.fromkeys(m['message_id'] for r in context['roots'] for m in r.get('members',[])))
        if not ids:return dict(status='awaiting_evidence_or_approval',accepted=0)
        wire=deepcopy(context)
        for root in wire['roots']:
            root.pop('category_id',None);root.pop('icon_key',None)
            root.pop('peer_revision',None);root.pop('purpose_revision',None)
            if not root.get('review_required'):
                root['members']=root.get('members',[])[:1]
                root['purpose_distribution']=[[p['purpose'],p['count']] for p in root.get('purpose_distribution',[])]
            for member in root.get('members',[]):
                for field in ('input_fingerprint','relationship_id','purpose_id'):member.pop(field,None)
        ids=list(dict.fromkeys(m['message_id'] for r in wire['roots'] for m in r.get('members',[])))
        data=dict(account_id=account,analysis_run_id=self.work.rebuild(account),scope_review_targets=[r['id'] for r in wire['roots'] if r.get('review_required')][:2],messages=[],roots=wire['roots'],tags=[],rejections=context.get('rejections',[]),rejected_root_merges=context.get('rejected_root_merges',[]),review_only=True)
        data['pending_root_merges']=context.get('pending_root_merges',[])
        schema=dict(type='object',additionalProperties=False,properties=tag_analysis.root_review_properties(wire),required=['root_checks','root_merges'])
        key='root-review:'+digest([tag_analysis.ROOT_REVIEW_SYSTEM,data,schema])
        bound=len((tag_analysis.ROOT_REVIEW_SYSTEM+json.dumps(data,ensure_ascii=False)+json.dumps(schema)).encode())+512
        options=self.inference.options(account,key,'en',bound,self.work.preference(account),'tag_analysis',excluded=self.evidence.contract_exclusions(account),provider=provider)
        if self.review_catalog:
            options=[m for m in options if m.free and m.provider not in ('gemini','openai')]
            if options:provider=options[0].provider
        if not options:return dict(status='taxonomy_review_waiting',accepted=0)
        result=model=None;receipt_recorded=False
        try:
            result,model=self.inference.run(account,key,ids,tag_analysis.ROOT_REVIEW_SYSTEM,data,schema,'en',self.work.preference(account),complexity='tag_analysis',excluded=self.evidence.contract_exclusions(account),budget_seconds=min(45,budget_seconds),provider=provider,max_candidates=1,purpose='taxonomy_scope_review')
            obj=json.loads(result.text)
            if not isinstance(obj,dict) or set(obj)!={'root_checks','root_merges'} or not all(isinstance(obj[k],list) for k in obj):raise ValueError('Invalid root review response')
            self.evidence.record_root_review(account,result.text,context,result.usage.get('attempt_id'))
            after=self.evidence.context(account)
            before_required=set(data['scope_review_targets'])
            after_required={r['id'] for r in after['roots'] if r.get('review_required')}
            complete=not (before_required & after_required)
            self.work.record_organization_result(account,key,model,complete,0,newly_organized=0,validation_scope='taxonomy_scope',issues=None if complete else [dict(code='scope_review_incomplete')],attempt_id=result.usage.get('attempt_id'))
            receipt_recorded=True
            self.evidence.finish_idle_root_review(account,revision,complete)
            organized=self.organize(account)
            return dict(status='taxonomy_reviewed',accepted=0,progress=complete,**organized)
        except (ModelFailure,ValueError,TypeError,KeyError):
            if result is not None and not receipt_recorded:
                self.work.record_organization_result(account,key,model,False,0,newly_organized=0,validation_scope='taxonomy_scope',issues=[dict(code='scope_review_contract')],attempt_id=result.usage.get('attempt_id'))
            self.evidence.finish_idle_root_review(account,revision,False)
            return dict(status='taxonomy_review_waiting',accepted=0)

    def review_icons(self,account,budget_seconds,provider,context=None):
        from email_agent.application import category_icon_review as icons
        context=context or self.evidence.context(account)
        targets,data,schema=icons.request(account,context)
        if not targets:return None
        data['analysis_run_id']=self.work.rebuild(account)
        data['review_day']=int(time.time()//86400)
        key='icons:'+digest([icons.SYSTEM,data,schema])
        if not self.evidence.icon_review_due(account,key):return None
        bound=len((icons.SYSTEM+json.dumps(data,ensure_ascii=False)+json.dumps(schema)).encode())+512
        if not self.inference.options(account,key,'en',bound,self.work.preference(account),'tag_analysis',provider=provider):return None
        # Persist the bounded turn before network I/O, so interruption cannot
        # create an unbounded cosmetic retry loop. No mail task is completed.
        turn=self.evidence.finish_icon_review(account,key)
        result=model=None
        try:
            result,model=self.inference.run(account,key+':turn:'+str(turn),[],icons.SYSTEM,data,schema,'en',self.work.preference(account),complexity='tag_analysis',budget_seconds=min(45,budget_seconds),provider=provider,purpose='category_icons')
            icons.validate(result.text,targets)
            self.evidence.record_icons(account,result.text,dict(roots=targets,tags=[]),result.usage.get('attempt_id'))
            self.work.record_organization_result(account,key+':turn:'+str(turn),model,True,0,newly_organized=0,validation_scope='icons',attempt_id=result.usage.get('attempt_id'))
            return dict(status='icons_updated',accepted=0,progress=True)
        except (ModelFailure,ValueError,TypeError,KeyError):
            if result is not None:
                self.work.record_organization_result(account,key+':turn:'+str(turn),model,False,0,newly_organized=0,validation_scope='icons',issues=[dict(code='icon_review_contract')],attempt_id=result.usage.get('attempt_id'))
            return dict(status='icon_review_waiting',accepted=0)

    def in_progress(self,account):
        # The same live-thread guard used by step; no SQLite polling is needed.
        with self._guards_lock:
            guard=self._account_guards.get(account)
            return bool(guard and guard.locked())

    def step(self,account,budget_seconds=45,provider=None):
        # The database lease recovers crashed processes. A live thread may not
        # be duplicated when its lease expires during a slow local operation.
        with self._guards_lock:guard=self._account_guards.setdefault(account,Lock())
        if not guard.acquire(blocking=False):return dict(status='batch_in_progress',accepted=0)
        try:return self._step(account,budget_seconds,provider)
        finally:guard.release()

    def review_published_catalog(self,account,stage='catalog',budget_seconds=45):
        """Request one bounded review at the next normal account boundary."""
        if stage not in ('catalog','validation'):raise ValueError('Unknown review stage')
        if not self.evidence.active(account):return dict(status='pipeline_disabled',requests=0)
        if self.catalog_review is None:return dict(status='review_unavailable',requests=0)
        added=self.catalog_review.enqueue(account,stage)
        return dict(status='queued',requests=0,scheduled_requests=int(added))

    def _requested_catalog_review(self,account,budget_seconds,provider):
        if self.catalog_review is None:return None
        stage=self.catalog_review.pending_request(account)
        if stage is None:return None
        reviewer=self.catalog_review if stage=='catalog' else self.merge_review
        if reviewer is None:
            self.catalog_review.finish_request(account,stage,dict(status='review_unavailable',requests=0))
            return None
        before=self.work.attempt_version(account)
        result=reviewer.step(account,budget_seconds,provider)
        after=self.work.attempt_version(account)
        if result and result.get('status')=='catalog_waiting_turn':return result
        if result and result.get('status')=='catalog_waiting_capacity':return None
        if result is None and stage=='validation' and reviewer.store.deferred(account) is True:
            self.catalog_review.defer_request(account,stage,3)
            return None
        result=dict(result or dict(status='no_current_review',accepted=0),requests=int(before!=after))
        if result.get('retryable'):
            # A transport outage has not reviewed this catalog. Preserve the
            # explicit request while its normal cooldown permits mail turns.
            self.catalog_review.defer_request(account,stage,30 if result.get('requests') else 3)
        elif stage=='validation' and (result.get('requests') or result.get('progress')):
            # Drain all disjoint candidates, leaving ordinary mail turns between
            # independent reviews. Completion is checked on the following turn.
            self.catalog_review.defer_request(account,stage,30)
        else:self.catalog_review.finish_request(account,stage,result)
        return result if result.get('requests') or result.get('progress') else None

    def _step(self,account,budget_seconds=45,provider=None):
        owner=self.evidence.claim(account)
        if not owner:return dict(status='batch_in_progress',accepted=0)
        try:
            requested=self._requested_catalog_review(account,budget_seconds,provider)
            if requested and requested.get('status')=='catalog_waiting_turn':
                # Reserve the next turn of the busy reviewer, while other
                # normally admitted providers can continue ordinary mail.
                alternatives=self.inference.options(account,'catalog-waiting-mail','en',0,self.work.preference(account),'tag_analysis',provider=provider)
                alternatives=[m for m in alternatives if m.provider not in requested.get('waiting_providers',[])]
                if not alternatives:return requested
                provider=alternatives[0].provider
            elif requested:return requested
            selected=self.evidence.select(account,2)
            lanes=[]
            if self.merge_review:lanes.append('merge')
            if self.mailbox_review:lanes.append('mailbox')
            if self.retention_review:lanes.append('retention')
            if self.review_catalog:lanes.append('scope')
            lane=self.evidence.auxiliary_lane(account,bool(selected),lanes)
            helpers={'merge':self.merge_review,'mailbox':self.mailbox_review,'retention':self.retention_review}
            if lane in helpers and helpers[lane]:
                result=helpers[lane].step(account,budget_seconds,provider)
                if result:return result
            if lane=='scope':
                if self.catalog_review:
                    catalog=self.catalog_review.step(account,budget_seconds,provider)
                    if catalog and (catalog.get('progress') or catalog.get('requests')):return catalog
                pending=self.evidence.idle_root_review(account)
                if pending and any(r.get('review_required') for r in pending[0]['roots']):
                    audit=self.review_idle(account,budget_seconds,provider)
                    if audit.get('progress') or audit['status']=='taxonomy_reviewed':return audit
            organized=self.organize(account)
            if not selected:
                result=self.review_idle(account,budget_seconds,provider)
                if result['status']=='awaiting_evidence_or_approval':
                    icons=self.review_icons(account,budget_seconds,provider)
                    if icons:return dict(organized,**icons)
                return dict(organized,**result)
            rows=[];held=0
            for row in selected:
                summary=tag_analysis.public_summary(row,'input','full')
                if not summary['excerpt'].strip():held+=int(self.evidence.hold_unreadable(account,row))
                else:rows.append(row)
            if not rows:return dict(status='input_requires_review',accepted=0,progress=bool(held),**organized)
            context=self.evidence.context(account)
            retries=self.evidence.retry_state(account,rows)
            for row in rows:
                state=retries[row['message_id']]
                if state['reason']:row['previous_validation_issue']=dict(code=state['reason'],failed_attempts=state['failures'])
            contract=set(self.evidence.contract_exclusions(account))
            full_context=context
            if self.review_catalog:
                # Dedicated scope review above owns historical evidence. A
                # deferred audit must not expand or block ordinary readings.
                context={**context,'roots':[{**r,'review_required':False} for r in context['roots']]}
            from email_agent.application.tag_catalog_routing import narrow
            try:context=narrow(account,rows,context,self.inference,self.work.preference(account),contract,provider,self.work)
            except ModelFailure:
                # Retrieval only reduces context size. Preserve the complete
                # catalog and let ordinary context/consent/capacity admission
                # decide whether a full reading is possible; never drop meaning
                # or turn an unavailable auxiliary route into a global barrier.
                for row in rows:self.work.task(account,row['message_id'],'waiting_cloud','Tag pipeline: full catalog retained after provisional retrieval unavailable')
            def prepare(members):
                summaries,data,schema=tag_analysis.request(account,members,context)
                language=message_languages(' '.join(r['body'] for r in members))
                bound=len((tag_analysis.SYSTEM+json.dumps(data,ensure_ascii=False)+json.dumps(schema)).encode())+512
                key=digest([tag_analysis.VERSION,tag_analysis.SYSTEM,data,schema,[row_fingerprint(r) for r in members],{kind:[v['id'] for v in context[kind]] for kind in ('roots','tags')}])
                excluded=contract|{pair for row in members for pair in retries[row['message_id']]['excluded']}|{pair for row in members for pair in self.work.excluded(account,row['message_id'],key)}
                options=self.inference.options(account,key,language,bound,self.work.preference(account),'tag_analysis',excluded=excluded,provider=provider)
                if any(r.get('relationship_identity_recheck') for r in members):
                    excluded|={(m.provider,m.model) for m in options if not m.free or m.provider in ('gemini','openai')}
                    options=[m for m in options if m.free and m.provider not in ('gemini','openai')]
                return summaries,data,schema,language,key,excluded,options
            prepared=prepare(rows)
            if len(rows)>1 and not prepared[-1]:
                # A rejected member must not deprive its fresh neighbor of an
                # available provider. Retry separately when eligibility differs.
                for row in sorted(rows,key=lambda r:retries[r['message_id']]['failures']):
                    candidate=prepare([row])
                    if candidate[-1]:rows=[row];prepared=candidate;break
            summaries,data,schema,language,key,excluded,options=prepared
            if not options:
                icons=None if any(r.get('relationship_identity_recheck') for r in rows) else self.review_icons(account,budget_seconds,provider,context)
                if icons:return dict(organized,**icons)
                for row in rows:
                    due=max(time.time()+30,retries[row['message_id']]['retry_at'])
                    self.work.task(account,row['message_id'],'waiting_cloud','Tag pipeline: waiting for another authorized model or input-scoped retry',due=due)
                return dict(status='waiting_model',accepted=0,**organized)
            if any(r.get('relationship_identity_recheck') for r in rows):provider=options[0].provider
            for row in rows:self.work.task(account,row['message_id'],'cloud_processing','Tag pipeline: analyzing current messages',provider=provider)
            try:
                result,model=self.inference.run(account,key,[r['message_id'] for r in rows],tag_analysis.SYSTEM,data,schema,language,self.work.preference(account),complexity='tag_analysis',excluded=excluded,budget_seconds=min(45,budget_seconds),provider=provider)
            except ModelFailure:
                for row in rows:self.work.task(account,row['message_id'],'waiting_cloud','Tag pipeline: waiting for authorized model capacity',due=time.time()+30)
                return dict(status='waiting_model',accepted=0,**organized)
            from email_agent.application.tag_wire_ids import expand_response
            wire_text=expand_response(result.text,context)
            try:analyses,rejected=tag_analysis.validate_members(wire_text,rows,summaries,{**full_context,**({'tag_catalog_root_ids':context['tag_catalog_root_ids']} if 'tag_catalog_root_ids' in context else {})},require_retention=bool(getattr(self.evidence,'retention_required',lambda _:False)(account)))
            except (ValueError,TypeError,KeyError) as exc:
                analyses=[];rejected=[dict(message_id=row['message_id'],code=tag_analysis.validation_code(exc),wire=True) for row in rows]
            if analyses:self.evidence.record_contract_result(model,True)
            elif rejected and all(issue['wire'] for issue in rejected):self.evidence.record_contract_result(model,False)
            by_id={row['message_id']:row for row in rows}
            for issue in rejected:
                row=by_id[issue['message_id']]
                self.evidence.reject_analysis(account,row,model,issue['code'])
                self.work.escalate(account,row['message_id'],key,model,issue['code'])
                self.work.task(account,row['message_id'],'waiting_cloud','Tag pipeline: '+issue['code']+'; another model may retry',due=time.time()+15)
            accepted=0;accepted_rows=[by_id[a.message_id] for a in analyses]
            if analyses:
                try:accepted=self.evidence.save(account,accepted_rows,analyses,model.provider,model.model,attempt_id=result.usage.get('attempt_id'))
                except ValueError:
                    self.work.record_organization_result(account,key,model,False,0,newly_organized=0,issues=[dict(code='stale_evidence')],deferred_reason='input_or_decision_changed',attempt_id=result.usage.get('attempt_id'))
                    for row in accepted_rows:self.work.task(account,row['message_id'],'waiting_cloud','Tag pipeline: message or decision changed; reload current evidence',due=time.time()+5)
                    return dict(status='stale_evidence',accepted=0,**organized)
                self.evidence.rename_roots(account,analyses)
            if analyses or not all(issue['wire'] for issue in rejected):
                self.evidence.record_icons(account,wire_text,context,result.usage.get('attempt_id'))
                self.evidence.record_root_review(account,wire_text,context,result.usage.get('attempt_id'))
                organized=self.organize(account)
            targets=self.evidence.assigned_targets(account,[r['message_id'] for r in accepted_rows])
            changes=sum(targets.get(r['message_id']) not in (None,'other',r['decision']['category_id']) for r in accepted_rows)
            newly=sum(r['decision']['category_id']=='other' and targets.get(r['message_id']) not in (None,'other') for r in accepted_rows)
            issues=[dict(code='tag_analysis_contract' if i['wire'] else 'tag_analysis_semantic_binding',message_id=i['message_id'],reason=i['code']) for i in rejected]
            self.work.record_organization_result(account,key,model,not rejected,changes,newly_organized=newly,issues=issues or None,deferred_reason='tag_analysis_saved' if accepted and not changes else None,attempt_id=result.usage.get('attempt_id'))
            return dict(status='partially_analyzed' if accepted and rejected else 'analyzed' if accepted else 'invalid_analysis',accepted=accepted,rejected=len(rejected),provider=model.provider,model=model.model,progress=bool(accepted),**organized)
        finally:self.evidence.release(account,owner)
