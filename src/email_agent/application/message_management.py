"""Local mailbox policy; no provider writes or AI calls."""
import re
from typing import Protocol

from email_agent.application.category_registry import CategoryRegistry
from email_agent.application.classify_messages import ClassifyMessages, MessageStore


class MailboxStore(Protocol):
    def mailbox(self, account_id: str, category: str, state: str, search: str,
                sort: str, offset: int, limit: int, section: str = 'all',category_ids:list[str]|None=None,workflow:str='all',outcome:str='all',document:str='all',topic:str='all') -> dict: ...
    def category_counts(self, account_id: str) -> dict[str, dict]: ...
    def set_local_state(self, account_id: str, message_id: str, state: str) -> None: ...
    def message_details(self, account_id: str, message_id: str) -> dict | None: ...


def mailbox_location(labels):
    if "TRASH" in (labels or ()):
        return "In Trash"
    if "SPAM" in (labels or ()):
        return "In Spam"
    return None


def order_notice(subject: str) -> str | None:
    """Describe explicit email subject evidence, never infer parcel tracking."""
    subject = subject.casefold()
    # Negative and uncertain wording must not become a fulfillment indicator.
    if re.search(r"\b(not|failed|unable|delay|delayed|pending|expected|estimated|will|scheduled|cancelled|canceled|reversed)\b|\?", subject):
        return None
    patterns = (
        (r"\b(?:your (?:order|package|parcel)(?: #?[\w-]*\d[\w-]*)? (?:(?:has been|was|is) )?delivered|delivery confirmation)\b", "Delivery confirmation"),
        (r"\b(?:your (?:order|package|parcel)(?: #?[\w-]*\d[\w-]*)? (?:(?:has been|has|was|is) )?shipped|shipping confirmation)\b", "Shipping confirmation"),
        (r"\brefund (?:issued|processed|confirmed)\b", "Refund update"),
        (r"\bpayment (?:received|confirmed|successful)\b", "Payment confirmation"),
    )
    return next((label for pattern, label in patterns if re.search(pattern, subject)), None)


