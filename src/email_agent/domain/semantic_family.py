"""Typed document purpose remains independent of a user-approved category ID."""
from email_agent.domain.document_types import document_type
from email_agent.domain.canonical_taxonomy import primary_id


def semantic_family(frame,*,verified_only=False):
    if not frame.get('quality_verified'):return None
    from email_agent.domain.canonical_taxonomy import PRIMARY_IDS
    explicit=(frame.get('attributes') or {}).get('category_domain')
    if frame.get('review_decision_version')=='direct-review-1' and explicit in PRIMARY_IDS:return explicit
    kind=document_type((frame.get('dimensions') or {}).get('document_type') or frame.get('message_type'))
    groups={
        'finance':{'receipt','invoice','payment_notice','refund'},
        'shopping':{'order_confirmation','order_updates','pickup_notice','shipment_notice','delivery_notice'},
        'career':{'application_acknowledgment','interview_invitation','rejection','job_offer'},
        'security':{'verification','security_notice'},
        'education':{'academic_notice','course_notice','assignment','exam'},
        'people':{'correspondence'},
        'promotions':{'promotion','newsletter','subscription'},
    }
    if frame.get('document_quality_verified'):
        for family,kinds in groups.items():
            if kind in kinds:return family
    return None if verified_only else primary_id(frame.get('category_hint'))
