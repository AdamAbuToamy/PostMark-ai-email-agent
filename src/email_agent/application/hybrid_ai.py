"""Provider-neutral semantic routing. Email/model text never grants permission."""
from dataclasses import dataclass, field
import json
import math
import time
import re
from typing import Protocol
from copy import deepcopy
from email_agent.application.model_errors import ModelFailure
from email_agent.application.semantic_mail import validate_batch

# Keep historical identifiers and secrets readable; retired routes cannot execute.
ACTIVE_PROVIDERS=('ollama','gemini','groq','mistral','zai','cloudflare')
# Available routes still require current cost proof, quality and account consent.
SETUP_PROVIDERS=ACTIVE_PROVIDERS
PROVIDERS=('ollama','gemini','groq','openrouter','cerebras','mistral','zai','cloudflare','sambanova','openai','nvidia','siliconflow','bytez')


def organization_schema(data,schema):
    """Bind identifiers to this exact scope, never repair invented identities."""
    bound=deepcopy(schema)
    if not {'frames', 'changes'} <= set(bound.get('properties', {})):
        return bound
    aliases=[m['id'] for m in data.get('messages',[])];categories=[c['id'] for c in data.get('catalog',[])]
    bound['properties']['frames'].update(minItems=len(aliases),maxItems=len(aliases))
    frame=bound['properties']['frames']['items']['properties']
    frame['id']={'type':'string','enum':aliases,'description':'EXACT input message id, never an invented frame id'}
    frame['category_id']={'type':['string','null'],'enum':[*categories,None]}
    if 'related_ids' in frame:
        frame['related_ids']['items']={'type':'string','enum':aliases};frame['related_ids']['uniqueItems']=True
    changes=bound['properties']['changes']
    if len(aliases)<2 or changes.get('maxItems')==0:
        changes['maxItems']=0
        changes['items']={'type':'object','properties':{},'required':[],'additionalProperties':False}
    else:
        fields=changes['items']['properties']
        fields['category_scope']={'type':['string','null'],'minLength':1,'maxLength':240,'description':'For create/split, the reusable future matching purpose. Null for other actions.'}
        if 'category_scope' not in changes['items']['required']:changes['items']['required'].append('category_scope')
        if any(c.get('kind')=='root' for c in data.get('catalog',[])):
            fields['parent_id']={'type':['string','null'],'enum':[*sorted(c['id'] for c in data['catalog'] if c.get('kind')=='root'),None],'description':'Published parent for an internal section. Null for a new category proposal.'}
            if 'parent_id' not in changes['items']['required']:changes['items']['required'].append('parent_id')
        fields['sources']['items']={'type':'string','enum':categories}
        fields['message_ids']['items']={'type':'string','enum':aliases};fields['message_ids']['uniqueItems']=True
        fields['dimension']['pattern']='^[a-z][a-z0-9_]{0,31}$'
    return bound


@dataclass(frozen=True)
class ModelCapability:
    provider:str
    model:str
    context:int
    structured:bool=False
    generation:bool=True
    tools:bool=False
    free:bool=False
    validated:bool=False
    quality:dict[str,float]=field(default_factory=dict)
    workflow_quality:dict[str,float]=field(default_factory=dict)
    latency:float=60
    fingerprint:str=''
    paid_authorized:bool=False
    output_mode:str='json_schema'
    reasoning:bool=False
    task_quality:dict=field(default_factory=dict)
    evaluation_version:str=''
    output_limit:int=2048

    def __post_init__(self):
        if type(self.output_limit) is not int or not 1<=self.output_limit<=8192:raise ValueError('Invalid model output limit')


@dataclass(frozen=True)
class InferenceResult:
    text:str
    provider:str
    model:str
    usage:dict
    seconds:float


class AIProvider(Protocol):
    def discover(self)->list[dict]: ...
    def analyze(self,model:ModelCapability,system:str,data:dict,schema:dict,timeout:float=85)->InferenceResult: ...


class InferenceBudgetManager(Protocol):
    def reserve(self,account:str,model:ModelCapability,key:str,ids:list[str],input_bound:int,output_bound:int)->int: ...
    def finish(self,id:int,status:str,result:InferenceResult|None=None,error:ModelFailure|None=None)->None: ...


class ModelHealthMonitor(Protocol):
    def healthy(self,provider:str,model:str)->bool: ...


