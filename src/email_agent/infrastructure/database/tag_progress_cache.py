"""Bounded account progress reuse, valid only with complete revision triggers."""
from collections import OrderedDict
from copy import deepcopy
from pathlib import Path
from threading import Lock

TABLES=('messages','message_category_assignments','message_content_state',
 'message_list_headers','tag_analyses','tag_concepts','tag_navigation_nodes',
 'tag_input_holds','tag_pipeline_policy','organization_rebuilds',
 'history_observations','hybrid_tasks')
_slots=OrderedDict()
_guard=Lock()


def read(db,account,compute):
    # Never publish an uncommitted writer's view to another connection.
    if db.total_changes:return compute()
    expected=['pm_read_'+table+'_'+op for table in TABLES for op in ('insert','update','delete')]
    present=db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name IN ("+','.join('?' for _ in expected)+')',expected).fetchone()[0]
    if present!=len(expected):return compute()
    path=next((r[2] for r in db.execute('PRAGMA database_list') if r[1]=='main'),None)
    if not path:return compute()
    stat=Path(path).stat();key=(path,stat.st_dev,stat.st_ino,account)
    with _guard:
        slot=_slots.get(key)
        if slot is None:
            slot=dict(lock=Lock(),revision=None,value=None);_slots[key]=slot
        _slots.move_to_end(key)
        while len(_slots)>16:_slots.popitem(last=False)
    own=not db.in_transaction
    if own:db.execute('BEGIN')
    try:
        revision=db.execute('SELECT revision FROM organization_read_revisions WHERE account_id=?',(account,)).fetchone()
        if revision is None:return compute()
        with slot['lock']:
            if slot['revision']!=revision[0] or slot['value'] is None:
                value=compute()
                slot.update(revision=revision[0],value=deepcopy(value))
            return deepcopy(slot['value'])
    finally:
        if own:db.rollback()  # End only this helper's read snapshot.
