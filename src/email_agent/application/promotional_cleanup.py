"""Account-specific future-mail Trash policy. No SQL, SDK, AI or UI dependencies."""
import hashlib
import re
import time
from email_agent.application.mail_retry import retry_seconds
from email.utils import parseaddr
from typing import Protocol, Callable
from email_agent.application.classify_messages import decide
from email_agent.application.gmail_actions import GmailOperations
from email_agent.application.subscriptions import subscription_identity
from email_agent.domain.search_text import normalize_search_text

VERSION = "conservative-ads-v1"
RETENTION_GUARD_VERSION = "current-body-retention-3"
PROTECTED_LABELS = {"IMPORTANT", "STARRED", "SPAM", "TRASH", "SENT", "DRAFT", "CATEGORY_PERSONAL"}
SENSITIVE = re.compile(r"\b(order|purchase|shipping|delivery|refund|return|receipt|invoice|bill|payment|security|password|login|sign.in|verification|authentication|account recovery|account locked|account suspended|new device|one.time code|otp|verify|recovery|reset|application|interview|assessment|employer|university|college|campus|course|tuition|semester|lecture|exam|assignment|career|job)\b|طلب|شراء|فاتور|فواتير|ايصال|دفع|مدفوع|سداد|استرداد|ارجاع|مرتجع|شحن|توصيل|طرد|تتبع|امان|حساب|تحقق|رمز|تاكيد|استعاد|جامع|دراس|محاضر|امتحان|مقرر|تسجيل الدخول|مقابل|وظيف|توظيف|חשבון|תשלום|קבלה|משלוח|הזמנה|החזר|אבטחה|אוניברסיט|קורס|מבחן|סיסמ|ראיון")
ADVERTISING = re.compile(r"\b(sale|discount|coupon|special offer|deals?|shop now|save \d+)\b|تخفيض|خصم|عروض|מבצע|הנחה")


class CleanupStore(Protocol):
    def protection(self, account, message): ...
    def policy(self, account: str) -> dict: ...
    def configure(self, account: str, enabled: bool, mode: str, exclusions: list[str], approved: bool, expected_revision: str | None = None, include_existing: bool = False) -> None: ...
    def ingest(self, account: str) -> None: ...
    def pending(self, account: str, limit: int) -> list[dict]: ...
    def claim(self, account: str, id: str, revision: str, detail: dict) -> bool: ...
    def finish(self, account: str, id: str, status: str, detail: dict) -> None: ...
    def pause(self, account: str, reason: str) -> None: ...
    def history(self, account: str) -> dict: ...
    def item(self, account: str, id: str) -> dict: ...
    def add_exclusion(self, account: str, address: str) -> None: ...
    def acquire(self, account: str) -> str | None: ...
    def release(self, account: str, owner: str) -> None: ...
    def cancellation_status(self, account: str, subscription: str) -> str | None: ...
    def reconsider_future(self,account,id,revision,digest): ...


def advertising_purpose(message,body):
    """Independent current-body proof; transaction verbs alone are not invoices."""
    if not body:return False
    from email_agent.application.local_understanding import understand
    purpose=understand(message,body)
    if purpose:return purpose.category=='promotions' and not purpose.protected
    category,status,reason=decide(message,body)
    words={m.group(0).casefold() for m in SENSITIVE.finditer(normalize_search_text(message.subject+' '+body))}
    return category=='promotions' and status=='classified' and reason=='promotion_signal' and bool(ADVERTISING.search(normalize_search_text(body))) and words<={'order','purchase'}


