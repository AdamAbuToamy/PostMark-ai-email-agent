"""Provider/evaluation DTO adapter to the shared document vocabulary."""
from dataclasses import asdict, dataclass
from email_agent.domain.document_types import document_type, status_key, DOCUMENTS
from email_agent.domain.mail_understanding import key as canonical

ALIASES = {name:set(aliases.split()) for name, aliases in DOCUMENTS.items()}

@dataclass(frozen=True)
class SemanticDimensions:
    primary_category: str | None
    document_type: str | None
    entity: str | None
    workflow_stage: str | None
    payment_status: str | None


def dimensions(frame):
    attrs = frame.get('attributes') or {}
    if isinstance(attrs, list):attrs = {item['key']:item['value'] for item in attrs}
    state = status_key(frame.get('status'))
    payments = {'paid','payment_due','refunded','unpaid'}
    return SemanticDimensions(frame.get('category_id',frame.get('suggested_category_id')),
        document_type(attrs.get('canonical_message_type') or frame.get('message_type')), frame.get('entity'),
        status_key(attrs.get('workflow_stage')) or (state if state and state not in payments else None),
        status_key(attrs.get('payment_status')) or (state if state in payments else None))


def dimension_payload(frame):
    return asdict(dimensions(frame))
