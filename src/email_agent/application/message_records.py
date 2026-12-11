"""Grounded independent domain records; no provider, sender-name or URL actions."""
import re,hashlib,json
from urllib.parse import urlsplit
from email_agent.application.message_text import current_text
from email_agent.application.job_evidence import employment_evidence
from email_agent.application.payment_evidence import payment_state
from email_agent.domain.canonical_taxonomy import primary_id

def _one(pattern,text):
    values={m.group(1).strip() for m in re.finditer(pattern,text,re.I)}
    return next(iter(values)) if len(values)==1 else None

def records(row,frame):
    if not row.get('content_complete') or not frame.get('understood') or frame.get('analysis_reason'):return []
    text=current_text(row.get('body',''));attrs=frame.get('attributes') or {}
    if isinstance(attrs,list):attrs={a['key']:a['value'] for a in attrs}
    def grounded(key):
        value=attrs.get(key)
        return value if isinstance(value,str) and value.strip() and re.search(r'(?<!\w)'+re.escape(value)+r'(?!\w)',text,re.I) is not None else None
    from email_agent.domain.semantic_family import semantic_family
    # Domain records describe verified document facts, independent of sidebar
    # labels. This never assigns a message to a navigation category.
    category=semantic_family(frame,verified_only=True) or primary_id((frame.get('dimensions') or {}).get('primary_category')) or primary_id(frame.get('suggested_category_id')) or primary_id(frame.get('category_hint'))
    entity=frame.get('entity');entity=entity if isinstance(entity,str) and entity.casefold() in text.casefold() else None
    source=dict(message_id=row['message_id'],provider=frame.get('provider',frame.get('source')),model=frame.get('model'),input_fingerprint=row.get('input_fingerprint'))
    result=[]
    if category=='finance':
        invoice=grounded('invoice_number') or _one(r'(?:invoice|bill|חשבונית|فاتورة)\s*(?:number|no\.?|מספר|رقم|#|:)\s*[:：#]?\s*([\w/-]{2,40})',text)
        amount=grounded('amount') or _one(r'(?:amount due|total paid|total|לתשלום|סכום|المبلغ|الإجمالي)\s*[:：]?\s*([0-9]+(?:[.,][0-9]{1,2})?)\b',text)
        currencies={label for label,pattern in [('USD',r'\bUSD\b|\$'),('EUR',r'\bEUR\b|€'),('ILS',r'\bILS\b|₪|ש["״]ח'),('GBP',r'\bGBP\b|£')] if re.search(pattern,text,re.I)}
        currency=grounded('currency') or (next(iter(currencies)) if len(currencies)==1 else None)
        due=grounded('due_date') or _one(r'(?:due date|pay by|לתשלום עד|מועד אחרון|تاريخ الاستحقاق)\s*[:：]?\s*([0-9]{1,4}[-/.][0-9]{1,2}[-/.][0-9]{1,4})',text)
        link=grounded('payment_link');host=None
        if link:
            parsed=urlsplit(link)
            if parsed.scheme=='https' and parsed.hostname and not parsed.username and not parsed.password:
                import ipaddress
                try:ipaddress.ip_address(parsed.hostname)
                except ValueError:
                    if '.' in parsed.hostname and not parsed.hostname.endswith(('.local','.localhost','.internal')):host=parsed.hostname
        fields=dict(provider=entity,document_type=(frame.get('dimensions') or {}).get('document_type'),invoice_number=invoice,amount=amount,currency=currency,due_date=due,payment_status=payment_state('',text),payment_host=host)
        from email.utils import parseaddr
        issuer=parseaddr(row.get('sender',''))[1].rsplit('@',1)[-1].casefold()
        result.append(dict(kind='bill',identity=json.dumps([issuer,invoice]) if invoice else row['message_id'],fields=fields,source=source))
    if category=='career':
        evidence=employment_evidence('',row.get('sender',''),text)
        if evidence:
            ref=grounded('application_id') or _one(r'(?:application|מועמדות|طلب التوظيف)\s*(?:reference|id|number|מספר|رقم|#|:)\s*([\w-]{3,50})',text)
            identity=ref or frame.get('thread_key') or row['message_id']
            fields=dict(employer=entity,position=grounded('position'),application_date=grounded('application_date'),interview_date=grounded('interview_date'),status=evidence.state if evidence.state!='unknown' else None)
            result.append(dict(kind='application',identity=identity,fields=fields,source=source))
    if category=='education':
        course=grounded('course_id') or _one(r'(?:course|קורס|المقرر|رمز المساق)\s*(?:id|code|number|מספר|رقم|:)?\s*([A-Z]{2,8}[- ]?[0-9]{2,6}|[0-9]{4,8})\b',text)
        if course:result.append(dict(kind='academic',identity=course,fields=dict(course_id=course,course_name=grounded('course_name'),assignment_due=grounded('assignment_due'),exam_date=grounded('exam_date'),association='evidenced_identifier'),source=source))
        # Task meaning comes from independently verified model document extraction.
        # No regex or sender rule can create a task.
        document=(frame.get("dimensions") or {}).get("document_type") or frame.get("message_type")
        task_id=grounded("assignment_id");title=grounded("assignment_title")
        if grounded("course_id") and frame.get("document_quality_verified") is True and document=="assignment" and (task_id or title):
            identity=json.dumps([course,task_id or title],ensure_ascii=False)
            result.append(dict(kind="academic_task",identity=identity,
                fields=dict(course_id=course,course_name=grounded("course_name"),assignment_id=task_id,
                    assignment_title=title,assignment_due=grounded("assignment_due")),
                source=source))

    for record in result:
        record['key']=hashlib.sha256(json.dumps([row['account_id'],record['kind'],record['identity']],ensure_ascii=False).encode()).hexdigest()
    return result