def retention_content_protected(message, body):
    """Distinguish campaign context from an actual retained record.

    This guard supplements an independently verified retention receipt; it never
    supplies advertising permission or changes the message's classification.
    """
    from email_agent.application.local_understanding import understand
    from email_agent.application.content_understanding import primary_text
    subject=message.subject.casefold()
    transaction_notice=re.search(
        r'\byour\s+(?:\d+\s+)?(?:orders?|packages?|parcels?|shipments?)\b.{0,65}'
        r'\b(?:delivery|shipping|tracking|updates?|confirmed|shipped|delivered|arrived|cancelled|ready)\b',subject)
    identified_shipment=re.search(
        r'\b(?:package|parcel|shipment)\s+#?(?=[a-z0-9-]*\d)[a-z0-9-]{5,}\b.{0,65}'
        r'\b(?:update|status|tracking|delivery|shipped|delivered|arrived|ready)\b',subject)
    participation=re.search(
        r'\b(?:you are enrolled|your (?:enrolment|enrollment|registration) (?:is )?confirmed|'
        r'thank you for registering|registration confirmation|your class schedule|your exam results|your transcript|your tuition payment)\b'
        r'|אישור הרשמה|הרשמתך אושרה|נרשמת בהצלחה|ציוניך|תוצאות הבחינה|תשלום שכר לימוד|تم تسجيلك|تأكيد تسجيلك|نتائج امتحانك',
        subject+' '+primary_text(body))
    if transaction_notice or identified_shipment or participation:return True
    understood=understand(message,body)
    if not understood or not understood.protected:return False
    if understood.reason not in {'explicit_transaction_context','academic_domain_and_subject','identified_recurring_newsletter'}:return True
    if understood.reason in {'academic_domain_and_subject','identified_recurring_newsletter'}:
        # These identify a sender/list context, not retained value. The current
        # independent AI receipt still establishes advertising and confidence;
        # image-only mail cannot be authorized from its subject alone.
        text=re.sub(r'https?://\S+|\[image\]|\[cid:[^\]]+\]',' ',primary_text(body))
        return len(re.findall(r'[^\W\d_]{2,}',text))<8
    # Content-level receipts, shipping events and security facts were checked by
    # understand() before its broad subject-only order-reference fallback.
    # A domain, mailing-list identity or order reference alone is weak context.
    # Require an explicit campaign purpose near the start of the current body;
    # a marketing footer cannot override factual receipts or obligations above.
    campaign=re.search(
        r'\b(?:review|rate)\s+(?:your\s+|the\s+)?(?:orders?|purchases?|products?|items?|experience)\b'
        r'|\b(?:special offer|limited.time offer|exclusive offer|shop now|discount|coupon|sale|free trial|'
        r'upgrade now|join us|register now|enroll now|you(?:\x27re| are) invited|webinar invitation)\b'
        r'|(?:قيّم|قيم|تقييم)\s+(?:طلبك|مشترياتك|تجربتك)|ندعوكم|انضم إلينا|سجل الآن|خصم|عرض خاص'
        r'|(?:דרג|דרגו)\s+(?:את\s+)?(?:ההזמנה|הרכישה|החוויה)|מוזמנים|להרשמה|הצטרפו|מבצע|הנחה|הזמנה לאירוע',
        primary_text(body)[:500])
    return not bool(campaign)