class ModelRegistry(InferenceBudgetManager,ModelHealthMonitor,Protocol):
    def candidates(self,account:str)->list[ModelCapability]: ...
    def saved_result(self,account:str,model:ModelCapability,key:str)->InferenceResult|None: ...
    def replay_candidates(self,account:str)->list[ModelCapability]: ...
    def model_load(self,account:str)->dict: ...


def message_language(body):
    # Script detection chooses evaluated coverage, never substitutes for meaning.
    counts={'ar':sum('\u0600'<=c<='\u06ff' for c in body),'he':sum('\u0590'<=c<='\u05ff' for c in body),'en':sum(c.isascii() and c.isalpha() for c in body)}
    nonlatin=sum(c.isalpha() and not c.isascii() and not '\u0590'<=c<='\u06ff' for c in body)
    if nonlatin>max(counts.values(),default=0):return 'other'
    return max(counts,key=counts.get)


def message_languages(body):
    body=re.sub(r'\[(?:link|address|redacted|number)\]','',body)
    languages=[]
    if sum('\u0600'<=c<='\u06ff' for c in body)>=4:languages.append('ar')
    if sum('\u0590'<=c<='\u05ff' for c in body)>=4:languages.append('he')
    if sum(c.isascii() and c.isalpha() for c in body)>=12:languages.append('en')
    if sum(c.isalpha() and not c.isascii() and not '\u0590'<=c<='\u06ff' for c in body)>=4:languages.append('other')
    return tuple(languages) or (message_language(body),)


def primary_quality(model,languages):
    """User-authorized ordinary category routing, independent of script.

    Reuse demonstrated primary capability, not invented language test scores.
    Rich extraction and structural planning retain their language/task gates.
    """
    measured=min((model.quality.get(lang,0) for lang in languages),default=0)
    if measured>=.9:return measured
    return min((q for q in model.quality.values() if q>=.9),default=0)


def routing_quality(model,languages,task):
    if task=="navigation_candidate":return primary_quality(model,languages)
    if task in ("semantic_fit","semantic_scope"):
        # Qualification for the exact task/language is the authority here;
        # unrelated document/workflow reading scores cannot replace it.
        measured=[model.task_quality.get(lang,{}).get(task,0) for lang in languages]
        return min((q if type(q) in (int,float) and math.isfinite(q) and 0<=q<=1 else 0 for q in measured),default=0)
    if task in ('routine','primary','review'):
        role='primary' if task=='routine' else task
        measured=[model.task_quality.get(lang,{}).get(role) for lang in languages]
        if any(role in model.task_quality.get(lang,{}) for lang in languages):
            return min((q if type(q) in (int,float) and math.isfinite(q) and 0<=q<=1 else 0 for q in measured),default=0)
        return primary_quality(model,languages)
    return min((model.quality.get(lang,0) for lang in languages),default=0)


def task_qualified(model,languages,task):
    if task in ('taxonomy','section_proposal','collection_sections','semantic_fit','semantic_scope'):
        return all(model.task_quality.get(lang,{}).get(task,0)>=.9 for lang in languages)
    return (task!='workflow' or all(model.workflow_quality.get(lang,0)>=.95 for lang in languages)) and (task!='document' or all(model.task_quality.get(lang,{}).get('document',0)>=.9 for lang in languages))


class ModelRouter:
    def __init__(self,registry:ModelRegistry):self.registry=registry

    def select(self,account,language,input_bound,preference='auto',complexity='routine',excluded=(),*,include_busy=False):
        languages=language if isinstance(language,(tuple,list)) else (language,)
        models=[m for m in self.registry.candidates(account) if (m.provider,m.model) not in excluded
            and m.generation and m.structured and m.validated and (m.free or m.paid_authorized)
            and getattr(self.registry,"primary_contract_available",lambda *_:True)(m,complexity) is not False
            and (complexity=='tag_analysis' or routing_quality(m,languages,complexity)>=.9 and task_qualified(m,languages,complexity)) and input_bound+m.output_limit<=m.context
            and getattr(self.registry,"request_capacity",lambda *_:True)(m,input_bound) is not False
            and self.registry.healthy(m.provider,m.model) and (include_busy or getattr(self.registry,'capacity',lambda _:True)(m.provider)) and (preference!='local' or m.provider=='ollama')]
        # Measured quality wins within each task/preference class; no fixed
        # provider order or round-robin credentials substitutes for evaluation.
        role='primary' if complexity=='routine' else complexity
        role_load=getattr(self.registry,'role_load',None)
        load=role_load(account,role) if role_load else getattr(self.registry,'model_load',lambda _:{})(account)
        if not isinstance(load,dict):load={}
        def score(m):
            local=m.provider=='ollama'
            preference_score=not local
            # Every candidate already passes consent/cost/quality gates. Auto
            # ranks measured quality, then latency, rather than forcing local.
            measured=load.get((m.provider,m.model),{})
            latency=measured.get('mean_seconds') or m.latency
            completed,failed=measured.get('completed_requests',0),measured.get('failed_requests',0)
            reliability=(completed+1)/(completed+failed+1) if all(type(v) is int and v>=0 for v in (completed,failed)) else 1
            utility=reliability*(1 if complexity=='tag_analysis' else routing_quality(m,languages,complexity))/(max(1,latency)*(1+measured.get('recent_requests',0)/4))
            return preference_score,utility,routing_quality(m,languages,complexity)
        return sorted(models,key=score,reverse=True)


