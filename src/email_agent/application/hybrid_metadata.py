"""Independent metadata escalation never reopens an accepted primary category."""
import json,time
from copy import deepcopy
from email_agent.application.semantic_mail import SINGLE_MESSAGE_SYSTEM,SCHEMA,SEMANTIC_VERSION,digest,public_summary
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application.hybrid_ai import message_languages,organization_schema
from email_agent.application.model_errors import classify_error

class HybridMetadataOrganizer:
    def __init__(self,work,organizer,inference,gate):self.work,self.organizer,self.inference,self.gate=work,organizer,inference,gate
    def step(self,account,provider,budget_seconds):
        if budget_seconds<5 or not getattr(self.organizer.store,'canonical_mode',lambda:False)():return None
        models=[m for m in self.work.candidates(account) if not provider or m.provider==provider]
        if not models or not self.organizer.store.local_policy(account)['enabled']:return None
        support={dimension:[sorted(lang for lang in m.quality if m.quality[lang]>=.9 and (m.workflow_quality.get(lang,0)>=.95 if dimension=='workflow' else m.task_quality.get(lang,{}).get('document',0)>=.9)) for m in models] for dimension in ('workflow','document')}
        for review in self.work.dimension_candidates(account,support):
            dimension=review['dimension'];threshold=.95 if dimension=='workflow' else .9
            capable=[m for m in models if any((m.workflow_quality.get(lang,0) if dimension=='workflow' else m.task_quality.get(lang,{}).get('document',0))>=threshold for lang in m.quality)]
            if not capable:continue
            row=self.organizer.store.message_row(account,review['message_id'])
            if not row or not row['content_complete'] or row['input_fingerprint']!=row_fingerprint(row) or review['input_fingerprint']!=row['input_fingerprint']:continue
            summary=public_summary(row,'m0','full');languages=message_languages(summary.get('excerpt','')+' '+summary.get('history_context',''))
            self.work.cache_languages(account,[(row['message_id'],row.get('content_digest'),languages)])
            capable=[m for m in capable if all((m.workflow_quality.get(lang,0) if dimension=='workflow' else m.task_quality.get(lang,{}).get('document',0))>=threshold for lang in languages)]
            if not capable:continue
            catalog=self.organizer.store.model_catalog(account,include_observed=False)
            data=dict(messages=[summary],catalog=[{k:c[k] for k in ('id','name','purpose') if k in c} for c in catalog if c['id'] in ('other',row['decision']['category_id'])])
            if (row.get('semantic') or {}).get('literal_fulfillment_version'):data['evidence_revision']=row['semantic']['literal_fulfillment_version']
            from email_agent.application.academic_metadata import DOCUMENT_CONTEXT,grounded_attributes,VERSION as ACADEMIC_VERSION
            system=SINGLE_MESSAGE_SYSTEM+(DOCUMENT_CONTEXT if dimension=="document" else "")
            schema=organization_schema(data,SCHEMA);key='metadata:'+digest(['metadata-1',dimension,system,data,schema,row['input_fingerprint']])
            bound=len((system+json.dumps(data,ensure_ascii=False)+json.dumps(schema)).encode())+512
            previous=self.work.excluded(account,row['message_id'],key)
            denied=list(set(previous)|{(m.provider,m.model) for m in models if m not in capable})
            options=self.inference.options(account,key,languages,bound,self.work.preference(account),dimension,excluded=denied,provider=provider)
            if not options:continue
            if not self.work.claim_messages(account,[row['message_id']]):continue
            selected=options[0]
            try:
                response,selected=self.inference.run(account,key,[row['message_id']],system,data,schema,languages,self.work.preference(account),dimension,excluded=denied,budget_seconds=budget_seconds,provider=provider,purpose='metadata_escalation')
                frames,_,issues=self.gate.accept(response.text,[summary],{'m0':row},catalog,selected)
                evidence=frames.get('m0')
                if issues or not evidence or not evidence.get('understood') or evidence.get('analysis_reason') or not evidence.get('quality_verified'):raise ValueError('Independent metadata evidence did not pass quality validation')
                merged=deepcopy(row['semantic']);merged.setdefault('dimensions',{})
                if dimension=='workflow':
                    for key in ('status','status_note','workflow_quality_score'):merged[key]=evidence.get(key)
                    merged['status_source']=selected.provider;merged['workflow_needs_escalation']=False
                    for key in ('workflow_stage','payment_status'):merged['dimensions'][key]=evidence.get('dimensions',{}).get(key)
                else:
                    merged['message_type']=evidence['message_type'];merged['document_quality_verified']=True
                    merged['dimensions']['document_type']=evidence.get('dimensions',{}).get('document_type')
                    # Extract only model-selected, literal current-body facts.
                    # Navigation IDs/names never gate academic understanding.
                    merged["academic_metadata_version"]=ACADEMIC_VERSION
                    merged.setdefault("attributes",{}).update(grounded_attributes(row["body"],evidence.get("attributes") or {}))
                merged['evidence']=(merged.get('evidence',[])[:2]+evidence.get('evidence',[])[:2])[:4]
                contributions=merged.setdefault('metadata_contributors',[])
                contribution=dict(dimension=dimension,provider=selected.provider,model=selected.model,input_fingerprint=row['input_fingerprint'])
                if contribution not in contributions:contributions.append(contribution)
                merged['metadata_contributors']=contributions[-8:]
                self.organizer.store.put_frame(row,merged,SEMANTIC_VERSION)
                self.work.record_organization_result(account,key,selected,True,0,message_id=row['message_id'],newly_organized=False,issues=0)
                return dict(status='metadata_verified',provider=selected.provider,model=selected.model,dimension=dimension)
            except Exception as exc:
                failure=classify_error(exc)
                if isinstance(exc,(ValueError,TypeError,KeyError)):self.work.escalate(account,row['message_id'],key,selected,'Independent metadata quality validation failed')
                self.work.defer_dimension(account,review,failure.state)
                return dict(status='metadata_waiting',reason=failure.state)
            finally:self.work.release_messages(account,[row['message_id']])
        return None
