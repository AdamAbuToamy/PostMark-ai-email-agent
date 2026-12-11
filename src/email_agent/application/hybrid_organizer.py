"""Resumable semantic work uses the existing organizer's verified local tools."""
import json
import time
from email_agent.application.hybrid_ai import HybridInference,ClassificationQualityGate,message_languages,organization_schema,routing_quality
from email_agent.application.semantic_mail import SYSTEM,SCHEMA,SINGLE_MESSAGE_SYSTEM,public_summary,digest,SEMANTIC_VERSION
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application import primary_classification as primary_contract
from email_agent.application.evidence_references import request as reference_request,SYSTEM as REFERENCE_SYSTEM,VERSION as REFERENCE_VERSION





class NavigationContextPending(ValueError):
    """A valid purpose needs collection discovery, not another identical read."""

class HybridOrganizer:
    def __init__(self,store,organizer,providers,legacy_step=None,health_check=lambda:None,qualification_ready=lambda:False,tag_pipeline=None):
        self.tag_pipeline=tag_pipeline
        self.store,self.organizer=store,organizer
        self.inference=HybridInference(store,providers);self.gate=ClassificationQualityGate();self.legacy_step=legacy_step
        self.health_check=health_check
        self.qualification_ready=qualification_ready
        from email_agent.application.semantic_fit import SemanticFitService
        self.semantic_fit=SemanticFitService(store,organizer.store,self.inference)

    def _recover_saved(self,account,row,catalog,excluded,models):
        """Recheck each rejected saved reply once per evidence/validator version.

        Formatting fixes must not strand usable evidence or trigger another
        inference. Failed semantic checks remain excluded and are checkpointed.
        """
        if row['decision'].get('source')=='manual' or row.get('rejected_categories'):return None
        canonical=getattr(self.organizer.store,'canonical_mode',lambda:False)()
        if canonical and not row.get('rebuild_id'):
            legacy=digest(['evidence-v1',SEMANTIC_VERSION,row_fingerprint(row),sorted((c['id'],c['name']) for c in catalog)])
            excluded=list(set(excluded)|set(self.store.excluded(account,row['message_id'],legacy)))
        if row.get('rebuild_id'):
            prior=self.store.excluded(account,row['message_id'],self.evidence_key(row,catalog,legacy_reason_bound=True))
            prior_format=self.store.excluded(account,row['message_id'],self.evidence_key(row,catalog,format_contract="explanation-bound-640-1"))
            excluded=list(set(excluded)|set(prior)|set(prior_format))
        if not excluded:return None
        summary=None
        for model in models:
            if (model.provider,model.model) not in excluded:continue
            saved=self.store.rejected_result(account,row['message_id'],model)
            if not saved or row.get('rebuild_id') and saved.get('review_id')!=row['rebuild_id']:continue
            # Reuse only this exact complete input, prompt, catalog and feedback.
            if row.get('rebuild_id'):
                from email_agent.application import direct_review
                _,current_public,current_schema,current_key,_=self.inputs(account,row,catalog)
                previous_key=direct_review.prior_reason_request_key(current_public,current_schema,row_fingerprint(row))
                if saved['key'] not in (current_key,previous_key):continue
            marker=digest(['saved-validation-10-format-compat',account,self.evidence_key(row,catalog),model.provider,model.model,model.fingerprint,model.quality,model.task_quality,model.workflow_quality,saved['attempt_id']])
            if self.organizer.store.cache(marker) is not None:continue
            summary=summary or public_summary(row,'m0','full')
            try:
                raw=saved['response'];choices=None
                if row.get('rebuild_id'):
                    from email_agent.application import direct_review
                    raw,choices=direct_review.expand(raw,[summary],catalog,self.review_context(account)['pending_categories'])
                frames,changes,issues=self.gate.accept(raw,[summary],{'m0':row},catalog,model,source_references=True,primary_any_language=True,primary_compact=canonical and not row.get('rebuild_id'),primary_role='review' if row.get('rebuild_id') else 'primary',scope_verification_required=getattr(self.organizer.store,'fit_required',lambda _:False)(account) is True)
                if choices is not None:
                    direct_review.mark(frames,choices)
                    if not issues:self._bind_navigation_reading(account,frames)
                    from email_agent.application.classification_context import retain_or_defer_section
                    for frame in frames.values():
                        retain_or_defer_section(frame,model,message_languages(row['body']),self.review_context(account)['existing_internal_groups'],catalog)
                    for frame in frames.values():
                        if direct_review.conflict_reason(frame,summary):frame.update(understood=False,analysis_reason='category_domain_conflict')
                frame=frames.get('m0') or {}
                accepted=not changes and not issues and frame.get('understood') and frame.get('quality_verified') and not frame.get('analysis_reason') and (not canonical or frame.get('suggested_category_id') or row['decision']['category_id']=='other')
            except (ValueError,TypeError,KeyError):accepted=False
            if accepted:return model,saved,summary,marker
            self.organizer.store.cache(marker,'rejected')
        return None

    def refresh_eligibility(self,account,limit=100,*,defer_busy=False):
        """Bounded local preflight, not inference; never claims understanding."""
        catalog=self.organizer.store.model_catalog(account,include_observed=not self.organizer.store.canonical_mode())
        models=self.store.models()
        allowed=self.store.candidates(account);preference=self.store.preference(account)
        from email_agent.application.hybrid_ai import ModelCapability,ACTIVE_PROVIDERS
        from email_agent.application.routing_reason import explain
        evaluated=[ModelCapability(**m['payload']) for m in models if m['provider'] in ACTIVE_PROVIDERS and m['payload']['validated'] and m['payload']['structured']]
        # Observed examples and cooldown flips are not a new global task version.
        from email_agent.application.direct_review import EXPLANATION_CONTRACT,SYSTEM as REVIEW_SYSTEM
        from email_agent.application.semantic_fit import scope_contract
        revision=digest(['eligibility-v10-navigation-policy',EXPLANATION_CONTRACT,digest(REVIEW_SYSTEM),scope_contract(),preference,[(m.provider,m.model,m.fingerprint,m.quality,m.context) for m in evaluated],[(m.provider,m.model) for m in allowed],[(c['id'],c['name']) for c in catalog],SINGLE_MESSAGE_SYSTEM])
        states=self.store.routing_states(account,evaluated,allowed)
        # Background readiness is advisory. Do not rebuild hundreds of request
        # contexts while all usable lanes are busy/cooling down. Wire admission
        # still checks live permissions, budget, health and capacity per request.
        readiness=[states[m.provider,m.model]['reason'] for m in allowed]
        if defer_busy and 'provider_busy' in readiness and 'ready' not in readiness:return 0
        updates=[];language_updates=[];deadline=time.monotonic()+3
        ids=self.store.routing_items(account,revision,limit)
        def routing_rows():
            for offset in range(0,len(ids),16):
                if time.monotonic()>deadline:return
                rows=self.organizer.store.message_rows(account,ids[offset:offset+16])
                for id in ids[offset:offset+16]:yield id,rows.get(id)
        context=None
        for id,row in routing_rows():
            if time.monotonic()>deadline:break
            if not row or not row['content_complete']:continue
            if row.get('rebuild_id') and context is None:context=self.review_context(account)
            summary,public,schema,key,bound=self.inputs(account,row,catalog,review_context=context)
            languages=message_languages(summary.get('excerpt','')+' '+summary.get('history_context',''))
            language_updates.append((id,row.get('content_digest'),languages))
            excluded=self.store.excluded(account,id,self.evidence_key(row,catalog))
            code,reason,resume=explain(evaluated,allowed,languages,bound,excluded,states,preference)
            ready_local=code=='ready' and any(m.provider=='ollama' and states[m.provider,m.model]['reason']=='ready' and routing_quality(m,languages,'review' if row.get('rebuild_id') else 'routine')>=.9 and bound+m.output_limit<=m.context and (m.provider,m.model) not in excluded for m in allowed)
            updates.append((id,revision,'ready_local' if ready_local else 'waiting_cloud',reason,code,resume))
        self.store.route_tasks(account,updates)
        self.store.cache_languages(account,language_updates)
        return len(updates)

    @staticmethod
    def evidence_key(row,catalog,*,legacy_reason_bound=False,format_contract=None):
        # Volatile observed type counts and automatic assignments are not new
        # message evidence. Structural category changes still permit reassessment.
        # Internal sections cannot change a primary-only decision or clear its
        # quality rejection. The wire request also contains only these roots.
        primary=[c for c in catalog if c.get('kind')=='root' or c['id']=='other']
        identity=['evidence-v2',primary_contract.VERSION,SEMANTIC_VERSION,row_fingerprint(row),sorted((c['id'],c['name']) for c in (primary or catalog))]
        if row.get('navigation_revision'):identity.extend(['navigation-context',row['navigation_revision']])
        if row.get('rebuild_id'):
            from email_agent.application.direct_review import POLICY_VERSION,EXPLANATION_CONTRACT
            from email_agent.application import direct_review
            identity.extend([POLICY_VERSION,row['rebuild_id'],row.get('rejected_categories',[]),(row.get('semantic') or {}).get('regroup_revision')])
        if row.get('rebuild_id') and not legacy_reason_bound:
            identity.extend([format_contract or EXPLANATION_CONTRACT,'independent-scope-fit-1',
                min(1,(row.get('semantic') or {}).get('fit_rejection_count',0)),
                [(c['id'],c.get('purpose','')) for c in primary],digest(direct_review.SYSTEM)])
        return digest(identity)

    @staticmethod
    def request_system(row,canonical):
        if row.get('rebuild_id'):
            # Application policy is trusted instruction, not untrusted email JSON.
            from email_agent.application.direct_review import SYSTEM
            return SYSTEM
        return primary_contract.SYSTEM if canonical else REFERENCE_SYSTEM

    def review_context(self,account):
        """One preflight snapshot; never reused across passes or inference calls."""
        observed=getattr(self.organizer.store,"scope_context",lambda _:[])(account)
        if not isinstance(observed,list):observed=[]
        from email_agent.application.semantic_mail import safe_text
        reading=getattr(self.organizer.store,"discovery_reading",lambda _:None)(account)
        discovery=(getattr(self.organizer.store,"navigation_policy",lambda _:False)(account) is True)
        survey=[dict(name=c["name"],scope=c["scope"]) for c in reading.get("candidates",[])] if discovery and isinstance(reading,dict) else []
        return dict(
            navigation_reading=reading if discovery else None,
            account_context=dict(account_id=account,observed_subjects=[safe_text(r["subject"],160) for r in observed],
                note="Mixed raw inbox subjects across its timeline; never evidence for the current message."),
            context_message_ids=[r["message_id"] for r in observed],
            existing_internal_groups=getattr(self.organizer.store,'section_vocabulary',lambda _:[])(account),
            catalog_review=getattr(self.organizer.store,'rejected_scope_context',lambda _:[])(account) if (getattr(self.organizer.store,'fit_required',lambda _:False)(account) is True) else [],
            pending_categories=[dict(name=p['payload']['name'],scope=p['payload']['reason'])
                for p in self.organizer.store.proposals(account)
                if p['status']=='suggested' and p['payload'].get('publication_kind')=='category' and (not discovery or p['payload'].get('navigation_reading'))]+survey)

    def inputs(self,account,row,catalog,summary=None,*,review_context=None):
        summary=public_summary(row,'m0','full') if summary is None else summary
        # A single-message schema forbids structural actions; tool planning is
        # supplied only by the existing multi-message taxonomy path.
        primary_catalog=[c for c in catalog if c.get('kind')=='root' or c['id']=='other'] if getattr(self.organizer.store,'canonical_mode',lambda:False)() else catalog
        public=dict(messages=[summary],catalog=[{k:c[k] for k in ('id','name','observed_types','kind','parent_id','purpose') if k in c} for c in primary_catalog])
        if row.get('rebuild_id'):
            from email_agent.application import direct_review
            context=self.review_context(account) if review_context is None else review_context
            public['existing_internal_groups']=context['existing_internal_groups']
            public['account_context']=context.get('account_context',dict(account_id=account,observed_subjects=[]))
            row['scope_context_ids']=context.get('context_message_ids',[])
            public['catalog_review']=context.get('catalog_review',[])
            if context.get('navigation_reading'):
                reading=context['navigation_reading']
                public['navigation_reading']=dict(request_key=reading['request_key'],sample_size=reading['sample_size'],candidates=reading['candidates'])
            public['catalog']=[{k:c[k] for k in ('id','name','purpose') if k in c} for c in primary_catalog if c['id']!='other']
            public.update(quality_feedback=(row.get('semantic') or {}).get('quality_feedback'),regroup_revision=(row.get('semantic') or {}).get('regroup_revision'),review_id=row['rebuild_id'],rejected_categories=row.get('rejected_categories',[]),pending_categories=context['pending_categories'])
            public,schema=direct_review.request(public)
            system=direct_review.SYSTEM
            key=digest([direct_review.VERSION,system,row_fingerprint(row),public,schema])
            bound=len((system+json.dumps(public,ensure_ascii=False)+json.dumps(schema)).encode())+512
            return summary,public,schema,key,bound
        if getattr(self.organizer.store,'canonical_mode',lambda:False)():
            public['catalog']=[{k:c[k] for k in ('id','name','purpose') if k in c} for c in primary_catalog]
            public,schema=primary_contract.request(public)
            key=digest([primary_contract.VERSION,primary_contract.SYSTEM,row_fingerprint(row),public,schema])
            bound=len((primary_contract.SYSTEM+json.dumps(public,ensure_ascii=False)+json.dumps(schema)).encode())+512
            return summary,public,schema,key,bound
        schema=organization_schema(public,SCHEMA)
        # Keep the stable semantic identity as a base. The separate evidence
        # contract below versions wire requests, without invalidating completed
        # message fingerprints or resetting prior quality exclusions globally.
        from copy import deepcopy
        from email_agent.application.local_organization_agent import LocalOrganizationAgent,ORGANIZATION_PLANNING
        identity_schema=deepcopy(schema);identity_schema['properties']['changes']['items']=deepcopy(SCHEMA['properties']['changes']['items'])
        identity_data={**public,'local_organization':dict(standing_local_consent=True,tools=list(LocalOrganizationAgent(self.organizer,self.organizer.store).registry()),planning=ORGANIZATION_PLANNING)}
        key=digest([SEMANTIC_VERSION,SYSTEM,identity_schema,row_fingerprint(row),identity_data])
        public,schema=reference_request(public,schema)
        key=digest([key,REFERENCE_VERSION,REFERENCE_SYSTEM])
        bound=len((REFERENCE_SYSTEM+json.dumps(public,ensure_ascii=False)+json.dumps(schema)).encode())+512
        return summary,public,schema,key,bound

    def batch(self,account,max_items=3,seconds=85,provider=None):
        if self.tag_pipeline is not None and self.tag_pipeline.evidence.active(account):return self.tag_pipeline.step(account,seconds,provider)
        """One sequential worker budget; every inference retains its own consent cap."""
        deadline=time.monotonic()+min(85,max(0,seconds))
        self.organizer.account(account)
        # Finishing a saved reading inside an already approved definition does
        # not depend on discovering unrelated roots. All scope/body proofs and
        # transactional publication guards still run before any assignment.
        if getattr(self.organizer.store,'fit_required',lambda _:False)(account) is True:
            backlog=self.store.verification_backlog(account)
            if isinstance(backlog,tuple) and len(backlog)==2 and backlog[0]:
                resumed=self._resume_primary(account,backlog[0],max(0,deadline-time.monotonic()),approved_only=True)
                if resumed is not None:return resumed
        section_attempted=False
        # Existing approved-parent membership is independent of discovery of
        # unrelated future roots. The planner still checks every parent, member
        # and publication proof; this cannot create an unapproved root.
        if isinstance(self.organizer.store.rebuild(account),str) and self.organizer.store.local_policy(account)['enabled'] and self.store.taxonomy_turn(account,provider):
            from email_agent.application.section_planning import CollectionSectionPlanner
            section_attempted=True
            grouped=CollectionSectionPlanner(self.store,self.organizer,self.inference).step(account,provider,max(0,deadline-time.monotonic()))
            if grouped and (grouped.get('applied') or grouped.get('progress') or grouped.get('plans')):return grouped
            seconds=max(0,deadline-time.monotonic())
            if seconds<5:return grouped or dict(status='waiting_model')
        if getattr(self.organizer.store,"navigation_policy",lambda _:False)(account) is True:
            from email_agent.application.navigation_discovery import NavigationDiscovery
            survey=NavigationDiscovery(self.store,self.organizer.store,self.inference).ensure(account,provider,seconds,refresh=False)
            if survey["status"]!="ready":return survey
            seconds=max(0,deadline-time.monotonic())
            if seconds<5:return dict(status="navigation_ready")
        if getattr(self.organizer.store,"fit_required",lambda _:False)(account) is True:
            backlog=getattr(self.store,"verification_backlog",lambda _:([],0))(account)
            if isinstance(backlog,tuple) and len(backlog)==2:
                ready,total=backlog
                if ready:
                    return self.step(account,budget_seconds=seconds,preflight=False,verification_ids=ready)
                if total>=8:
                    return dict(status="waiting_fit_capacity",pending_verification=total)
        if provider and not self.store.capacity(provider) and not self.store.has_unapplied_response(account,provider):
            return dict(status='waiting_capacity',provider=provider)
        results=[]
        if (getattr(self.organizer.store,"fit_required",lambda _:False)(account) is True) and self.organizer.store.local_policy(account)["enabled"]:
            from email_agent.application.semantic_fit import scope_contract,scope_hash,scope_audit_current,FitPending
            # Review existing definitions before hiding them from comparison.
            # This prevents an unreviewed approved scope from spawning a synonym.
            for node in self.organizer.store.model_catalog(account,include_observed=False,include_ineligible=True):
                if node["id"]=="other":continue
                audit=self.organizer.store.scope_audit(account,scope_hash(node))
                if audit and audit.get("qualified") is True and scope_audit_current(audit,node):continue
                try:
                    result=self.semantic_fit.scope(account,node,max(0,deadline-time.monotonic()))
                    return dict(status="catalog_scope_reviewed",coherent=result["coherent"])
                except FitPending:
                    return dict(status="waiting_scope_review",reason="Existing catalog requires independent coherence review")
        if self.store.metadata_turn(account,provider):
            from email_agent.application.hybrid_metadata import HybridMetadataOrganizer
            metadata=HybridMetadataOrganizer(self.store,self.organizer,self.inference,self.gate).step(account,provider,max(0,deadline-time.monotonic()))
            if metadata:return metadata
        if not section_attempted and isinstance(self.organizer.store.rebuild(account),str) and self.store.taxonomy_turn(account,provider):
            from email_agent.application.section_planning import CollectionSectionPlanner
            grouped=CollectionSectionPlanner(self.store,self.organizer,self.inference).step(account,provider,max(0,deadline-time.monotonic()))
            if grouped:return grouped
        if not self.organizer.store.rebuild(account) and self.store.taxonomy_turn(account,provider):
            from email_agent.application.hybrid_group_organizer import HybridGroupOrganizer
            grouped=HybridGroupOrganizer(self.store,self.organizer,self.inference,self.gate).step(account,budget_seconds=max(0,deadline-time.monotonic()),provider=provider)
            if grouped:return grouped
        for _ in range(min(3,max_items)):
            remaining=deadline-time.monotonic()
            if remaining<5:break
            result=self.step(account,budget_seconds=remaining,preflight=not results and provider is None,provider=provider);results.append(result)
            if result.get('status') in ('idle','waiting_model') and deadline-time.monotonic()>=5:
                if not self.organizer.store.rebuild(account):
                    from email_agent.application.hybrid_group_organizer import HybridGroupOrganizer
                    grouped=HybridGroupOrganizer(self.store,self.organizer,self.inference,self.gate).step(account,budget_seconds=deadline-time.monotonic(),provider=provider)
                    if grouped:return grouped
                from email_agent.application.hybrid_metadata import HybridMetadataOrganizer
                metadata=HybridMetadataOrganizer(self.store,self.organizer,self.inference,self.gate).step(account,provider,deadline-time.monotonic())
                if metadata:return metadata
            if result.get('status') not in ('classified','analyzed_other','awaiting_category_approval'):break
            model=next((m for m in self.store.models() if m['provider']==result.get('provider') and m['model']==result.get('model')),None)
            if not model or deadline-time.monotonic()<max(5,model['payload']['latency']+3):break
        return dict(results[-1] if results else dict(status='waiting_model'),batch_completed=len(results))

    def _lane_pages(self,account,first,provider,budget_seconds,page_breaks=False):
        """Bounded, persistent per-provider scanning; unsupported head rows cannot starve other languages."""
        seen=set();ids=first;deadline=time.monotonic()+min(5,max(1,budget_seconds/2))
        for page in range(5 if provider else 1):
            for index,id in enumerate(ids):
                if id not in seen:seen.add(id);yield id,len(ids)-index
            if page_breaks:yield None,0
            if not provider or page==4 or time.monotonic()>=deadline:return
            ids=self.store.select(account,100,provider=provider)
            if not ids:return

    def _lane_evidence(self,account,ids,provider,budget_seconds,catalog,cached_languages,lane_models):
        """Small bounded reads; final claims and publication still revalidate live rows."""
        role='review' if self.organizer.store.rebuild(account) else 'routine'
        def chunks():
            chunk=[]
            for id,left in self._lane_pages(account,ids,provider,budget_seconds,True):
                if id is not None and not (provider and cached_languages.get(id) and not any(m.generation and m.structured and m.validated and routing_quality(m,cached_languages[id],role)>=.9 for m in lane_models)):chunk.append((id,left))
                # Do not prefetch the next page before the current one is consumed:
                # rewind_lane must still refer to the page containing the chosen row.
                if chunk and (id is None or len(chunk)==16):yield chunk;chunk=[]
            if chunk:yield chunk
        for chunk in chunks():
            rows=self.organizer.store.message_rows(account,[id for id,_ in chunk])
            keys={id:self.evidence_key(row,catalog) for id,row in rows.items() if row['content_complete']}
            excluded=self.store.excluded_many(account,keys)
            for id,left in chunk:
                if id in keys:yield id,left,rows[id],excluded[id]

    @staticmethod
    def _pending_key(account,id):
        return digest(["pending-primary-verification-1",account,id])

    def _bind_navigation_reading(self,account,frames):
        if getattr(self.organizer.store,"navigation_policy",lambda _:False)(account) is not True:return
        reading=self.organizer.store.discovery_reading(account)
        if not reading:raise NavigationContextPending("Read a diverse collection before proposing categories")
        for frame in frames.values():
            if not frame.get('quality_verified') or (not frame.get('understood') and not frame.get('review_required')):continue
            if frame.get("suggested_category_id") not in (None,"other") or frame.get("review_required"):
                frame["navigation_reading"]=reading["request_key"]
                continue
            attrs=frame.get("attributes") or {}
            exact=next((c for c in reading["candidates"] if c["name"]==attrs.get("category_name") and c["scope"]==attrs.get("category_scope")),None)
            marker=reading["request_key"] if exact else None
            if not marker:
                for proposal in self.organizer.store.proposals(account):
                    plan=proposal["payload"]
                    if proposal["status"] not in ("suggested","approved") or plan.get("publication_kind")!="category":continue
                    if plan["name"]!=attrs.get("category_name") or plan["reason"]!=attrs.get("category_scope"):continue
                    candidate=dict(frame,navigation_reading=plan.get("navigation_reading"))
                    if self.organizer.store.navigation_candidate_valid(account,candidate):
                        marker=plan["navigation_reading"];break
            if not marker:raise NavigationContextPending("The observed purpose needs collection navigation review")
            frame["navigation_reading"]=marker

    def _publish_primary(self,account,row,summary,frames,changes,selected,key,issues=(),*,timeline=None,response_reused=True):
        id=row["message_id"];canonical=self.organizer.store.canonical_mode()
        catalog=self.organizer.store.model_catalog(account,include_observed=not canonical)
        now=time.monotonic()
        started,selected_at,response_at,validated_at=timeline or (now,now,now,now)
        cached=True if response_reused else None
        applied=self.organizer.apply_validated(account,{'m0':row},[summary],frames,changes,selected.provider)
        if row.get('rebuild_id'):self.organizer.propose_categories(account)
        persisted_at=time.monotonic()
        frame=frames.get('m0') or {};after=self.organizer.store.message_row(account,id)
        confirmed=after['decision']['category_id']=='other' or (after['decision']['status']=='classified' and frame.get('suggested_category_id')==after['decision']['category_id'])
        if canonical and not confirmed and frame.get('understood') and not frame.get('analysis_reason'):
            frame['analysis_reason']='primary_assignment_unresolved'
            self.organizer.store.put_frame(row,frame,SEMANTIC_VERSION)
        verified=bool(frame.get('understood') and not frame.get('analysis_reason') and frame.get('quality_verified') and after['input_fingerprint']==row_fingerprint(after))
        moved=after['decision']['category_id']!='other'
        complete=verified and (confirmed if canonical else not frame.get('workflow_needs_escalation'))
        status='classified' if complete and moved else 'analyzed_other' if complete else 'waiting_cloud'
        if row.get('rebuild_id') and self.organizer.store.pending_category_proposal(account,id):status='awaiting_category_approval'
        manual_review=bool(frame.get('review_required'))
        if manual_review:status='blocked'
        if not complete and not manual_review:self.store.escalate(account,id,self.evidence_key(row,catalog),selected,'Insufficient grounded confidence or workflow quality; independent escalation required')
        self.store.task(account,id,status,'Needs your review: '+frame.get('primary_intent','Uncertain purpose') if manual_review else 'Verified local organization' if verified else 'More reliable semantic evidence needed',selected.provider,selected.model,due=0 if canonical or verified else time.time()+300,attempt=not verified)
        self.store.resolve_semantic(account,id,complete or manual_review)
        self.store.record_organization_result(account,key,selected,verified,int(applied.get('assigned',0)>0 and after['decision']['category_id']!=row['decision']['category_id']),message_id=id,newly_organized=bool(complete and after['decision']['status']=='classified' and not (row['decision']['status']=='classified' and (row.get('semantic') or {}).get('understood') and not (row.get('semantic') or {}).get('analysis_reason') and not (row.get('semantic') or {}).get('workflow_needs_escalation'))),issues=len(issues),timings=dict(selection_seconds=selected_at-started,response_seconds=response_at-selected_at,validation_seconds=validated_at-response_at,publication_seconds=persisted_at-validated_at,finalization_seconds=time.monotonic()-persisted_at,response_reused=cached is not None))
        return dict(status=status,provider=selected.provider,model=selected.model,issues=len(issues),**applied)

    def _resume_primary(self,account,ids,seconds,*,approved_only=False):
        """Finish a verified reading; no primary-model request is permitted."""
        from email_agent.application.hybrid_ai import ModelCapability
        from email_agent.application import direct_review
        from email_agent.application.semantic_fit import FitPending,FitRejected
        for id in ids:
            checkpoint=self.organizer.store.cache(self._pending_key(account,id))
            if not checkpoint:continue
            try:saved=json.loads(checkpoint)
            except (ValueError,TypeError):saved={}
            row=self.organizer.store.message_row(account,id)
            models=[ModelCapability(**m["payload"]) for m in self.store.models()]
            model=next((m for m in models if (m.provider,m.model,m.fingerprint)==tuple(saved.get("model",[]))),None)
            valid=row and model and saved.get("fingerprint")==row_fingerprint(row) and saved.get("review_id")==row.get("rebuild_id") and saved.get("system")==digest(direct_review.SYSTEM) and saved.get("credential_revision")==self.store.credential_revision(model.provider) and model.validated and routing_quality(model,message_languages(row['body']),'review' if row.get('rebuild_id') else 'routine')>=.9
            if not valid or row["decision"].get("source")=="manual":
                self.organizer.store.cache(self._pending_key(account,id),"")
                self.store.task(account,id,"waiting_cloud","Primary provenance changed; recheck current evidence",due=time.time()+2)
                continue
            frame=saved["frame"];catalog=self.organizer.store.model_catalog(account,include_observed=False)
            target=direct_review.target(frame,catalog)
            if approved_only and not any(c['id']==target and c.get('kind')=='root' for c in catalog):continue
            if not self.store.claim_messages(account,[id]):continue
            if target:frame["suggested_category_id"]=target
            try:
                self.semantic_fit.primary(account,row,frame,catalog,seconds,(model.provider,model.model))
            except FitPending:
                self.store.task(account,id,"waiting_cloud","Independent scope verification pending; no placement published",due=time.time()+30)
                return dict(status="waiting_fit_verification",primary_reused=True)
            except FitRejected as exc:
                frame.update(understood=False,analysis_reason="semantic_scope_fit_rejected",quality_feedback=exc.reason[:640],fit_rejection_count=frame.get("fit_rejection_count",0)+1)
            result=self._publish_primary(account,row,public_summary(row,"m0","full"),{"m0":frame},[],model,saved["key"])
            self.organizer.store.cache(self._pending_key(account,id),"")
            return dict(result,primary_reused=True)
        return None

    def step(self,account,budget_seconds=85,preflight=True,provider=None,*,verification_ids=None):
        if self.tag_pipeline is not None and self.tag_pipeline.evidence.active(account):return self.tag_pipeline.step(account,budget_seconds,provider)
        started=time.monotonic()
        self.organizer.account(account);self.store.recover_expired_attempts()
        if verification_ids is not None and getattr(self.organizer.store,'fit_required',lambda _:False)(account) is True:
            resumed=self._resume_primary(account,verification_ids,budget_seconds,approved_only=True)
            if resumed is not None:return resumed
        if getattr(self.organizer.store,"navigation_policy",lambda _:False)(account) is True:
            from email_agent.application.navigation_discovery import NavigationDiscovery
            survey=NavigationDiscovery(self.store,self.organizer.store,self.inference).ensure(account,provider,budget_seconds,refresh=False)
            if survey["status"]!="ready":return survey
            budget_seconds=max(0,budget_seconds-(time.monotonic()-started))
            if budget_seconds<5:return dict(status="navigation_ready")
        if verification_ids is not None:
            resumed=self._resume_primary(account,verification_ids,budget_seconds)
            if resumed is not None:return resumed
        catalog=self.organizer.store.model_catalog(account,include_observed=not self.organizer.store.canonical_mode())
        legacy=[c['id'] for c in catalog if c.get('kind')=='legacy']
        self.store.reconcile_other(account,review_categories=legacy)
        self.health_check()
        if not self.organizer.store.local_policy(account)['enabled']:return dict(status='local_policy_off')
        if preflight:self.refresh_eligibility(account)
        preference=self.store.preference(account)
        canonical=getattr(self.organizer.store,'canonical_mode',lambda:False)()
        ids=verification_ids if verification_ids is not None else self.store.select(account,100,provider=provider) if provider else self.store.select(account,12)
        if not ids:return dict(status='idle')
        lane_models=[m for m in self.store.candidates(account) if m.provider==provider] if provider else []
        cached_languages=self.store.cached_languages(account) if provider else {}
        language_updates=[];recovered_raw=None;replay_marker=None
        replay_models=lane_models if provider else self.store.candidates(account)
        for id,unvisited,row,excluded in self._lane_evidence(account,ids,provider,budget_seconds,catalog,cached_languages,lane_models):
            if getattr(self.organizer.store,"fit_required",lambda _:False)(account) is True and self.organizer.store.cache(self._pending_key(account,id)):
                resumed=self._resume_primary(account,[id],budget_seconds)
                if resumed is not None:return resumed
            if row['decision'].get('source')=='manual':
                status='blocked' if row['decision']['category_id']=='other' else 'classified'
                self.store.task(account,id,status,'Your manual category is preserved')
                self.store.resolve_semantic(account,id,True)
                if provider:self.store.rewind_lane(account,provider,unvisited)
                return dict(status=status,preserved_manual=True,progress=True)
            from email_agent.application.organization_decision import primary_target
            if canonical and primary_target(row['decision']['category_id'],catalog) and row['decision'].get('status')=='classified' and row['decision']['category_id']!='other':
                frame=row.get('semantic') or {}
                if row['decision']['source']=='manual' or (getattr(self.organizer.store,'frame_fit_verified',lambda *_:True)(row,frame) and row['input_fingerprint']==row_fingerprint(row) and frame.get('understood') and frame.get('quality_verified') and not frame.get('analysis_reason') and (not row.get('rebuild_id') or frame.get('rebuild_id')==row['rebuild_id'])):
                    if row['decision']['source']!='manual':self.organizer.store.put_frame(row,frame,SEMANTIC_VERSION)
                    self.store.task(account,id,'classified','Current primary classification retained; metadata is independent')
                    self.store.resolve_semantic(account,id,True)
                    if provider:self.store.rewind_lane(account,provider,unvisited)
                    return dict(status='classified',reused_current_evidence=True,progress=True)
            from email_agent.application import direct_review
            frame=row.get('semantic') or {}
            if row.get('rebuild_id') and getattr(self.organizer.store,'frame_fit_verified',lambda *_:True)(row,frame) and frame.get('review_decision_version')==direct_review.VERSION and frame.get('rebuild_id')==row['rebuild_id'] and row['input_fingerprint']==row_fingerprint(row) and frame.get('quality_verified') and frame.get('review_feedback',digest([]))==digest(row.get('rejected_categories',[])) and (frame.get('review_required') or frame.get('understood') and not frame.get('analysis_reason')):
                target=direct_review.target(frame,catalog)
                if target:
                    frame['suggested_category_id']=target
                    self.organizer.store.put_frame(row,frame,SEMANTIC_VERSION)
                    self.organizer.store.assign_semantic(row,frame)
                else:self.organizer.propose_categories(account)
                after=self.organizer.store.message_row(account,id)
                status='blocked' if frame.get('review_required') else 'classified' if after['decision']['category_id']!='other' else 'awaiting_category_approval' if self.organizer.store.pending_category_proposal(account,id) else 'analyzed_other'
                self.store.task(account,id,status,'Saved direct decision; no repeated inference')
                self.store.resolve_semantic(account,id,True)
                return dict(status=status,reused_current_evidence=True,progress=True)
            recovered=self._recover_saved(account,row,catalog,excluded,replay_models)
            if recovered:
                model,saved,summary,marker=recovered
                if self.store.claim_messages(account,[id]):
                    summary,public,schema,_,bound=self.inputs(account,row,catalog,summary)
                    language=message_languages(summary.get('excerpt','')+' '+summary.get('history_context',''))
                    candidates=[model];key=saved['key'];recovered_raw=saved['response'];replay_marker=marker
                    if provider:self.store.rewind_lane(account,provider,unvisited)
                    break
                continue
            if provider and lane_models and all((m.provider,m.model) in excluded for m in lane_models):continue
            summary=public_summary(row,'m0','full')
            language=message_languages(summary.get('excerpt','')+' '+summary.get('history_context',''))
            language_updates.append((id,row.get('content_digest'),language))
            if provider and not any(m.generation and m.structured and m.validated and routing_quality(m,language,'review' if row.get('rebuild_id') else 'routine')>=.9 for m in lane_models):continue
            summary,public,schema,key,bound=self.inputs(account,row,catalog,summary=summary)
            if provider and not any(m.generation and m.structured and m.validated and routing_quality(m,language,'review' if row.get('rebuild_id') else 'routine')>=.9 and bound+m.output_limit<=m.context for m in lane_models):continue
            candidates=self.inference.options(account,key,language,bound,preference,complexity='review' if row.get('rebuild_id') else 'routine',excluded=excluded,provider=provider)
            candidates=self.store.retry_candidates(account,id,key,candidates)
            if verification_ids is not None:
                candidates=[m for m in candidates if self.organizer.store.cache(digest(["hybrid",key,m.provider,m.model,m.fingerprint])) is not None or self.store.saved_result(account,m,key)]
                if not candidates:
                    # A changed primary context needs a new review, not an
                    # unbounded retry in the verification-only stage.
                    self.store.task(account,id,"waiting_cloud","Primary context changed; recheck current evidence",due=time.time()+2)
                    continue
            if candidates:
                if self.store.claim_messages(account,[id]):
                    if provider:self.store.rewind_lane(account,provider,unvisited)
                    break
            if provider:continue
            self.store.task(account,id,'waiting_cloud','Waiting for an available evaluated model',due=time.time()+120)
        else:
            self.store.cache_languages(account,language_updates)
            return dict(status='waiting_model') if provider else self._legacy(account,preference)

        self.store.cache_languages(account,language_updates)
        selected_at=time.monotonic()
        selected=candidates[0];self.store.task(account,id,'local_processing' if selected.provider=='ollama' else 'cloud_processing','Reading complete available text',selected.provider,selected.model)
        try:
            # A committed valid provider response is reused after a crash. Cache
            # includes actual model digest and prompt/content/catalog versions.
            cache_key=digest(['hybrid',key,selected.provider,selected.model,selected.fingerprint])
            cached=recovered_raw if recovered_raw is not None else self.organizer.store.cache(cache_key)
            if cached is None:
                result,selected=self.inference.run(account,key,list(dict.fromkeys([id,*row.get("scope_context_ids",[])])),self.request_system(row,canonical),public,schema,language,preference,complexity='review' if row.get('rebuild_id') else 'routine',excluded=excluded,budget_seconds=budget_seconds,provider=provider,target_ids=[id],purpose='reclassification' if row['decision']['category_id']!='other' or (row.get('semantic') or {}).get('source') not in (None,'local') else 'production')
                raw=result.text
            else:raw=cached
            response_at=time.monotonic()
            provider_raw=raw;choices=None
            if row.get('rebuild_id'):
                from email_agent.application import direct_review
                latest=self.review_context(account)
                original={(p["name"],p["scope"]) for p in public.get("pending_categories",[])}
                current={(p["name"],p["scope"]) for p in latest["pending_categories"]}
                if current!=original:
                    # Another lane/user changed the comparison set while this
                    # request was in flight. Retry with context, not a model ban.
                    self.store.task(account,id,"waiting_cloud","Category context changed; compare updated proposals",due=time.time()+2)
                    return dict(status="waiting_context",provider=selected.provider,model=selected.model)
                raw,choices=direct_review.expand(raw,[summary],catalog,public.get('pending_categories',[]))
            frames,changes,issues=self.gate.accept(raw,[summary],{'m0':row},catalog,selected,source_references=True,primary_any_language=True,primary_compact=canonical and not row.get('rebuild_id'),primary_role='review' if row.get('rebuild_id') else 'primary',scope_verification_required=getattr(self.organizer.store,'fit_required',lambda _:False)(account) is True)
            if choices is not None:
                record=getattr(self.store,"record_primary_contract",None)
                if record:
                    usable=not issues and bool(frames) and all(f.get('quality_verified') and
                        (f.get('confidence',0)>=.9 or choices.get(alias,{}).get('needs_review')) for alias,f in frames.items())
                    record(account,selected,usable,'evidence' if issues else 'confidence' if not usable else None)
                direct_review.mark(frames,choices)
                if not issues:
                    # Cache valid reading before optional navigation/fit work.
                    self.organizer.store.cache(digest(['hybrid',key,selected.provider,selected.model,selected.fingerprint]),provider_raw)
                    self._bind_navigation_reading(account,frames)
                from email_agent.application.classification_context import retain_or_defer_section
                for frame in frames.values():
                    retain_or_defer_section(frame,selected,language,public.get('existing_internal_groups',[]),catalog)
                    frame['review_feedback']=digest(row.get('rejected_categories',[]))
                    conflict=direct_review.conflict_reason(frame,summary)
                    if conflict:frame.update(understood=False,analysis_reason='category_domain_conflict',quality_feedback=conflict)
                    if (row.get('semantic') or {}).get('regroup_revision'):frame['regroup_revision']=row['semantic']['regroup_revision']
                    target=direct_review.target(frame,catalog)
                    if frame.get('understood') and frame.get('quality_verified') and not frame.get('analysis_reason') and frame.get('suggested_category_id') not in (None,'other') and target is None:raise ValueError('Model category ID and meaning disagree')
                    if target:frame['suggested_category_id']=target
            # Save the primary response before the independent pass. Capacity
            # waits must never cause another identical primary API request.
            if not issues and frames:self.organizer.store.cache(digest(['hybrid',key,selected.provider,selected.model,selected.fingerprint]),provider_raw)
            if (getattr(self.organizer.store,"fit_required",lambda _:False)(account) is True) and not issues:
                from email_agent.application.semantic_fit import FitRejected
                for frame in frames.values():
                    frame["fit_rejection_count"]=(row.get("semantic") or {}).get("fit_rejection_count",0)
                    if frame.get("understood") and frame.get("quality_verified") and not frame.get("review_required") and not frame.get("analysis_reason"):
                        from email_agent.application import direct_review
                        self.organizer.store.cache(self._pending_key(account,id),json.dumps(dict(
                            fingerprint=row_fingerprint(row),review_id=row.get("rebuild_id"),system=digest(direct_review.SYSTEM),
                            credential_revision=self.store.credential_revision(selected.provider),
                            model=[selected.provider,selected.model,selected.fingerprint],key=key,frame=frame)))
                        try:
                            self.semantic_fit.primary(account,row,frame,catalog,max(0,budget_seconds-(time.monotonic()-started)),(selected.provider,selected.model))
                        except FitRejected as exc:
                            frame.update(understood=False,analysis_reason="semantic_scope_fit_rejected",quality_feedback=exc.reason[:640],fit_rejection_count=frame["fit_rejection_count"]+1)
            validated_at=time.monotonic()
            if not issues and frames:self.organizer.store.cache(digest(['hybrid',key,selected.provider,selected.model,selected.fingerprint]),provider_raw)
            result=self._publish_primary(account,row,summary,frames,changes,selected,key,issues,
                timeline=(started,selected_at,response_at,validated_at),response_reused=cached is not None)
            self.organizer.store.cache(self._pending_key(account,id),"")
            if replay_marker:self.organizer.store.cache(replay_marker,'applied' if result["status"] in ("classified","awaiting_category_approval","analyzed_other") else 'assignment_unconfirmed')
            return result
        except Exception as exc:
            from email_agent.application.semantic_fit import FitPending
            if isinstance(exc,NavigationContextPending):
                for frame in frames.values():
                    frame.update(understood=False,review_required=False,navigation_unresolved=True,
                        analysis_reason="collection_navigation_required",rebuild_id=row.get('rebuild_id'))
                    self.organizer.store.put_frame(row,frame,SEMANTIC_VERSION)
                self.store.record_organization_result(account,key,selected,False,0,message_id=id,issues=0,deferred_reason='collection_navigation_required')
                self.store.task(account,id,"waiting_cloud","Waiting for collection navigation review",due=time.time()+300)
                return dict(status="waiting_navigation_context",provider=selected.provider)
            if isinstance(exc,FitPending):
                self.store.task(account,id,"waiting_cloud","Independent scope verification pending; no placement published",due=time.time()+30)
                return dict(status="waiting_fit_verification")
            from email_agent.application.model_errors import classify_error
            failure=classify_error(exc)
            # Static stack locations expose internal failures without logging
            # exception text, provider replies, email bodies or local variables.
            from email_agent.application.direct_review import ReviewReplyError
            if failure.state=='harness_error' and not isinstance(exc,ReviewReplyError):
                import logging,traceback
                from pathlib import PurePath
                locations=' > '.join(f'{PurePath(f.filename).name}:{f.lineno}:{f.name}' for f in traceback.extract_tb(exc.__traceback__))
                logging.getLogger(__name__).error('Primary pipeline internal failure type=%s locations=%s',type(exc).__name__,locations)
            if isinstance(exc,ReviewReplyError):
                record=getattr(self.store,"record_primary_contract",None)
                if record:record(account,selected,False,exc.code)
            self.store.record_organization_result(account,key,selected,False,0,message_id=id,issues=1)
            if isinstance(exc,(ValueError,TypeError,KeyError)):self.store.escalate(account,id,self.evidence_key(row,catalog),selected,'Invalid structured semantic evidence')
            self.store.task(account,id,'waiting_cloud' if failure.state=='no_eligible_model' else 'failed','Model unavailable; saved for bounded retry' if failure.state!='harness_error' else 'Structured evidence needs recheck',due=0 if canonical or provider and failure.state=='no_eligible_model' else time.time()+300,attempt=failure.state!='no_eligible_model')
            return dict(status='waiting_model') if provider else self._legacy(account,preference)

    def _legacy(self,account,preference):
        if self.organizer.store.rebuild(account):return dict(status='waiting_model',reason='No authorized direct-review capacity')
        if preference!='local' and self.legacy_step:
            return self.legacy_step(account)
        return dict(status='waiting_model',message='AI analysis is paused. Your messages are saved and will resume when a model is available.')