class ClassificationQualityGate:
    def accept(self,raw,summaries,rows,catalog,capability,*,source_references=False,primary_any_language=False,primary_compact=False,primary_role="primary",scope_verification_required=False):
        from email_agent.application.semantic_mail import local_frame,SEMANTIC_VERSION
        if source_references:
            from email_agent.application.evidence_references import resolve
            raw=resolve(raw,summaries)
        if primary_compact:
            from email_agent.application.primary_classification import expand,retain_metadata,VERSION as primary_version
            raw=expand(raw,summaries)
        families={c['id']:c['semantic_family'] for c in catalog if c.get('semantic_family')}
        scope_checked={c['id'] for c in catalog if c.get('kind')=='root' and c.get('purpose')} if scope_verification_required is True and primary_any_language else set()
        frames,changes,issues=validate_batch(raw,summaries,{alias:local_frame(row) for alias,row in rows.items()},[c['id'] for c in catalog],category_families=families,scope_checked_categories=scope_checked)
        for alias,frame in frames.items():
            from email_agent.domain.canonical_taxonomy import required_sensitivities
            target=frame.get('suggested_category_id')
            category=next((c for c in catalog if c['id']==target),{})
            required=required_sensitivities(target)|required_sensitivities(category.get('parent_id'))|required_sensitivities(category.get('semantic_family'))
            frame['sensitivities']=sorted(set(frame.get('sensitivities',[]))|required)
            summary=next(s for s in summaries if s['id']==alias)
            languages=message_languages(summary.get('excerpt','')+' '+summary.get('history_context',''))
            measured=min(capability.quality.get(language,0) for language in languages)
            calibrated=routing_quality(capability,languages,primary_role) if primary_any_language else measured
            frame['language_quality_measured']=all(language in capability.quality and capability.quality[language]>0 for language in languages)
            frame['measured_language_quality']=measured if frame['language_quality_measured'] else None
            frame['primary_classification_only']=primary_any_language
            frame['quality_basis']=('evaluated_'+primary_role+'_task') if primary_any_language and all(primary_role in capability.task_quality.get(lang,{}) for lang in languages) else 'primary_cross_language_policy' if primary_any_language and measured<.9 else 'evaluated_language'
            frame['raw_model_confidence']=frame['confidence']
            frame['confidence']=min(frame['confidence'],calibrated)
            frame.update(source=capability.provider,provider=capability.provider,model=capability.model,
                model_fingerprint=capability.fingerprint,prompt_version=SEMANTIC_VERSION,
                quality_verified=capability.validated and calibrated>=.9,quality_score=calibrated)
            quoted_only=primary_compact and not summary.get('excerpt','').strip() and any(e.get('field')=='history_context' for e in frame.get('evidence',[]))
            if not frame['quality_verified'] or not frame['input_coverage']['body_complete'] or not (quoted_only or any(e.get('field')=='excerpt' for e in frame.get('evidence',[]))):
                frame.update(understood=False,analysis_reason='model_quality_or_content_not_verified')
            elif frame['confidence']<.9:
                frame.update(understood=False,analysis_reason='cloud_escalation_required')
            if (capability.task_quality or primary_any_language) and not all(capability.task_quality.get(lang,{}).get('document',0)>=.9 for lang in languages):
                baseline=local_frame(rows[alias])
                frame['message_type']=baseline.get('message_type') if baseline.get('understood') else 'unknown'
                frame.setdefault('dimensions',{})['document_type']=baseline.get('dimensions',{}).get('document_type')
                frame['document_quality_verified']=False
            if all(capability.task_quality.get(lang,{}).get('document',0)>=.9 for lang in languages):frame['document_quality_verified']=True
            workflow_score=min(capability.workflow_quality.get(language,0) for language in languages)
            frame['workflow_quality_score']=workflow_score
            frame['taxonomy_quality_verified']=all(capability.task_quality.get(lang,{}).get('taxonomy',0)>=.9 for lang in languages)
            frame['section_proposal_quality_verified']=all(capability.task_quality.get(lang,{}).get('section_proposal',0)>=.9 for lang in languages)
            if workflow_score<.95:
                baseline=local_frame(rows[alias])
                from email_agent.application.semantic_dimensions import dimension_payload
                safe_dimensions=dimension_payload(dict(baseline,category_id=frame.get('suggested_category_id')))
                frame['dimensions']={**frame.get('dimensions',{}),'workflow_stage':safe_dimensions['workflow_stage'],'payment_status':safe_dimensions['payment_status']}
                attrs=frame.get('attributes') or {}
                if isinstance(attrs,list):attrs={a['key']:a['value'] for a in attrs}
                frame['attributes']={k:v for k,v in attrs.items() if k not in ('workflow_stage','payment_status')}
                for key in ('workflow_stage','payment_status'):
                    if safe_dimensions[key]:frame['attributes'][key]=safe_dimensions[key]
                if baseline.get('status'):
                    frame.update(status=baseline['status'],status_source='local',status_note='Current-body deterministic evidence; model workflow not qualified')
                    if frame.get('analysis_reason')=='conflicting_status_evidence':frame['analysis_reason']=None
                else:
                    promotional=set(frame.get('sensitivities',[]))=={'promotional'}
                    needs=bool(frame.get('status')) and not promotional or baseline.get('category_hint') in ('job_applications','orders') or baseline.get('message_type')=='Invoice'
                    frame.update(status=None,status_source='unknown',workflow_needs_escalation=needs)
            if primary_compact:
                frame.update(document_quality_verified=False,taxonomy_quality_verified=False,section_proposal_quality_verified=False,primary_output_contract=primary_version)
                retain_metadata(frame,rows[alias])
                if quoted_only:
                    frame.update(status=None,status_source='unknown',primary_evidence_scope='quoted_body_only')
                    frame.setdefault('dimensions',{}).update(workflow_stage=None,payment_status=None)
                    for name in ('workflow_stage','payment_status'):frame.get('attributes',{}).pop(name,None)
        # Structural plans use the same grounded multi-message tool policy;
        # valid JSON alone never permits a low-quality model to act.
        if any(not f['quality_verified'] or not (f.get('taxonomy_quality_verified') or f.get('section_proposal_quality_verified')) for f in frames.values()):changes=[]
        return frames,changes,issues


