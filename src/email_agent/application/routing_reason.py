"""Explain per-task eligibility without inference or inferring consent from keys."""

from email_agent.application.hybrid_ai import primary_quality

def explain(models,allowed,languages,bound,excluded,states,preference='auto'):
    technical=[m for m in models if m.generation and m.structured and m.validated and primary_quality(m,languages)>=.9 and (preference!='local' or m.provider=='ollama')]
    if not technical:return 'no_qualified_model','No validated model with demonstrated primary classification capability',None
    fitting=[m for m in technical if bound+2048<=m.context]
    if not fitting:return 'context_capacity','Complete evidence exceeds safe qualified request/context bound',None
    independent=[m for m in fitting if (m.provider,m.model) not in excluded]
    if not independent:return 'quality_escalation','Evaluated models already need stronger independent evidence',None
    ids={(m.provider,m.model) for m in allowed}
    permitted=[m for m in independent if (m.provider,m.model) in ids]
    if not permitted:
        codes=[states[m.provider,m.model]['reason'] for m in independent]
        code=next((c for c in ['account_consent','free_eligibility','model_validation','model_not_selected','provider_disabled','budget_capacity'] if c in codes),'budget_capacity')
        labels={'account_consent':'Awaiting account permission','free_eligibility':'Free eligibility or cost authorization is not established','model_validation':'Current model connection is not verified','model_not_selected':'Qualified model is not enabled for this account','provider_disabled':'Qualified provider is disabled','budget_capacity':'Awaiting authorized budget or capacity'}
        return code,labels[code],None
    readiness=[states[m.provider,m.model] for m in permitted]
    if any(s['reason']=='ready' for s in readiness):return 'ready','Ready for eligible provider',None
    if any(s['reason']=='provider_busy' for s in readiness):return 'provider_busy','Eligible provider is processing another task',None
    if any(s['reason']=='local_resource_pressure' for s in readiness):return 'local_resource_pressure','Local model admission waits for safe memory capacity',None
    resumes=[s['resume_at'] for s in readiness if s.get('resume_at')]
    if resumes:
        if len(independent)<len(fitting):return 'quality_escalation','Available models could not verify this message; independent alternatives are cooling down',min(resumes)
        return 'provider_cooldown','Waiting for provider quota or cooldown',min(resumes)
    return 'provider_unavailable','Qualified provider is temporarily unavailable',None
