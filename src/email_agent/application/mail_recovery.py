"""Authorized AI-backed Gmail recovery; uncertain writes are never replayed."""
from contextlib import nullcontext
from email_agent.application.mail_retry import retry_seconds
from typing import Protocol


class RecoveryStore(Protocol):
    def candidate(self, account: str) -> dict | None: ...
    def interrupted(self, account: str) -> dict | None: ...
    def claim(self, account: str, candidate: dict) -> bool: ...
    def eligible(self, account: str, candidate: dict) -> bool: ...
    def finish(self, account: str, message: str, status: str, detail: dict) -> None: ...


class MailRecovery:
    def __init__(self, store: RecoveryStore, messages, assignments, provider, protect, operation_lock=None):
        self.store, self.messages, self.assignments = store, messages, assignments
        self.provider, self.protect, self.operation_lock = provider, protect, operation_lock

    def _saved(self, account, id, labels):
        # Keep assignments/history; label readback unlocks ordinary classification.
        self.protect(account, id)
        self.messages.update_labels(account, id, labels)
        self.assignments.resolve_placement(account, id, reason='Gmail Inbox restoration verified under user-authorized AI recovery policy')
        self.store.finish(account, id, 'restored', dict(labels_after=list(labels), verification='gmail_label_readback'))

    def step(self, account):
        candidate = self.store.interrupted(account) or self.store.candidate(account)
        if not candidate:
            return None
        try:
            with self.operation_lock(account) if self.operation_lock else nullcontext():
                remote = self.provider(account)
                id = candidate['message_id']
                if candidate.get('interrupted'):
                    labels = remote.labels(id)
                    if labels is not None and 'INBOX' in labels and not set(labels) & {'SPAM', 'TRASH'}:
                        self._saved(account, id, labels)
                        return dict(status='mailbox_restored', accepted=0, progress=True)
                    self.store.finish(account, id, 'needs_review', dict(reason='Uncertain prior attempt; no automatic write retry'))
                    return None
                if not self.store.claim(account, candidate):
                    return None
                # A durable claim precedes every mutation. Interrupted claims
                # enter read-only reconciliation, never a second remote write.
                attempted=False
                try:
                    labels = remote.labels(id)
                    if labels is None or set(labels) != set(candidate['labels']) or not self.store.eligible(account, candidate):
                        self.store.finish(account, id, 'needs_review', dict(reason='Evidence, policy or Gmail location changed before restoration'))
                        return None
                    attempted=True
                    updated = remote.apply('restore_inbox', id, labels)
                    if updated is None or 'INBOX' not in updated or set(updated) & {'SPAM', 'TRASH'}:
                        raise ValueError('Inbox restoration not verified')
                    self._saved(account, id, updated)
                    return dict(status='mailbox_restored', accepted=0, progress=True)
                except Exception as exc:
                    self.store.finish(account, id, 'uncertain' if attempted else 'retry', dict(reason='Readback required; no automatic write retry' if attempted else 'Gmail read unavailable before any mutation; safe delayed retry', error_kind=type(exc).__name__,retry_after_seconds=retry_seconds(exc)))
                    return None
        except Exception:
            # Fail closed without blocking ordinary classification or enabling OAuth.
            return None