"""Documented Bytez catalog; free-plan candidates are not verified free inference."""
from decimal import Decimal,InvalidOperation
import re
import time
from email_agent.application.model_errors import ModelFailure


def discover_bytez(key,reserve=None):
    from email_agent.infrastructure.ai.hybrid_providers import JSONTransport
    if reserve is not None and not reserve():raise ValueError('Approved metadata request scope exhausted')
    transport=JSONTransport('https://api.bytez.com',key,20,authorization_prefix='Key ')
    scoped=False
    try:listing=transport.request('/models/v2/list/models?task=chat')
    except ModelFailure as failure:
        if getattr(failure,'safe_context',{}).get('reason_class')!='catalog_contract_mismatch':raise
        # SDK 3.0.1 supports modelId. The provider currently rejects an
        # unscoped catalog; check its official example, not invented models.
        # This is metadata only and does not establish account/free eligibility.
        if reserve is not None and not reserve():raise ValueError('Approved metadata request scope exhausted')
        scoped=True
        listing=transport.request('/models/v2/list/models?task=chat&modelId=Qwen%2FQwen3-4B')
    if listing.get('error'):
        error=listing['error']
        if isinstance(error,str) and error.casefold() in ('unauthorized','invalid api key'):raise ModelFailure('authentication_failed','Bytez rejected the API key',401)
        if isinstance(error,str) and 'rate limit' in error.casefold():raise ModelFailure('provider_rate_limited','Bytez metadata is rate limited',429)
        raise ModelFailure('provider_request_rejected','Bytez returned a catalog error; no inference was sent')
    rows=listing.get('output')
    if not isinstance(rows,list):raise ModelFailure('malformed_output','Bytez catalog must contain an output array')
    models={};excluded=0
    for row in rows[:10000]:
        if not isinstance(row,dict):excluded+=1;continue
        id=row.get('modelId');params=row.get('params');meter=row.get('meter')
        try:parameters=Decimal(str(params))
        except (InvalidOperation,ValueError):excluded+=1;continue
        if (row.get('task')!='chat' or not isinstance(id,str) or len(id)>180 or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+',id)
            or id.split('/')[0].lower() in ('openai','anthropic','google','mistral','cohere')
            or meter!='sm-free' or not parameters.is_finite() or not 0<parameters<=7):excluded+=1;continue
        # Documented catalog does not certify context, JSON mode or account balance.
        models[id]=dict(provider='bytez',model=id,context=8192,generation=True,structured=False,free=False,tools=False,output_mode='prompt_json',fingerprint=f'bytez:sm-free:{parameters}:{id}')
    info=dict(authentication_verified=True,account_free_verified=False,verified_at=time.time(),catalog_complete=len(rows)<=10000,catalog_models=len(rows),candidate_count=len(models),excluded_models=excluded,free_credit_candidates=[dict(model=m['model']) for m in models.values()],pricing_source='https://docs.bytez.com/model-api/docs/billing',free_verification_reason='Bytez catalog does not report free-credit balance or auto-reload settings; Free-only inference remains blocked',remaining_credits=None,reset_at=None,context_limit_verified=False,note='Small open chat candidates only; credit-covered is not zero-priced. No inference performed.')
    if not models:info['free_verification_reason']='No compatible open chat model with sm-free meter and verified size <=7B was returned; no inference sent'
    if scoped:
        info.update(catalog_complete=False,catalog_scope='official_example_model_lookup',catalog_model='Qwen/Qwen3-4B',catalog_blocker='Unfiltered catalog requires modelId')
        if not models:info['free_verification_reason']='Bytez catalog requires modelId; its official Qwen/Qwen3-4B example returned no accessible models. No usable free model established.'
    return list(models.values()),info