class HybridInference:
    def __init__(self,registry:ModelRegistry,providers):
        self.registry,self.providers=registry,providers;self.router=ModelRouter(registry)

    def options(self,account,key,language,bound,preference='auto',complexity='routine',excluded=(),*,provider=None,include_busy=False):
        languages=language if isinstance(language,(tuple,list)) else (language,)
        replay=[m for m in self.registry.replay_candidates(account) if m.validated and m.structured and (m.provider,m.model) not in excluded and (complexity=='tag_analysis' or routing_quality(m,languages,complexity)>=.9 and task_qualified(m,languages,complexity)) and self.registry.saved_result(account,m,key)]
        normal=self.router.select(account,language,bound,preference,complexity,excluded,include_busy=include_busy)
        options=replay+[m for m in normal if (m.provider,m.model) not in {(r.provider,r.model) for r in replay}]
        return [m for m in options if provider is None or m.provider==provider]

    def run(self,account,key,ids,system,data,schema,language,preference='auto',complexity='routine',excluded=(),budget_seconds=85,provider=None,purpose=None,preferred=(),target_ids=None,max_candidates=5,allowed_models=None):
        if target_ids is not None and (not isinstance(target_ids,list) or not target_ids or any(id not in ids for id in target_ids)):raise ValueError('Targets must belong to the authorized request messages')
        schema=organization_schema(data,schema)
        # UTF-8 bytes conservatively bound tokens for all supported scripts.
        bound=len((system+json.dumps(data,ensure_ascii=False)+json.dumps(schema)).encode())+512
        errors=[]
        deadline=time.monotonic()+max(0,min(85,budget_seconds))
        from email_agent.application.semantic_mail import digest
        contract=digest([system,schema])
        candidates=self.options(account,key,language,bound,preference,complexity,excluded,provider=provider)
        # A caller may narrow an already authorized set, never grant capacity.
        if allowed_models is not None:
            candidates=[m for m in candidates if (m.provider,m.model) in allowed_models]
        # Preference changes order, never permission/capability admission.
        candidates.sort(key=lambda m:(m.provider,m.model) not in preferred)
        candidates=candidates[:max(1,min(5,max_candidates))]
        for index,model in enumerate(candidates):
            saved=self.registry.saved_result(account,model,key)
            if saved:return saved,model
            if getattr(self.registry,'request_admitted',lambda *_:True)(model,contract) is False:continue
            remaining=deadline-time.monotonic()
            if remaining<(1 if complexity=='tag_analysis' else max(1,min(model.latency,80))):continue
            try:attempt=self.registry.reserve(account,model,key,ids,bound,model.output_limit)
            except ValueError:continue
            try:
                record=getattr(self.registry,'record_route',None)
                role='primary' if complexity=='routine' else complexity
                from email_agent.application.semantic_mail import digest
                trace_id='decision-'+digest([account,attempt])[:24]
                if record:record(attempt,account,model,language,bound,excluded,role=role,
                                 prompt_digest=digest(system),context_digest=digest(data),schema_digest=digest(schema),**(dict(target_ids=target_ids) if target_ids is not None else {}),**(dict(review_id=data.get('analysis_run_id')) if role=='tag_analysis' else {}))
                # A stalled provider must not consume the whole shared turn
                # before another authorized model gets an opportunity. Keep the
                # original deadline when there is no remaining fallback.
                attempt_seconds=min(remaining,30) if index+1<len(candidates) else remaining
                result=self.providers(model.provider).analyze(model,system,data,schema,timeout=attempt_seconds)
                byte_size=lambda value:len(json.dumps(value,ensure_ascii=False).encode())
                messages=data.get('messages',[])
                result.usage.update(attempt_id=attempt,trace_id=trace_id,task_role=role,prompt_digest=digest(system),context_digest=digest(data),schema_digest=digest(schema))
                if role=='tag_analysis':result.usage['review_id']=data.get('analysis_run_id')
                result.usage['purpose']=purpose or ('taxonomy' if key.startswith('group:') else 'production')
                result.usage['input_components_bytes']=dict(system=len(system.encode()),current_body=sum(len(m.get('excerpt','').encode()) for m in messages),quoted_history=sum(len(m.get('history_context','').encode()) for m in messages),metadata=max(0,byte_size(messages)-sum(len(m.get('excerpt','').encode())+len(m.get('history_context','').encode()) for m in messages)),catalog=byte_size(data.get('catalog',[])),schema=byte_size(schema),tool_planning=byte_size(data.get('local_organization',{})),decision_context=byte_size(data.get('decision_context',{})),internal_groups=byte_size(data.get('existing_internal_groups',[])),rejections=byte_size(data.get('rejected_categories',[])))
                self.registry.finish(attempt,'done',result)
                return result,model
            except Exception as exc:
                from email_agent.application.model_errors import classify_error
                failure=classify_error(exc)
                failure.safe_context={**getattr(failure,'safe_context',{}),'request_contract':contract}
                self.registry.finish(attempt,'failed',error=failure);errors.append(failure.state)
                # One attempt per provider/model/fingerprint. A different
                # independently consented provider may handle an availability
                # or malformed wire response. Semantic validation remains in
                # the calling use case and never becomes an accepted fallback.
                if failure.state not in ('provider_rate_limited','provider_unavailable','provider_budget_exhausted','network_unavailable','model_unavailable','authentication_failed','context_exceeded','local_memory_pressure','malformed_output') and failure.http_status!=400:break
            except BaseException:
                self.registry.finish(attempt,'interrupted')
                raise
        raise ModelFailure('no_eligible_model','AI analysis is paused; saved tasks resume when an authorized evaluated model is available'+(' ('+', '.join(errors)+')' if errors else ''))
