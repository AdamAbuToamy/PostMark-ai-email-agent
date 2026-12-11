"""Dry-run by default. Apply after a backup and draining the existing web worker.

Re-read complete saved bodies locally; correct only unqualified local fulfillment,
retain primary/manual classifications, and keep the existing metadata retry queue.
No Gmail or provider calls. Aggregate output never contains private message text.
"""
import argparse
from collections import Counter
from pathlib import Path
import json
import time
from email_agent.application.literal_mail_facts import repair_fulfillment, VERSION
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application.semantic_mail import SEMANTIC_VERSION
from email_agent.infrastructure.database.semantic_organizer_store import SQLiteSemanticOrganizerStore


def run(store, apply=False):
    counts=Counter();by_account=Counter();changes=Counter()
    with store.connect() as db:
        if apply:
            if db.execute('SELECT 1 FROM automation_accounts WHERE enabled=1 OR sync_enabled=1 LIMIT 1').fetchone():
                raise RuntimeError('Drain automation and back up SQLite before applying this repair')
            if db.execute("SELECT 1 FROM hybrid_attempts WHERE status='running' AND lease_until>? LIMIT 1",(time.time(),)).fetchone():
                raise RuntimeError('An inference is still running; do not interrupt it')
        ids=[tuple(r) for r in db.execute("""SELECT f.account_id,f.message_id FROM semantic_frames f
            JOIN message_category_assignments a USING(account_id,message_id)
            JOIN message_content_state c USING(account_id,message_id) JOIN messages m USING(account_id,message_id)
            WHERE a.source!='manual' AND c.status='complete' AND json_extract(f.payload,'$.status_source')='local'
            AND COALESCE(json_extract(f.payload,'$.workflow_quality_score'),0)<.95
            AND json_extract(f.payload,'$.literal_fulfillment_version') IS NOT ?
            AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='TRASH')
            ORDER BY f.account_id,f.message_id""",(VERSION,))]
    for account,message_id in ids:
        counts['checked']+=1
        row=store.message_row(account,message_id)
        if not row or row['decision']['source']=='manual' or not row['content_complete'] or row.get('input_fingerprint')!=row_fingerprint(row):
            counts['stale_or_manual_skipped']+=1;continue
        frame=row.get('semantic') or {}
        fixed=repair_fulfillment(frame,row['subject'],row['body'])
        if fixed is None:continue
        counts['affected']+=1;by_account[account]+=1
        old=(frame.get('dimensions') or {}).get('workflow_stage') or frame.get('status') or 'unknown'
        new=(fixed.get('dimensions') or {}).get('workflow_stage') or 'unknown'
        changes[f'{old} -> {new}']+=1
        if apply:
            if store.put_frame(row,fixed,SEMANTIC_VERSION):counts['saved']+=1
            if fixed.get('workflow_needs_escalation'):
                with store.connect() as db,db:
                    db.execute("""UPDATE semantic_dimension_reviews SET state='pending',due=0,attempts=0,reason=?
                        WHERE account_id=? AND message_id=? AND dimension='workflow' AND input_fingerprint=?""",
                        (VERSION+': local evidence needs qualified review',account,message_id,row['input_fingerprint']))
            counts['queued_for_qualified_review']+=int(bool(fixed.get('workflow_needs_escalation')))
    return dict(mode='apply' if apply else 'dry_run',counts=dict(counts),accounts=dict(by_account),transitions=dict(changes),extra_ai_calls=0)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--data',type=Path,default=Path('data'))
    args=parser.parse_args()
    print(json.dumps(run(SQLiteSemanticOrganizerStore(args.data/'email_agent.db',args.data/'categories.db'),args.apply),ensure_ascii=False))