def eligible_ad(message, decision, exclusions, enabled_at_ms, body=None, include_existing=False):
    if message is None:return False,"Message unavailable"
    if message.internal_date_ms <= enabled_at_ms and not include_existing:return False,"Historical mail is excluded"
    sender=parseaddr(message.sender)[1].casefold()
    if sender in exclusions:return False,"Protected sender"
    if message.label_ids is None or set(message.label_ids) & PROTECTED_LABELS:
        return False,"Protected or unknown Gmail labels"
    if decision.get("source")=="manual":return False,"Manual classification protected"
    review=decision.get('retention') or {}
    if review.get('contract')=='inbox-retention-1':
        if review.get('action')!='trash' or type(review.get('confidence')) not in (int,float) or not .98<=review['confidence']<=1 or review.get('protected_value') is not False or not (review.get('advertising') is True or review.get('matching_trash_examples')):
            return False,'Independent AI retention requires review'
        if not body or not body.strip() or not review.get('evidence') or not 0<=time.time()-review.get('verified_at',0)<=86400:
            return False,'Fresh complete-body retention evidence required'
        if 'INBOX' not in message.label_ids:return False,'Message is not in Inbox'
        # Retention approval cannot override independently protected content.
        # Apply the same transaction/sensitivity boundary as the other paths.
        if retention_content_protected(message,body):return False,'Transactional or sensitive evidence protected'
        return True,'Independent current-body retention review: '+str(review.get('reason',''))[:300]
    if include_existing:
        review=decision.get('retention')
        if not isinstance(review,dict) or review.get('action')!='trash' or type(review.get('confidence')) not in (int,float) or not .98<=review['confidence']<=1 or not isinstance(review.get('verified_at'),(int,float)) or not 0<=time.time()-review['verified_at']<=86400 or not review.get('evidence'):
            return False,'Fresh high-confidence AI Trash evidence required'
        if 'INBOX' not in message.label_ids or decision.get('source')!='automatic' or decision.get('status')!='classified':return False,'Inbox classification still requires review'
        if not body or not body.strip():return False,'Complete current-body evidence required'
        from email_agent.application.local_understanding import understand
        understood=understand(message,body)
        if understood and understood.protected:return False,'Transactional or sensitive evidence protected'
        if SENSITIVE.search(normalize_search_text(message.subject+' '+body)) and not advertising_purpose(message,body):return False,'Sensitive correspondence protected'
        if re.search(r'(?:\.edu(?:\.[a-z]{2})?|\.ac\.[a-z]{2})$',sender.split('@')[-1]) or re.match(r'^(re|fw|fwd)\s*:',message.subject,re.I):return False,'Academic or personal correspondence protected'
        headers=dict(message.list_headers or ())
        if 'CATEGORY_PROMOTIONS' not in message.label_ids and not ((headers.get('list-id') or headers.get('list-unsubscribe')) and advertising_purpose(message,body)):
            return False,'Independent promotional metadata required; ordinary correspondence is retained'
        return True,'Current AI-reviewed disposable advertising: '+str(review.get('reason',''))[:300]
    if decision.get("category_id")!="promotions" or decision.get("status")!="classified" or decision.get("source")!="automatic":
        return False,"Not confidently classified advertising"
    subject=normalize_search_text(message.subject)
    academic=bool(re.search(r"(?:\.edu(?:\.[a-z]{2})?|\.ac\.[a-z]{2})$",sender.split("@")[-1]))
    from email_agent.application.local_understanding import understand
    purpose=understand(message,body or '')
    promotional=advertising_purpose(message,body)
    if purpose and purpose.protected:return False,'Transactional or sensitive body evidence protected'
    if (SENSITIVE.search(subject) and not promotional) or academic or re.match(r"^(re|fw|fwd)\s*:",subject):
        return False,"Transactional, academic, personal or sensitive correspondence protected"
    if body is None or not body.strip():return False,'Message content not inspected; retained for content review'
    if body and SENSITIVE.search(normalize_search_text(body)) and not promotional:
        return False,'Sensitive content evidence; retained until its purpose is verified'
    category,status,_=decide(message,body or '')
    if category!="promotions" or status!="classified":return False,"Classification needs review"
    headers=dict(message.list_headers or ())
    list_signal=bool(headers.get("list-id") or headers.get("list-unsubscribe"))
    if not ADVERTISING.search(subject) or not ("CATEGORY_PROMOTIONS" in message.label_ids or list_signal):
        return False,"Insufficient independent advertising signals"
    return True,"Advertising subject, approved automatic Promotions classification and promotional metadata"


