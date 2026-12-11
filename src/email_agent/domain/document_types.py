"""Shared vocabulary. These are document meanings, never folders or vendors."""
from email_agent.domain.mail_understanding import key

DOCUMENTS = {
 'receipt': 'receipt receipts payment_receipt purchase_receipt paid_receipt order_receipt financial_receipt קבלה إيصال إيصال_دفع',
 'invoice': 'invoice bill unpaid_invoice tax_invoice billing_notice payment_request חשבונית فاتورة',
 'payment_notice': 'payment_notice payment_confirmation payment אישור_תשלום تأكيد_دفع',
 'refund': 'refund refund_notice refund_confirmation החזר استرداد',
 'order_confirmation': 'order_confirmation purchase_confirmation הזמנה تأكيد_طلب',
 'order_updates': 'order_updates order_update order_notification purchase_correspondence purchase_notification',
 'pickup_notice': 'pickup_notice pickup_notification pickup_confirmation pickup ready_for_pickup awaiting_pickup הודעת_איסוף إشعار_استلام',
 'shipment_notice': 'shipment_notice shipping_notice shipment_notification shipping_notification shipping_update shipment_update',
 'delivery_notice': 'delivery_notice delivery_confirmation delivery_notification delivered_notification',
 'application_acknowledgment': 'application_acknowledgment application_acknowledgement application_confirmation application_received acknowledgment job_application_confirmation',
 'interview_invitation': 'interview_invitation interview job_interview_invitation',
 'rejection': 'rejection application_rejection job_rejection',
 'job_offer': 'job_offer offer employment_offer offer_letter employment_offer_letter',
 'verification': 'verification verification_code verification_notice authentication_code',
 'security_notice': 'security_notice security_alert password_reset password_change password_change_confirmation authentication security_notification security authentication_alert security_warning login_alert',
 'academic_notice': 'academic_notice academic_notification',
 'course_notice': 'course_notice course_update lecture_notice lecture_update course_notification course_announcement',
 'assignment': 'assignment assignment_notice assignment_notification assignment_submission',
 'exam': 'exam exam_notice exam_schedule exam_results',
 'promotion': 'promotion advertisement marketing promotional_message promotional_email promotional_announcement',
 'newsletter': 'newsletter digest',
 'subscription': 'subscription subscription_notice',
 'correspondence': 'correspondence conversation personal_correspondence personal_message personal_conversation direct_correspondence',
 'field_report': 'field_report research_report research_note field_research_report',
}
_DOC = {key(alias): name for name, aliases in DOCUMENTS.items() for alias in aliases.split()}
STATES = {
 'applied': 'applied received applied_received application_received application_acknowledged acknowledged submitted',
 'interview': 'interview interview_invitation interview_scheduled',
 'rejected': 'rejected declined not_selected נדחה נדחתה مرفوض تم_الرفض',
 'offer': 'offer offered offer_received job_offer',
 'shipped': 'shipped in_transit dispatched on_its_way',
 'pickup': 'pickup awaiting_pickup ready_for_pickup ready_to_collect ready_for_collection מוכן_לאיסוף جاهز_للاستلام',
 'payment_due': 'payment_due unpaid awaiting_payment due לא_שולם غير_مدفوع مستحق',
 'paid': 'paid payment_received payment_confirmed שולם تم_الدفع مدفوع مدفوعة',
 'refunded': 'refunded refund_completed הוחזר مسترد تم_الاسترداد',
 'ordered': 'ordered order_placed order_confirmed confirmed',
 'returned': 'returned return_completed',
 'accepted': 'accepted offer_accepted',
}
_STATE = {key(alias): name for name, aliases in STATES.items() for alias in aliases.split()}


def document_type(value):
    normalized = key(value)
    if not normalized:
        return None
    if normalized in _DOC:
        return _DOC[normalized]
    # Compound document codes carry an explicit type, not a sender inference.
    words = set(normalized.split('_'))
    for word, kind in (('receipt','receipt'), ('invoice','invoice'), ('bill','invoice'),
                       ('newsletter','newsletter'), ('promotion','promotion'), ('promotional','promotion'),
                       ('shipment','shipment_notice'), ('shipping','shipment_notice')):
        if word in words or word+'s' in words:
            return kind
    if words & {'authentication','verification'} and words & {'code','codes'}:return 'verification'
    return normalized


def status_key(value):
    normalized = key(value)
    return _STATE.get(normalized, normalized)
