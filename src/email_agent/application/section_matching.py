"""Evidence-supported internal views from verified evidence; never creates permanent categories."""
from collections import Counter
from hashlib import sha256
import re
from email_agent.application.mail_dimensions import document_kind, label
from email_agent.domain.document_types import status_key

MIN_SECTION_MESSAGES = 3

# Sections describe a purpose; lifecycle/document variants remain message facets.
FAMILIES = {
    'fulfillment': ('Delivery & collection', {'shipping_notice','shipment_notice','pickup_notice','delivery_notice','shipped','pickup','delivered','out_for_delivery'}),
    'orders': ('Order confirmations & updates', {'order_confirmation','order_updates','ordered','processing','awaiting_confirmation'}),
    'payments': ('Receipts & payments', {'receipt','invoice','payment_notice','paid','unpaid','payment_due','due_soon','overdue'}),
    'returns': ('Returns & refunds', {'refund','refunded','returned'}),
}
MEANINGS = {alias: (family,name) for family,(name,aliases) in FAMILIES.items() for alias in aliases}


def group_meaning(value):
    """Normalize model group labels only, without inferring facts from email text."""
    normalized=re.sub(r'[_\s]+',' ',value.strip()).casefold()
    if normalized in {'done','ready','completed','complete','מוכן','מוכנה','הושלם','جاهز','انتهى','تم','وصل','updates','update'}:
        return None  # These need the separately verified document/status context.
    words=set(re.findall(r'[^\W\d_]+',normalized))
    if words & {'electricity','water','internet','utility','banking'}:return 'group:'+normalized,value
    if words & {'order','orders','purchase','purchases'} and words & {'confirmation','confirmations','status','updates','update','management','closure','closures','completion','cancellation','cancellations'}:
        return 'orders','Order confirmations & updates'
    if words & {'shipping','shipment','shipments','delivery','deliveries','transit','pickup','collection'} or normalized in {'جاهز للاستلام','تم الاستلام','تم التسليم','מוכן לאיסוף','נמסר','נשלח'}:
        return 'fulfillment','Delivery & collection'
    if words & {'review','reviews','feedback'} and words <= {'order','orders','review','reviews','request','requests','prompt','prompts','feedback','product','products','purchase','purchases'}:
        return 'reviews','Reviews & feedback'
    if words & {'support','dispute','disputes'} or 'customer' in words and 'service' in words:
        return 'support','Support & disputes'
    if words & {'payment','payments','receipt','receipts','invoice','invoices'}:
        return 'payments','Receipts & payments'
    if words & {'booking','bookings','reservation','reservations'}:
        return 'bookings','Bookings'
    # Normalize model labels only; no message facts are inferred here.
    for terms,key,name in (
        ({'subscription','subscriptions','membership','memberships'},'subscriptions','Subscription management'),
        ({'statement','statements'},'statements','Statements'),
        ({'account','accounts'},'accounts','Account notifications'),
    ):
        if words & terms:return key,name
    if {'office','hours'} <= words:return 'office_hours','Office hours'
    if words & {'exam','exams','grade','grades','gradebook'} and words & {'result','results','grade','grades','gradebook'}:
        return 'exam_results','Exam results'
    if words & {'assignment','assignments','homework'}:return 'assignments','Assignments'
    singular=' '.join(word[:-1] if word.endswith('s') and not word.endswith('ss') else word for word in normalized.split())
    kind=document_kind(singular)
    state=status_key(normalized)
    if kind in MEANINGS:return MEANINGS[kind]
    if state in MEANINGS:return MEANINGS[state]
    if kind!='unknown':return 'document:'+kind,label(kind)
    return 'group:'+singular,value


def match_sections(rows):
    """Choose one supported group, falling back when a stronger group is too small.

    Scores rank evidence specificity, not calibrated model probabilities. Existing
    explicit section assignments are supplied separately and never changed here.
    """
    candidates = {}
    names = {}
    for message_id, facets in rows:
        options = {}
        kind = facets.get('document_type')
        topic = facets.get('topic')
        outcome = facets.get('outcome')
        group = facets.get('section_label')
        def add(dimension, value, score, name):
            if value and value not in ('unknown', 'other', 'unresolved'):
                meaning=MEANINGS.get(value) if dimension in ('document','outcome') else None
                token,name=('purpose:'+meaning[0],meaning[1]) if meaning else (dimension+':'+value,name)
                options[token] = max(score,options.get(token,0))
                names.setdefault(token, name)
        add('document', kind, 3, label(kind))
        add('topic', topic, 2, label(topic))
        add('outcome', outcome, 1, label(outcome))
        if group:
            normalized = re.sub(r'[_\s]+', ' ', group.strip()).casefold()
            meaning=group_meaning(normalized)
            if meaning:
                family,name=meaning
                # The same purpose token is shared with verified facets, so
                # translated labels and lifecycle stages cannot create siblings.
                token='purpose:'+family if not family.startswith(('document:','group:')) else family
                options[token]=4
                names.setdefault(token,name)
        candidates[message_id] = options
    support = Counter(token for options in candidates.values() for token in options)
    viable = {token for token, count in support.items() if count >= MIN_SECTION_MESSAGES}
    while viable:
        chosen = {message_id: min((t for t in options if t in viable), key=lambda t: (-options[t], -support[t], t), default=None)
                  for message_id, options in candidates.items()}
        counts = Counter(chosen.values())
        small = {token for token in viable if counts[token] < MIN_SECTION_MESSAGES}
        if not small:
            break
        # Remove one competing undersized group at a time, then reconsider all
        # alternatives; simultaneous removal can strand a viable shared group.
        weak = min(small, key=lambda t: (counts[t], support[t], t))
        competitors = {token for options in candidates.values() if weak in options for token in options
                       if token in viable and counts[token] >= MIN_SECTION_MESSAGES and support[token] < support[weak]}
        # Fold a narrow competing group into a broader supported match rather
        # than leaving one or two leftovers without any section.
        remove = min(competitors, key=lambda t: (support[t], t)) if counts[weak] and competitors else weak
        viable.remove(remove)
    else:
        chosen = {message_id: None for message_id in candidates}
    keys = {token: 'group_' + sha256(token.encode()).hexdigest()[:16] for token in viable}
    return ({message_id: keys[token] for message_id, token in chosen.items() if token},
            {keys[token]: names[token] for token in viable})