class PromotionalCleanup:
    LIMIT=10
    def __init__(self, messages, assignments, store:CleanupStore, provider:Callable[[str],GmailOperations], can_modify:Callable[[str],bool]):
        self.messages,self.assignments,self.store=messages,assignments,store
        self.provider,self.can_modify=provider,can_modify

    @staticmethod
    def validate(account):
        if account not in ("personal","university"):raise ValueError("Unknown account")

    def settings(self,account):
        self.validate(account)
        return {"policy":self.store.policy(account),"history":self.store.history(account),"gmail_modify":bool(self.can_modify(account)),"cycle_limit":self.LIMIT}

    def reconsider(self,account,id):
        """Queue improved evidence only under the existing future-mail policy."""
        self.validate(account);policy=self.store.policy(account)
        if not policy['enabled']:return False
        message=self.messages.get(account,id);decision=self.assignments.message_details(account,id) or {}
        body=self.assignments.cleanup_evidence(account,id)
        allowed,_=eligible_ad(message,decision,policy['exclusions'],policy['enabled_at_ms'],body)
        if not allowed or self.store.protection(account,message,ignore_system=True):return False
        return self.store.reconsider_future(account,id,policy['revision'],hashlib.sha256(body.encode()).hexdigest())

    def configure(self,account,enabled,mode,exclusions,approved,expected_revision=None,include_existing=False):
        self.validate(account)
        if mode not in ("review","automatic") or not isinstance(enabled,bool) or type(include_existing) is not bool:raise ValueError("Invalid cleanup mode")
        if not isinstance(exclusions,list) or len(exclusions)>50 or any(not isinstance(v,str) or not re.fullmatch(r"[^\s@]{1,100}@[^\s@]{1,150}\.[^\s@]{2,50}",v) for v in exclusions):
            raise ValueError("Use up to 50 exact sender email exclusions")
        exclusions=sorted(set(v.casefold() for v in exclusions))
        existing=self.store.policy(account)
        if expected_revision is not None and expected_revision!=existing["revision"]:raise ValueError("Cleanup settings changed; reload before saving")
        if enabled==existing["enabled"] and mode==existing["mode"] and exclusions==existing["exclusions"] and include_existing==bool(existing.get("include_existing")) and not existing["paused_reason"]:
            return self.settings(account)
        if enabled and mode=="automatic":
            if approved is not True:raise ValueError("Confirm automatic Trash and its selected Inbox scope for this exact account")
            if not self.can_modify(account):raise PermissionError("Authorize this account with gmail.modify first; no permission is expanded automatically")
        self.store.configure(account,enabled,mode,exclusions,approved,expected_revision,include_existing)
        return self.settings(account)

    def protect(self,account,id,scope="message"):
        self.validate(account)
        message=self.messages.get(account,id)
        if message is None:raise LookupError("Message not found in this account")
        address=parseaddr(message.sender)[1].casefold()
        if scope=='sender':
            if not re.fullmatch(r"[^\s@]{1,100}@[^\s@]{1,150}\.[^\s@]{2,50}",address):raise ValueError("Sender has no valid address; protect this message instead")
            self.store.add_exclusion(account,address)
        elif scope=='message':self.store.keep_message(account,id)
        else:raise ValueError('Choose this message or the explicitly named exact sender')
        return self.settings(account)

    def _annotation(self,account,message,reason):
        identity,_=subscription_identity(dict(message.list_headers or ()),message.sender)
        id=hashlib.sha256(identity.encode()).hexdigest()[:24]
        return {"reason":reason,"policy_version":VERSION,"subscription_id":id,"subscription_status":self.store.cancellation_status(account,id)}

    def run(self,account):
        self.validate(account)
        if not self.store.policy(account)["enabled"]:return
        owner=self.store.acquire(account)
        if owner is None:return
        try:
            # Retry deadlines throttle readback, never the unresolved-write guard.
            if self.store.has_unresolved(account):
                for item in self.store.pending(account,self.LIMIT):
                    if item['status'] in ('running','uncertain'):self._reconcile(account,item)
                if self.store.has_unresolved(account):
                    self.store.pause(account,"Review the interrupted operation before enabling future cleanup")
                return
            self.store.ingest(account)
            deadline=time.monotonic()+45
            for item in self.store.pending(account,self.LIMIT):
                if time.monotonic()>=deadline:break
                policy=self.store.policy(account)
                if not policy["enabled"]:break
                id=item["message_id"]
                # An interrupted request is reconciled read-only, never submitted twice.
                if item["status"] in ("running","uncertain"):
                    self._reconcile(account,item)
                    if self.store.item(account,id)["status"]!="succeeded":
                        self.store.pause(account,"Review the interrupted operation before enabling future cleanup")
                        break
                    continue
                if item["revision"]!=policy["revision"]:continue
                message=self.messages.get(account,id)
                decision=self.assignments.message_details(account,id) or {}
                evidence=getattr(self.assignments,'cleanup_evidence',self.assignments.cached_evidence)
                allowed,reason=eligible_ad(message,decision,policy["exclusions"],policy["enabled_at_ms"],evidence(account,id),bool(policy.get("include_existing")))
                protected=self.store.protection(account,message,ignore_system=bool(policy.get("include_existing"))) if message else None
                if protected:allowed,reason=False,protected
                if not allowed:
                    observed=[(decision.get("retention") or {}).get("verified_at",0),item.get('detail',{}).get('queued_evidence_at',0)]
                    checked=max(v for v in [0,*observed] if type(v) in (int,float))
                    detail={**item.get('detail',{}),"reason":reason,"retention_verified_at":checked,"retention_guard_version":RETENTION_GUARD_VERSION}
                    # Compare exact source/version tokens rather than rounded
                    # JSON floating timestamps, and retain both proof sources.
                    for kind in ('frame','review'):
                        if 'queued_'+kind+'_at' in detail:detail['retention_'+kind+'_at']=detail['queued_'+kind+'_at']
                    self.store.finish(account,id,"skipped",detail);continue
                detail=self._annotation(account,message,reason)
                detail.update(retention_verified_at=(decision.get('retention') or {}).get('verified_at',0),sender=message.sender,subject=message.subject,operation="trash" if policy["mode"]=="automatic" else "propose_trash",classification={key:decision.get(key) for key in ("category_id","source","status","rule_version")})
                if policy["mode"]=="review":
                    self.store.finish(account,id,"review",detail);continue
                if not self.store.claim(account,id,policy["revision"],detail):continue
                attempted=False
                try:
                    if not self.can_modify(account):raise PermissionError("Missing modify permission")
                    provider=self.provider(account)
                    labels=provider.labels(id)
                    if labels is None:raise ValueError("Unknown remote labels")
                    labels=tuple(labels)
                    if set(labels)&PROTECTED_LABELS:
                        self.store.finish(account,id,"skipped",{**detail,"reason":"Remote labels protected"});continue
                    current=self.store.policy(account)
                    allowed,_=eligible_ad(self.messages.get(account,id),self.assignments.message_details(account,id) or {},current["exclusions"],current["enabled_at_ms"],evidence(account,id),bool(current.get("include_existing")))
                    if self.store.protection(account,self.messages.get(account,id),ignore_system=bool(current.get("include_existing"))):allowed=False
                    if not allowed or not current["enabled"] or current["revision"]!=item["revision"]:
                        self.store.finish(account,id,"skipped",{**detail,"reason":"Policy or classification changed"})
                        if not allowed:self.store.pause(account,"Classification changed during cleanup; review before continuing")
                        continue
                    attempted=True
                    updated=tuple(provider.apply("trash",id,labels))
                    if "TRASH" not in updated:raise ValueError("Trash label not verified")
                    self.messages.update_labels(account,id,updated)
                    self.store.finish(account,id,"succeeded",{**detail,"labels_before":labels,"labels_after":updated,"verification":"authoritative_label_readback"})
                except Exception as exc:
                    if not attempted:
                        if isinstance(exc,PermissionError):
                            self.store.finish(account,id,"failed",{**detail,"reason":"Gmail authorization required before any mutation"})
                            self.store.pause(account,"Gmail authorization required; reconnect before enabling cleanup")
                        else:
                            self.store.finish(account,id,"queued",{**detail,"reason":"Gmail read unavailable before mutation; queued for safe retry","retry_at":time.time()+retry_seconds(exc)})
                        break
                    self.store.finish(account,id,"uncertain",{**detail,"reason":"Provider result requires reconciliation"})
                    self.store.pause(account,"Gmail cleanup paused; review permissions and recent actions")
                    break
        finally:self.store.release(account,owner)

    def _reconcile(self,account,item):
        id=item["message_id"]
        try:
            labels=tuple(self.provider(account).labels(id))
            if "TRASH" in labels:
                self.messages.update_labels(account,id,labels)
                self.store.finish(account,id,"succeeded",{**item.get("detail",{}),"reason":"Existing Trash label reconciled without another write","labels_after":labels,"verification":"authoritative_label_readback"})
            else:self.store.finish(account,id,"uncertain",{**item.get("detail",{}),"reason":"Remote outcome unresolved; no repeat write","retry_at":time.time()+60})
        except Exception as exc:self.store.finish(account,id,"uncertain",{**item.get("detail",{}),"reason":"Readback unavailable; no repeat write","retry_at":time.time()+retry_seconds(exc)})

    def reconcile_pending(self,account):
        """Verify interrupted work without repeating writes or user enablement."""
        policy=self.store.policy(account)
        rows=[row for row in self.store.pending(account,10) if row['status'] in ('running','uncertain')][:2]
        if not rows:return
        owner=self.store.acquire(account)
        if owner is None:return
        try:
            for item in rows:self._reconcile(account,item)
            self.store.resume_verified(account,policy['revision'])
        finally:self.store.release(account,owner)

    def reconcile(self,account,id):
        self.validate(account)
        item=self.store.item(account,id)
        if item["status"] not in ("running","uncertain"):return self.settings(account)
        owner=self.store.acquire(account)
        if owner is None:raise ValueError("Cleanup is running; wait for its result")
        try:self._reconcile(account,item)
        finally:self.store.release(account,owner)
        return self.settings(account)