class MessageManagement:
    def __init__(self, messages: MessageStore, store: MailboxStore,
                 registry: CategoryRegistry, classifier: ClassifyMessages):
        self.messages, self.store = messages, store
        self.registry, self.classifier = registry, classifier

    @staticmethod
    def validate_account(account_id: str) -> None:
        if account_id not in ("personal", "university"):
            raise ValueError("Unknown account")

    def categories(self, account_id: str) -> list[dict]:
        self.validate_account(account_id)
        counts = self.store.category_counts(account_id)
        catalog=self.registry.categories(account_id)
        from email_agent.domain.navigation import descendant_index
        descendants=descendant_index(catalog)
        result=[]
        for category in catalog:
            if category['source'] not in ('system','approved'):continue
            ids=descendants.get(category['id']) or [category['id']]
            result.append({**category,'counts':{key:sum(counts.get(id,{}).get(key,0) for id in ids) for key in ('new','done','all')}})
        return result

    def mailbox(self, account_id: str, category: str, state: str = "new",
                search: str = "", sort: str = "newest", offset: int = 0,
                limit: int = 50, section: str = 'all',workflow: str = 'all',outcome: str = 'all',document: str = 'all',topic: str = 'all') -> dict:
        self.validate_account(account_id)
        category=self.registry.resolve(category)
        catalog=self.registry.categories(account_id)
        if category not in {c["id"] for c in catalog}:
            raise ValueError("Category is not active")
        if state not in ("new", "done", "all") or sort not in ("newest", "oldest"):
            raise ValueError("Invalid mailbox filter")
        if len(search) > 200 or offset < 0 or not 1 <= limit <= 100:
            raise ValueError("Invalid mailbox bounds")
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,49}', section):
            raise ValueError('Invalid category section')
        from email_agent.domain.navigation import ancestry,descendant_ids
        children=[c for c in catalog if c.get('parent_id')==category and c.get('publication_state')=='published']
        node=next(c for c in catalog if c['id']==category)
        path=ancestry(category,catalog)
        if workflow not in ('all','new','needs_reply','waiting_for_response','done','unknown') or any(not re.fullmatch(r'[\w]{1,80}',value) for value in (outcome,document,topic)):raise ValueError('Invalid independent status filter')
        if path or category=='other' and node.get('review_inbox'):
            if section not in {'all','unresolved',*[c['id'] for c in children]} and not re.fullmatch(r'group_[a-f0-9]{16}',section):raise ValueError('Section does not belong to this category')
            ids=descendant_ids(category,catalog) or [category]
            # A branch filter includes its descendants. Every assignment is
            # selected once; parent counts are subtree views, not duplicates.
            branch=next((c for c in children if c['id']==section),None)
            selected_ids=descendant_ids(branch['id'],catalog) if branch else ids
            result=self.store.mailbox(account_id,category,state,search.strip(),sort,offset,limit,
                'all' if branch else section,category_ids=selected_ids,workflow=workflow,outcome=outcome,document=document,topic=topic)
            counts=self.store.category_counts(account_id)
            result['published_sections']=[dict(id=c['id'],name=c['name'],icon_key=c['icon_key'],
                count=sum(counts.get(id,{}).get('all',0) for id in descendant_ids(c['id'],catalog)),
                child_count=sum(n.get('parent_id')==c['id'] and n.get('publication_state')=='published' for n in catalog)) for c in children]
            result['navigation_path']=[dict(id=c['id'],name=c['name']) for c in path]
        elif node.get('kind')=='legacy':
            result=self.store.mailbox(account_id,category,state,search.strip(),sort,offset,limit,section,category_ids=[category],workflow=workflow,outcome=outcome,document=document,topic=topic)
        else:
            result=self.store.mailbox(account_id,category,state,search.strip(),sort,offset,limit,section)
        # The selector at each level shows only immediate branches; physical
        # leaf IDs stay on messages, and cannot leak into an invalid parent filter.
        if path and result.get("sections"):
            grouped={}
            for entry in result["sections"]:
                entry_path=ancestry(entry["id"],catalog)
                positions=[i for i,n in enumerate(entry_path) if n["id"]==category]
                branch=entry_path[positions[0]+1]["id"] if positions and positions[0]+1<len(entry_path) else entry["id"]
                value=grouped.setdefault(branch,dict(entry,id=branch,count=0))
                value["count"]+=entry["count"]
            result["sections"]=list(grouped.values())
        names={c['id']:c['name'] for c in catalog}
        for item in result.get('sections',[]):item['name']=names.get(item['id'],item['name'])
        for item in result["items"]:
            node=next((c for c in catalog if c['id']==item['category_id']),{})
            item_path=ancestry(node.get('id'),catalog)
            item['primary_category_id']=item_path[0]['id'] if item_path else None
            item['section_category_id']=node['id'] if node.get('kind')=='section' else None
            item["gmail_location"] = mailbox_location(item.pop("_labels", None))
            item["order_notice"] = order_notice(item["subject"]) if category == "orders" and item["classification_status"] == "classified" else None
        return result

    def set_status(self, account_id: str, message_id: str, state: str) -> dict:
        self.validate_account(account_id)
        if state not in ("new", "done"):
            raise ValueError("Invalid local message state")
        self._require_message(account_id, message_id)
        self.store.set_local_state(account_id, message_id, state)
        return {"account_id": account_id, "message_id": message_id, "local_state": state}

    def change_category(self, account_id: str, message_id: str, category: str,
                        application_ref: str = "") -> dict:
        self.validate_account(account_id)
        self._require_message(account_id, message_id)
        self.classifier.manual(account_id, message_id, category,
                               "Category selected by user in Postmark", application_ref)
        return self.details(account_id, message_id)

    def details(self, account_id: str, message_id: str) -> dict:
        self.validate_account(account_id)
        message = self._require_message(account_id, message_id)
        result = self.store.message_details(account_id, message_id)
        return {"account_id": account_id, "message_id": message_id,
                "sender": message.sender, "subject": message.subject, "internal_date_ms": message.internal_date_ms,
                "label_ids": message.label_ids, **(result or {"local_state": "new"})}

    def _require_message(self, account_id, message_id):
        message = self.messages.get(account_id, message_id)
        if message is None:
            raise LookupError("Message not found in this account")
        return message
