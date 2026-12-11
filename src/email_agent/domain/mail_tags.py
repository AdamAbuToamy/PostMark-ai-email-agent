"""Generic tag evidence and a single, bounded navigation path per message."""
from collections import Counter
from dataclasses import dataclass

MIN_SUPPORT=3
@dataclass(frozen=True)
class TaggedMessage:
    message_id:str
    root:str
    relationship:str|None=None
    purpose:str|None=None

def supported_paths(messages:list[TaggedMessage],minimum:int=MIN_SUPPORT,*,published:frozenset[tuple[str,...]]=frozenset())->dict[str,tuple[str,...]]:
    """Counts choose supported structure; labels never choose mail membership.

    AI supplies root and primary tag identities. Repeated messages cannot inflate
    support. Purpose counts are scoped by their actual relationship parent.
    """
    if minimum<3:raise ValueError('At least three independent messages are required')
    unique={m.message_id:m for m in messages}
    if len(unique)!=len(messages):raise ValueError('Duplicate message evidence')
    rel=Counter((m.root,m.relationship) for m in messages if m.relationship)
    leaf=Counter((m.root,m.relationship,m.purpose) for m in messages if m.relationship and m.purpose)
    direct=Counter((m.root,m.purpose) for m in messages if not m.relationship and m.purpose)
    out={}
    for m in messages:
        path=(m.root,)
        if m.relationship and (rel[m.root,m.relationship]>=minimum or (m.root,m.relationship) in published):
            path+=(m.relationship,)
            if m.purpose and (leaf[m.root,m.relationship,m.purpose]>=minimum or (m.root,m.relationship,m.purpose) in published):path+=(m.purpose,)
        elif not m.relationship and m.purpose and (direct[m.root,m.purpose]>=minimum or (m.root,m.purpose) in published):
            path+=(m.purpose,)
        out[m.message_id]=path
    return out