def masked_fields(fields):
    return {key:(('…'+value[-4:]) if key in ('invoice_number','application_id','tracking_reference','order_number') and isinstance(value,str) else value) for key,value in fields.items()}

from typing import Protocol
class RecordPort(Protocol):
    def list(self,account:str,kind:str|None=None)->list[dict]: ...
    def record_kind(self,account:str,key:str)->str|None: ...
    def override(self,account:str,key:str,field:str,value:str)->dict: ...
    def course_alias(self,account:str,alias:str,course_id:str,name:str)->dict: ...
    def contact(self,account:str,address:str,name:str)->dict: ...
    def workflow(self,account:str,id:str)->dict: ...
    def set_workflow(self,account:str,id:str,state:str)->dict: ...

class DomainRecords:
    def __init__(self,store:RecordPort):self.store=store
    @staticmethod
    def account(account):
        if account not in ('personal','university'):raise ValueError('Unknown account')
    def list(self,account,kind=None):
        self.account(account)
        if kind not in (None,'bill','application','academic','academic_task'):raise ValueError('Unknown record type')
        return self.store.list(account,kind)
    def override(self,account,key,field,value):
        self.account(account)
        kind=self.store.record_kind(account,key)
        allowed={'application':('status',{'unknown','applied','interview','offer','rejected','accepted'}),'bill':('payment_status',{'unknown','paid','unpaid','overdue'})}
        if kind not in allowed or field!=allowed[kind][0] or value not in allowed[kind][1]:raise ValueError('Invalid explicit record status')
        return self.store.override(account,key,field,value)
    def course_alias(self,account,alias,course_id,name,confirmed):
        self.account(account)
        if confirmed is not True or not all(isinstance(v,str) and 1<=len(v.strip())<=80 and not any(ord(c)<32 for c in v) for v in (alias,course_id,name)):raise ValueError('Confirm explicit course identifiers and names')
        return self.store.course_alias(account,alias.casefold().strip(),course_id.strip(),name.strip())
    def contact(self,account,address,name,confirmed):
        self.account(account)
        from email.utils import parseaddr
        if confirmed is not True or not isinstance(address,str) or parseaddr(address)[1]!=address or not re.fullmatch(r'[^\s@]{1,64}@[^\s@]{1,250}',address) or len(name)>80:raise ValueError('Confirm a valid important contact')
        return self.store.contact(account,address.casefold(),name.strip())

    def workflow(self,account,id):
        self.account(account);return self.store.workflow(account,id)
    def set_workflow(self,account,id,state):
        self.account(account)
        if state not in ('new','needs_reply','waiting_for_response','done','unknown'):raise ValueError('Invalid workflow state')
        return self.store.set_workflow(account,id,state)
