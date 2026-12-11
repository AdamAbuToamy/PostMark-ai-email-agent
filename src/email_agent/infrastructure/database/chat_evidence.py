"""Account-scoped, read-only bounded evidence for chat."""
import sqlite3
from contextlib import closing


class SQLiteChatEvidence:
    def __init__(self, path, management):
        self.path, self.management = path, management

    def message(self, account, message_id):
        details = self.management.details(account, message_id)
        with closing(sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT substr(c.body_text,1,6000),length(c.body_text),s.status "
                "FROM message_search_content c LEFT JOIN message_content_state s "
                "USING(account_id,message_id) WHERE c.account_id=? AND c.message_id=?",
                (account, message_id)).fetchone()
        return {**{k: details.get(k) for k in (
            "account_id", "message_id", "sender", "subject", "category_id",
            "status", "rule_version", "local_state", "source")},
            "classification_status": details.get("status"),
            "classification_reason": str(details.get("reason") or "")[:1000],
            "body_text": row[0] if row else "",
            "content_available": bool(row and row[0]),
            "body_complete": bool(row and row[2] == "complete" and row[1] <= 6000),
            "truncated": bool(row and row[1] > 6000)}
