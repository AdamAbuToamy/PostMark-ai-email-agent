"""Explicit local reset with verified SQLite backups. No Gmail or AI calls.

Stop web/sync/organizer writers before --execute. Recovery files stay private
on disk under .runtime/maintenance; never copy only a live SQLite main file.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sqlite3,hashlib
from contextlib import closing
from email_agent.infrastructure.database.semantic_organizer_store import SQLiteSemanticOrganizerStore
from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
from email_agent.infrastructure.database.control_center_store import SQLiteControlCenterStore
from email_agent.infrastructure.database.continuous_store import ContinuousStore
from email_agent.infrastructure.database.message_repository import SQLiteMessageRepository

def logical_digest(path):
    digest=hashlib.sha256()
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Recovery database integrity failed')
        for statement in db.iterdump():digest.update(statement.encode())
    return digest.hexdigest()

def capture_recovery(root,destination,registry):
    """Resume only our registered, unchanged pre-reset captures; never adopt legacy files."""
    from email_agent.infrastructure.database.snapshot_registry import checksum,identity
    records=[]
    known=registry.records()
    for source in sorted((root/'data').glob('*.db')):
        target=destination/source.name
        if target.exists():
            matches=[r for r in known if r.get('owner')=='restart_model_review' and r.get('operation')==str(destination) and r.get('path')==str(target)]
            if len(matches)!=1 or target.is_symlink():raise ValueError('Existing recovery file is not registered to this operation')
            record=matches[0]
            if record['state']!='captured' or record['identity']!=identity(target) or record['sha256']!=checksum(target):raise ValueError('Recovery capture changed')
            if logical_digest(source)!=logical_digest(target):raise ValueError('Live state changed; preserve checkpoint and investigate before restarting')
        else:
            record=registry.capture(source,'restart_model_review',str(destination),destination=target)
        records.append(record)
        print(json.dumps(dict(recovery_file=source.name,state=record['state'])),flush=True)
        (destination/'manifest.json').write_text(json.dumps({Path(r['path']).name:r for r in records},indent=2))
    return records

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--include-manual',action='store_true',help='Explicitly include manual assignments; decisions remain in history')
    parser.add_argument('--keep-recent-days',type=int,default=3)
    parser.add_argument('--resume-recovery',type=Path)
    args=parser.parse_args()
    if not 0<=args.keep_recent_days<=30:parser.error('Recent-mail window must be 0-30 days')
    root=Path(__file__).resolve().parents[1]
    store=SQLiteSemanticOrganizerStore(root/'data/email_agent.db',root/'data/categories.db')
    accounts=('personal','university')
    print(json.dumps({'before':{a:len(store.catalog(a)) for a in accounts}}))
    if not args.execute:return
    for service in ('email-agent-web.service','email-agent-organizer.service','email-agent-sync.service'):
        if subprocess.run(['systemctl','is-active','--quiet',service]).returncode==0:
            raise RuntimeError('Stop all application writers before resetting: '+service)
    os.umask(0o077)
    destination=(args.resume_recovery.resolve() if args.resume_recovery else root/'.runtime/maintenance'/('model-review-reset-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')))
    if not destination.is_relative_to((root/'.runtime/maintenance').resolve()) or destination.is_symlink():raise ValueError('Recovery must stay in private maintenance storage')
    if (destination/'result.json').exists():raise ValueError('This restart already completed; do not reset its new progress')
    destination.mkdir(mode=0o700,parents=True,exist_ok=bool(args.resume_recovery))
    kind=subprocess.check_output(['findmnt','-T',str(destination),'-no','FSTYPE'],text=True).strip()
    if kind in ('tmpfs','ramfs'):raise RuntimeError('Recovery storage must be disk-backed')
    from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry
    registry=SnapshotRegistry(root)
    records=capture_recovery(root,destination,registry)
    (destination/'manifest.json').write_text(json.dumps({Path(record['path']).name:record for record in records},indent=2))
    fresh=FreshOrganizationStore(store)
    results={}
    for account in accounts:
        previous=store.rebuild(account)
        results[account]=fresh.start(account,restart_from=previous,include_manual=args.include_manual,keep_recent_days=args.keep_recent_days)
    messages=SQLiteMessageRepository(root/'data/email_agent.db')
    controls=SQLiteControlCenterStore(ContinuousStore(root/'data/email_agent.db',messages))
    for account in accounts:
        review=controls.progress(account)['review']
        active=[c['id'] for c in store.catalog(account) if c['id']!='other']
        if active or review['analyzed'] or review['assigned']:
            raise RuntimeError('Reset did not reach zero for '+account)
        results[account]['verified_zero']=review
    result={'backup':str(destination),'accounts':results,'external_calls':0}
    (destination/'result.json').write_text(json.dumps(result,indent=2))
    registry.finalize([record['id'] for record in records])
    try:registry.retain()
    except (ValueError,OSError) as exc:
        import warnings
        warnings.warn('Recovery retention deferred; backups preserved: '+str(exc),RuntimeWarning)
    print(json.dumps(result))
if __name__=='__main__':main()
