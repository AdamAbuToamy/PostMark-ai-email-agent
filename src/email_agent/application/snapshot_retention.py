"""Recovery policy. File and SQLite operations belong to the adapter."""
from dataclasses import dataclass

ACTIVE_OR_REQUIRED="ACTIVE_OR_REQUIRED"
PROTECTED_RECOVERY="PROTECTED_RECOVERY"
VERIFIED_DISPOSABLE="VERIFIED_DISPOSABLE"
UNKNOWN_DO_NOT_TOUCH="UNKNOWN_DO_NOT_TOUCH"

@dataclass(frozen=True)
class RetentionLimits:
    keep_raw: int = 0
    max_bytes: int = 4 * 1024**3
    min_free_bytes: int = 2 * 1024**3
    max_completed_bytes: int = 512 * 1024**2

    def __post_init__(self):
        if self.keep_raw < 0 or self.max_bytes < 1 or self.min_free_bytes < 0 or self.max_completed_bytes < 1:
            raise ValueError("Invalid retention limits")

def category(record, *, active=False, protected=False):
    if active or protected:return ACTIVE_OR_REQUIRED
    if not isinstance(record,dict) or record.get("version")!=1 or not isinstance(record.get("path"),str) or not isinstance(record.get("owner"),str):
        return UNKNOWN_DO_NOT_TOUCH
    if record.get("state") in {"pending","captured","failed","archiving"}:
        return PROTECTED_RECOVERY
    if record.get("state")=="complete" and record.get("verified") is True:
        return PROTECTED_RECOVERY
    if record.get("state") in {"archived","replacement_verified"} and record.get("archive_verified") is True and isinstance(record.get("sha256"),str) and len(record["sha256"])==64:
        return VERIFIED_DISPOSABLE
    return UNKNOWN_DO_NOT_TOUCH

def archive_candidates(records, limits):
    blocked={r.get("operation") or r.get("owner") for r in records
        if r.get("state") not in {"complete","archived"} or r.get("pinned") or r.get("dependencies")}
    completed=sorted((r for r in records if (r.get("operation") or r.get("owner")) not in blocked and r.get("state")=="complete"
        and r.get("verified") is True and not r.get("pinned")
        and not r.get("dependencies")),key=lambda r:r["created_at"],reverse=True)
    groups=[]
    for r in completed:
        key=r.get("operation") or r["owner"]
        if key not in groups:groups.append(key)
    protected=set(groups[:limits.keep_raw])
    return [r for r in completed if (r.get("operation") or r["owner"]) not in protected]
