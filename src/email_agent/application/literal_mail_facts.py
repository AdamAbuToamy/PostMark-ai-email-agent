"""Extract explicit current-text facts; never infer a category from a sender."""
import re
import unicodedata
from email_agent.application.message_text import current_text
from email_agent.application.payment_evidence import payment_state
from email_agent.domain.mail_understanding import Fact

SERVICES = {
 'electricity': r'\belectricity\b|\belectric (?:bill|utility)\b|חשמל|كهرباء',
 'water': r'\bwater (?:bill|supply|utility|consumption)\b|(?:חשבון|חשבונית|חשבונות) (?:ה)?מים|תאגיד (?:ה)?מים|צריכת (?:ה)?מים|مياه|فاتورة الماء',
 'internet': r'\b(?:broadband|internet (?:bill|service|subscription))\b|חשבון אינטרנט|اشتراك الإنترنت',
}
FULFILLMENT = {
 'pickup': r'\bready for (?:pickup|collection)\b|\bavailable for pickup\b|ממתי[נן](?:ה|ות)?.{0,20}לאיסוף|מוכ[נן](?:ה|ות)?.{0,20}לאיסוף|הגיע.{0,25}לאיסוף|جاهز.{0,20}للاستلام',
 'shipped': r'\b(?:shipped|dispatched|shipping confirmation|on (?:its|the) way)\b|נשלח|נשלחה|تم الشحن',
 'delivered': r'\bdelivered\b|\bdelivery confirmation\b|נמסר|נמסרה|تم التسليم',
}
HYPOTHETICAL = r'\b(?:if|whether|unless|will be|expected|estimated|not|never|unable|failed)\b|לא\s|אינ[ווהםן]+\s|טרם|אם\s|إذا\s|لم\s|غير جاهز|\?'
VERSION = 'literal-fulfillment-2'
# These qualify an event as future/conditional, not as already completed.
FUTURE_PREFIX = re.compile(r"\b(?:when|once|until|will|would|should|may|might|ready to|ready for|ready to be)\b|\b(?:we|you|it|they)'ll\b|כאשר|כש(?:ה|נ)|לאחר ש|سوف|عندما|حينما", re.I)
CODE_LABEL = r'(?:pickup code|collection code|קוד(?:\s+אישי)?\s+(?:ל?ה?איסוף|מסירה)(?:\s+(?:החבילה|המשלוח|ההזמנה))?|(?:رمز|كود) الاستلام)'


