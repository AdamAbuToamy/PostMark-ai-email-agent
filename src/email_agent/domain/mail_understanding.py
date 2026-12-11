"""Organization policy. No provider, database, HTTP, or sender-name rules."""
from dataclasses import dataclass
from typing import Literal
import re
import unicodedata
from email_agent.domain.canonical_taxonomy import primary_id


def key(value: str | None) -> str:
    return re.sub(r'[^\w]+', '_', unicodedata.normalize('NFKC', value or '').casefold()).strip('_')


@dataclass(frozen=True)
class Fact:
    value: str | None = None
    source: Literal['unknown', 'literal', 'model', 'manual'] = 'unknown'
    accepted: bool = False

    def __post_init__(self):
        if self.source not in ('unknown', 'literal', 'model', 'manual') or type(self.accepted) is not bool:
            raise ValueError('Invalid fact authority')
        if self.value is not None and (not isinstance(self.value, str) or len(self.value) > 512):
            raise ValueError('Invalid fact value')

    @property
    def known(self) -> str | None:
        return self.value if self.accepted and key(self.value) not in ('', 'unknown', 'other', 'message', 'notification', 'update') else None


@dataclass(frozen=True)
class Understanding:
    account: str
    message_id: str
    input_hash: str
    primary: Fact = Fact()
    document: Fact = Fact()
    outcome: Fact = Fact()
    payment: Fact = Fact()
    entity: Fact = Fact()
    service: Fact = Fact()
    topic: Fact = Fact()
    pickup_code: Fact = Fact()
    complete: bool = False


@dataclass(frozen=True)
class Organization:
    primary: str
    document: str
    outcome: str
    payment: str
    topic: str
    pickup_code: str | None
    rejected_fields: tuple[str, ...]

    def facets(self) -> dict[str, str]:
        values = dict(document_type=self.document, outcome=self.outcome,
                      payment_status=self.payment, topic=self.topic)
        if self.pickup_code:
            values['pickup_code'] = self.pickup_code
        return values


ORDER_STATES = frozenset(('ordered', 'processing', 'awaiting_confirmation', 'shipped',
                         'out_for_delivery', 'pickup', 'delivered', 'returned', 'refunded'))
JOB_STATES = frozenset(('applied', 'interview', 'offer', 'rejected', 'accepted'))
PAYMENT_STATES = frozenset(('paid', 'unpaid', 'overdue', 'due_soon', 'refunded'))
FINANCIAL_DOCUMENTS = frozenset(('receipt', 'invoice', 'payment_notice'))


def organize(mail: Understanding) -> Organization:
    """Accept dimensions independently. An entity is never a category."""
    if mail.account not in ('personal', 'university'):
        raise ValueError('Unknown account')
    rejected = tuple(name for name in ('primary', 'document', 'outcome', 'payment',
                                      'service', 'topic', 'pickup_code')
                     if (fact := getattr(mail, name)).value and not fact.accepted)
    primary = primary_id(mail.primary.known) or mail.primary.known or 'other'
    if not mail.complete:
        return Organization(primary if mail.primary.source == 'manual' else 'other', 'unknown', 'unknown', 'unknown', 'unknown', None, rejected)
    document = mail.document.known or 'unknown'
    payment = mail.payment.known if mail.payment.known in PAYMENT_STATES else 'unknown'
    allowed = ORDER_STATES if primary == 'shopping' else JOB_STATES if primary == 'career' else frozenset()
    outcome = mail.outcome.known if mail.outcome.known in allowed else payment if primary == 'finance' else 'unknown'
    topic = mail.topic.known or 'unknown'
    if primary in ('finance', 'shopping') and document in FINANCIAL_DOCUMENTS and mail.service.known:
        topic = mail.service.known
    code = mail.pickup_code.known if primary == 'shopping' and outcome == 'pickup' else None
    if code:
        topic = 'pickup_with_code'
    return Organization(primary, document, outcome, payment, topic, code, rejected)


@dataclass(frozen=True)
class CategoryCandidate:
    name: str
    scope: str
    kind: Literal['domain', 'entity', 'document', 'workflow', 'unknown']
    existing_category: str | None
    qualified: bool


def propose_category(candidate: CategoryCandidate, messages: tuple[Understanding, ...], *, minimum_messages: int = 3) -> dict | None:
    """Only a genuinely missing domain can request a new sidebar category.

    Ordinary document/service/status groupings are automatic views. Publication
    is deliberately outside this policy and always requires user approval.
    """
    if candidate.kind != 'domain' or candidate.existing_category or not candidate.qualified:
        return None
    identities = {(m.account, m.message_id) for m in messages}
    if minimum_messages not in (1,3):raise ValueError("Unsupported proposal policy")
    if len(identities) < minimum_messages or len({m.account for m in messages}) != 1:
        return None
    if any(not m.complete or m.primary.source == 'manual' or m.primary.known not in (None, 'other') for m in messages):
        return None
    name = candidate.name.strip()
    if not 1 <= len(name) <= 60 or not candidate.scope.strip():
        return None
    # Compare structured entity/type facts, not arbitrary sender substrings.
    forbidden = {key(f.known) for m in messages for f in (m.entity, m.document, m.outcome) if f.known}
    if key(name) in forbidden:
        return None
    # A supplier-specific slice belongs inside a category, never in the root menu.
    normalized=' '+key(name).replace('_',' ')+' '
    entities={key(m.entity.known).replace('_',' ') for m in messages if m.entity.known}
    if any(len(entity)>=3 and ' '+entity+' ' in normalized for entity in entities):
        return None
    return dict(name=name, scope=candidate.scope.strip(), account=messages[0].account,
                message_ids=sorted(m.message_id for m in messages), requires_approval=True)
