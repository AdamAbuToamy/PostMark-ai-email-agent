"""Daily operational summary, independent of HTTP, storage and schedulers."""
from typing import Protocol


class ControlStore(Protocol):
    def sync_snapshot(self, account: str) -> dict: ...
    def counters(self, account: str) -> dict: ...
    def control_sync(self, account: str, action: str) -> dict: ...


class ControlCenter:
    def __init__(self, store: ControlStore):
        self.store = store

    @staticmethod
    def account(account: str):
        if account not in ('personal', 'university'):
            raise ValueError('Unknown account')

    def overview(self, account: str) -> dict:
        self.account(account)
        return dict(account=account, sync=self.store.sync_snapshot(account), **self.store.counters(account))

    def sync(self, account: str, action: str) -> dict:
        self.account(account)
        if action not in ('resume', 'pause', 'retry'):
            raise ValueError('Unknown sync action')
        return self.store.control_sync(account, action)


def organization_state(enabled, active, queued, reasons):
    """Account-scoped execution, distinct from connectivity and queue population."""
    if active:return 'Processing'
    if not enabled:return 'Paused'
    if not queued:return 'Idle'
    if reasons.get('awaiting_category_approval')==queued:return 'Awaiting category approval'
    if reasons.get('ready'):return 'Queued'
    if reasons.get('provider_busy'):return 'Waiting for provider'
    if reasons.get('provider_cooldown'):
        # One provider's429 is not a diagnosis for every pending message.
        # Keep heterogeneous eligibility failures visible, rather than implying
        # that waiting for that provider will unblock the whole account.
        if any(count and code not in ('provider_cooldown','blocked') for code,count in reasons.items()):return 'Waiting for eligible model'
        return 'Rate limited'
    if reasons.get('local_resource_pressure'):return 'Memory constrained'
    if reasons.get('quality_escalation'):return 'Needs stronger evidence'
    if reasons.get('no_qualified_model'):return 'No qualified model'
    if reasons.get('account_consent'):return 'Awaiting account permission'
    if reasons.get('budget_capacity'):return 'Waiting for budget'
    if reasons.get('waiting_body'):return 'Waiting for email content'
    return 'Waiting for eligible model'


def pending_reason(status,code,resume,checked_at,now):
    if status=='awaiting_category_approval':return status
    if status=='blocked':return 'blocked'
    if status=='waiting_body':return 'waiting_body'
    if code=='provider_cooldown' and (not resume or resume<=now):return 'awaiting_readiness'
    if code in ('ready','provider_busy') and (not checked_at or checked_at<now-60):return 'awaiting_readiness'
    return code or 'awaiting_readiness'


def waiting_detail(state,reasons,resumes,active):
    labels={'ready':'Eligible work is queued','provider_busy':'An eligible provider is serving another task',
        'awaiting_category_approval':'Awaiting your category approval',
        'provider_cooldown':'Waiting for provider quota or cooldown','local_resource_pressure':'Ollama deferred due to memory',
        'quality_escalation':'Saved results need stronger independent evidence','no_qualified_model':'No qualified model for the pending message languages',
        'account_consent':'Awaiting account-specific provider permission','budget_capacity':'Approved request or token capacity unavailable',
        'waiting_body':'Waiting for Gmail content','awaiting_readiness':'Queue work awaits a fresh eligibility check',
        'blocked':'Blocked tasks need review','context_capacity':'Complete evidence exceeds qualified context capacity'}
    if active:return dict(code='processing',summary='Processing with '+', '.join(sorted({a['provider'] for a in active})),retry_at=None)
    if state in ('Paused','Idle'):return dict(code=state.lower(),summary=state,retry_at=None)
    if state=='Waiting for eligible model' and reasons.get('provider_cooldown'):
        return dict(code='mixed_wait',summary='Some messages await quota; others need a qualified model or stronger evidence',retry_at=min(resumes) if resumes else None,reasons=dict(reasons))
    priorities={'Queued':'ready','Waiting for provider':'provider_busy','Rate limited':'provider_cooldown','Memory constrained':'local_resource_pressure'}
    code=priorities.get(state) or max(reasons,key=reasons.get,default='awaiting_readiness')
    return dict(code=code,summary=labels.get(code,code.replace('_',' ')),retry_at=min(resumes) if code in ('provider_cooldown','quality_escalation') and resumes else None)


def tag_runtime_state(enabled,active,counts,availability,retry_at=None):
    """Readable pending mail takes precedence over unrelated missing bodies."""
    if active:return 'Processing',dict(code='processing',summary='Processing with '+', '.join(sorted({r['provider'] for r in active})),retry_at=None)
    if not enabled:return 'Paused',dict(code='paused',summary='Organization paused',retry_at=None)
    if counts['ready']:
        choices={
            'ready':('Queued','ready','Readable messages are queued for an available model'),
            'busy':('Waiting for provider','provider_busy','Eligible models are serving another request'),
            'cooldown':('Waiting for provider','provider_cooldown','Readable messages are waiting for provider quota or recovery'),
            'unavailable':('Waiting for eligible model','awaiting_model','Readable messages are waiting for an authorized available model'),
        }
        state,code,summary=choices[availability]
        return state,dict(code=code,summary=summary,retry_at=retry_at)
    for key,state,summary in [('awaiting_approval','Awaiting category approval','Awaiting your category approval'),('collecting_evidence','Gathering category evidence','Analyzed messages are gathering support for a category'),('needs_review','Needs review','Saved analyses need your review'),('waiting_body','Waiting for email content','Waiting for Gmail content')]:
        if counts[key]:return state,dict(code=key,summary=summary,retry_at=None)
    return 'Idle',dict(code='idle',summary='No pending work',retry_at=None)