def facts(subject, body):
    text = current_text(body)
    result = {}
    header = subject.strip()
    # Explicit document headings, not a mention in a quoted ad or signature.
    for name, pattern in (('receipt',r'^(?:your |payment )?receipt\b(?! (?:software|generator|template))|\bpayment receipt attached\b|^(?:קבלה|إيصال)\b'),
                          ('invoice',r'^(?:your |tax )?invoice\b(?! (?:software|generator|template))|^your (?:electricity|water|internet) bill\b|^(?:חשבונית|فاتورة)\b')):
        if re.search(pattern, header, re.I) or re.search(pattern, text, re.I | re.M):
            result['document'] = Fact(name, 'literal', True)
            break
    if re.search(r'(?:verification code|confirmation code|security code|one.time code|קוד אימות|رمز التحقق)[^.\n]{0,50}\b[0-9]{4,8}\b', text, re.I):
        result['document'] = Fact('verification', 'literal', True)
    if 'document' not in result and re.search(r'order confirmation|order (?:is |has been )?confirmed|thank you for your order|אישור הזמנה|פרטי הזמנה|הזמנתך (?:התקבלה|אושרה)|تأكيد الطلب', header+'\n'+text, re.I):
        result['document'] = Fact('order_confirmation', 'literal', True)
        result['outcome'] = Fact('ordered', 'literal', True)
    if 'document' not in result and re.search(r'your password (?:has been |was )?changed|new (?:login|sign.in)|הסיסמה שונתה|تم تغيير كلمة المرور', text, re.I):
        result['document'] = Fact('security_notice', 'literal', True)
    if 'document' not in result and re.search(r'\b(?:sale on|special offer|discount code|save \d+%)\b|מבצע מיוחד|عرض خاص', header+'\n'+text, re.I):
        result['document'] = Fact('promotion', 'literal', True)
    payment = payment_state(subject, body)
    if payment:
        result['payment'] = Fact('paid' if payment == 'Paid' else 'unpaid', 'literal', True)
    services = {kind for kind, pattern in SERVICES.items() if re.search(pattern, text, re.I)}
    if len(services) == 1:
        result['service'] = Fact(next(iter(services)), 'literal', True)
    if re.search(r'\bsubscription\b|מנוי|اشتراك', text, re.I):
        result['subscription'] = Fact('subscription_receipts', 'literal', True)
    if re.search(r'\b(?:parcel|package|shipment|order)\b|חבילה|משלוח|הזמנה|طرد|شحنة|طلب', text, re.I):
        states = set()
        for sentence in re.findall(r'[^.!?\n]+[.!?\n]?', text):
            if re.search(HYPOTHETICAL, sentence, re.I):
                continue
            for state, pattern in FULFILLMENT.items():
                for event in re.finditer(pattern, sentence, re.I):
                    if not FUTURE_PREFIX.search(sentence[:event.start()]):
                        states.add(state)
        if not states and any(not re.search(HYPOTHETICAL,sentence,re.I) and re.search(r'\b(?:ready to ship|ready (?:to be|for) (?:shipped|shipping)|packed and ready)\b|מוכנ(?:ה|ים)? למשלוח|جاهز.{0,12}للشحن',sentence,re.I) for sentence in re.findall(r'[^.!?\n]+[.!?\n]?',header+'\n'+text)):
            result['outcome'] = Fact('processing', 'literal', True)
            result.setdefault('document', Fact('order_updates', 'literal', True))
        if len(states) == 1:
            state = next(iter(states))
            result['outcome'] = Fact(state, 'literal', True)
            if 'document' not in result:
                result['document'] = Fact({'pickup':'pickup_notice','shipped':'shipping_notice','delivered':'delivery_notice'}[state], 'literal', True)
    text = ''.join(c for c in text if unicodedata.category(c) != 'Cf')
    codes = {m.group(1) for m in re.finditer(CODE_LABEL+r'\s*(?:הוא\s*)?[:：#-]?\s*([A-Za-z0-9-]{3,20})\b', text, re.I)}
    codes.update(m.group(1) for m in re.finditer(r'(?<!\w)([A-Za-z0-9-]{3,20})[ \t]*[:：][ \t]*'+CODE_LABEL, text, re.I))
    if len(codes) == 1:
        result['pickup_code'] = Fact(next(iter(codes)), 'literal', True)
    return result


def repair_fulfillment(frame, subject, body):
    """Re-evaluate only locally derived fulfillment; preserve qualified model work.

    The caller must validate unchanged full input and manual ownership before
    saving. This pure correction neither changes primary categories nor calls AI.
    """
    from copy import deepcopy
    from email_agent.domain.document_types import status_key, document_type
    if frame.get('literal_fulfillment_version') == VERSION or frame.get('status_source') != 'local':return None
    if frame.get('workflow_quality_score',0)>=.95:return None
    saved=frame.get('dimensions') or {}
    old=status_key(saved.get('workflow_stage') or frame.get('status'))
    if old not in FULFILLMENT:return None
    observed=facts(subject,body)
    stage=observed.get('outcome',Fact()).known
    if stage==old:return None
    updated=deepcopy(frame)
    updated.update(status=stage,status_source='local' if stage else 'unknown',
                   workflow_needs_escalation=stage is None,literal_fulfillment_version=VERSION)
    updated.setdefault('dimensions',{})['workflow_stage']=stage
    attrs=updated.setdefault('attributes',{})
    if stage:attrs['workflow_stage']=stage
    else:attrs.pop('workflow_stage',None)
    if not frame.get('document_quality_verified') and document_type(saved.get('document_type') or frame.get('message_type')) in ('shipment_notice','delivery_notice','pickup_notice'):
        kind=observed.get('document',Fact()).known or 'order_updates'
        updated['message_type']=kind;updated['dimensions']['document_type']=kind
        attrs['canonical_message_type']=kind
    # A grouping that asserted the old event must not survive its correction.
    group=attrs.get('section_name') or ''
    if any(re.search(pattern,group,re.I) for pattern in FULFILLMENT.values()) or re.search(r'ship|deliver|pickup|שילוח|משלוח|شحن|تسليم',group,re.I):
        from email_agent.application.mail_dimensions import label
        attrs['section_name']=label(observed.get('document',Fact()).known or 'order_updates')
    return updated
