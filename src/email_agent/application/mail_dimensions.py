"""Translate saved evidence into the single organization policy.

This adapter does not classify senders, create categories, or invoke a model.
"""
from datetime import date
from email_agent.domain.document_types import DOCUMENTS, document_type, status_key
from email_agent.domain.mail_understanding import Fact, Understanding, organize, key
from email_agent.application.literal_mail_facts import facts

LABELS = {
 'unknown':'Unknown', 'receipt':'Receipt', 'invoice':'Invoice', 'payment_notice':'Payment confirmation',
 'order_confirmation':'Order confirmation', 'order_updates':'Order updates', 'shipping_notice':'Shipping notice',
 'pickup_notice':'Pickup notice', 'delivery_notice':'Delivery notice', 'pickup':'Ready for pickup',
 'shipped':'Shipped', 'out_for_delivery':'Out for delivery', 'delivered':'Delivered', 'returned':'Returned',
 'refunded':'Refunded', 'ordered':'Ordered', 'processing':'Processing', 'awaiting_confirmation':'Awaiting confirmation',
 'applied':'Applied', 'interview':'Interview', 'offer':'Offer', 'rejected':'Rejected', 'accepted':'Accepted',
 'paid':'Paid', 'unpaid':'Unpaid', 'overdue':'Overdue', 'due_soon':'Due soon', 'conversations':'Personal conversations',
 'trusted_contacts':'Trusted contacts', 'verification':'Verification', 'security_alerts':'Security alerts',
 'courses':'Courses', 'assignments':'Assignments', 'exams':'Exams', 'administration':'Administration',
 'newsletters':'Newsletters', 'promotions':'Promotions', 'subscriptions':'Subscriptions',
 'electricity':'Electricity bills', 'water':'Water bills', 'internet':'Internet bills',
 'subscription_receipts':'Subscription receipts', 'pickup_with_code':'Ready for pickup · code available',
}


def label(value):
    return LABELS.get(value, str(value).replace('_', ' ').capitalize())


def document_kind(value):
    # Preserve existing HTTP filter IDs; the underlying meaning is shared.
    canonical=document_type(value)
    if canonical not in DOCUMENTS:return 'unknown'
    return {'shipment_notice':'shipping_notice', 'application_acknowledgment':'application_confirmation',
            'course_notice':'course_notice'}.get(canonical, canonical)


def _attributes(frame):
    attrs = frame.get('attributes') or {}
    return {item['key']:item['value'] for item in attrs} if isinstance(attrs, list) else attrs


def _recorded(frame):
    attrs = _attributes(frame)
    saved = frame.get('dimensions') or {}
    local = frame.get('source') == 'local'
    source = 'literal' if local else 'model'
    document = document_kind(saved.get('document_type') or attrs.get('canonical_message_type') or frame.get('message_type'))
    doc_ok = local or frame.get('document_quality_verified') is True
    workflow_ok = not frame.get('workflow_needs_escalation') and (local or frame.get('workflow_quality_score', 0) >= .95)
    state = status_key(saved.get('workflow_stage') or attrs.get('workflow_stage') or frame.get('status'))
    payment = status_key(saved.get('payment_status') or attrs.get('payment_status') or frame.get('status'))
    payment = 'unpaid' if payment == 'payment_due' else payment
    return dict(document=Fact(document, source, doc_ok), outcome=Fact(state, source, workflow_ok),
                payment=Fact(payment, source, workflow_ok))


def _topic(primary, document, attrs, subscribed, trusted):
    if primary == 'people':
        return 'trusted_contacts' if trusted else 'conversations' if document == 'correspondence' else None
    if primary == 'education':
        return 'assignments' if document == 'assignment' else 'exams' if document == 'exam' else 'courses' if attrs.get('course_id') or attrs.get('course_code') or document == 'course_notice' else 'administration' if document in ('academic_administration','registration_notice','tuition_notice') else None
    if primary == 'security':
        return 'verification' if document == 'verification' else 'security_alerts' if document == 'security_notice' else None
    if primary == 'promotions':
        return 'subscriptions' if subscribed or document == 'subscription' else 'newsletters' if document == 'newsletter' else 'promotions' if document == 'promotion' else None
    return None


def dimensions(frame, category, complete=True, today=None, subscribed=False, trusted=False, *, local=None, body='', subject=''):
    from email_agent.domain.canonical_taxonomy import primary_id
    primary = primary_id(category) or category
    if primary_id(primary) is None:
        from email_agent.domain.semantic_family import semantic_family
        primary=semantic_family(frame) or primary
    usable = bool(frame) and frame.get('understood', True) and not frame.get('analysis_reason') and frame.get('confidence', 1) >= .85
    if not usable or not complete:
        return organize(Understanding('personal', '', '', complete=False)).facets()
    values = _recorded(frame)
    observed = facts(subject, body) if body else {}
    if body and frame.get('source') == 'local':
        for name, value in tuple(values.items()):
            independently_qualified = frame.get('document_quality_verified') is True if name=='document' else frame.get('workflow_quality_score',0)>=.95
            if not independently_qualified and observed.get(name,Fact()).known != value.known:
                values[name] = Fact(value.value, value.source, False)
    if local and primary_id(local.get('category_hint')) == primary:
        for name, value in _recorded(local).items():
            if not values[name].known:
                values[name] = value
    if primary in ('finance', 'shopping','security','promotions'):
        for name in ('document', 'outcome', 'payment'):
            if name in observed and (not values[name].known or values[name].known in ('unknown','other','message','notification','update','order_updates')):
                values[name] = observed[name]
    if primary == 'security' and observed.get('document',Fact()).known == 'verification':
        values['document'] = observed['document']
    if primary == 'career' and frame.get('source') != 'local':
        from email_agent.application.semantic_mail import supported_application_frame
        if not supported_application_frame(frame):values['outcome'] = Fact()
    attrs = _attributes(frame)
    topic = _topic(primary, values['document'].known, attrs, subscribed, trusted)
    if primary == 'people' and frame.get('quality_verified') and frame.get('suggested_category_id') == 'people':
        topic = 'trusted_contacts' if trusted else 'conversations'
    if primary == 'finance' and values['payment'].known not in ('paid', 'refunded') and attrs.get('due_date') and values['payment'].accepted:
        try:
            delta = (date.fromisoformat(str(attrs['due_date'])) - (today or date.today())).days
            if delta <= 7:values['payment'] = Fact('overdue' if delta < 0 else 'due_soon', 'literal', True)
        except ValueError:
            pass
    if not topic and primary in ('finance','shopping') and values['document'].known in ('invoice','receipt','payment_notice'):
        topic = observed.get('subscription', Fact()).known
    mail = Understanding('personal', '', '', primary=Fact(primary, 'literal', True),
                         topic=Fact(topic, 'literal', bool(topic)), service=observed.get('service', Fact()),
                         pickup_code=observed.get('pickup_code', Fact()), complete=True, **values)
    return organize(mail).facets()
