"""Read-only evidence that a restored mailbox resumes without replacing saved readings.

The checkpoint contains opaque ID hashes and counters, never message text or tokens.
Keep checkpoint files in private runtime storage, outside Git.
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from server_transfer_audit import audit
from email_agent.infrastructure.database.tag_store import assignment_proof_sql
from email_agent.infrastructure.private_files import make_private


def identity(account, message):
    return hashlib.sha256(json.dumps([account, message]).encode()).hexdigest()


def checkpoint(root):
    root = Path(root).resolve()
    with closing(sqlite3.connect((root / 'data/email_agent.db').as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        proof = assignment_proof_sql(db)
        complete = {identity(a, m): {'attempt_id': attempt, 'input_fingerprint': fingerprint}
                    for a, m, attempt, fingerprint in db.execute(
            'SELECT a.account_id,a.message_id,x.attempt_id,x.input_fingerprint '
            'FROM message_category_assignments a JOIN tag_analyses x USING(account_id,message_id) '
            "WHERE a.source!='manual' AND a.status='classified' AND a.category_id!='other' AND " + proof)}
        latest = db.execute('SELECT COALESCE(MAX(id),0) FROM hybrid_attempts').fetchone()[0]
    return {'version': 1, 'audit': audit(root), 'completed': complete, 'latest_attempt_id': latest}


def compare(root, baseline):
    current = checkpoint(root)
    with closing(sqlite3.connect((Path(root).resolve() / 'data/email_agent.db').as_uri() + '?mode=ro', uri=True)) as db:
        analyses = {identity(a, m): (attempt, fingerprint) for a, m, attempt, fingerprint in db.execute(
            'SELECT account_id,message_id,attempt_id,input_fingerprint FROM tag_analyses')}
        attempts, returned = db.execute("SELECT COUNT(*),COALESCE(SUM(status='done'),0) FROM hybrid_attempts WHERE id>?",
                                        (baseline['latest_attempt_id'],)).fetchone()
    missing = duplicates = changed_inputs = 0
    for key, old in baseline['completed'].items():
        row = analyses.get(key)
        if row is None:
            missing += 1
        elif row[1] != old['input_fingerprint']:
            changed_inputs += 1
        elif row[0] != old['attempt_id']:
            duplicates += 1
    before = baseline['audit']['databases']['email_agent.db']['progress']
    after = current['audit']['databases']['email_agent.db']['progress']
    return {'preserved_completed_readings': len(baseline['completed']) - missing,
            'missing_saved_readings': missing, 'repeated_unchanged_readings': duplicates,
            'changed_inputs': changed_inputs,
            'new_inference_requests': attempts, 'returned_inference_requests': returned,
            'progress': {a: {'organized_before': before[a]['organized'], 'organized_after': after[a]['organized'],
                'analyzed_before': before[a]['review']['analyzed'], 'analyzed_after': after[a]['review']['analyzed'],
                'same_review': before[a]['review']['review_id'] == after[a]['review']['review_id']} for a in before}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('capture', 'compare'))
    parser.add_argument('--root', type=Path, default=Path('/app'))
    parser.add_argument('--checkpoint', type=Path, required=True)
    args = parser.parse_args()
    if args.action == 'capture':
        result = checkpoint(args.root)
        # Exclusive creation prevents accidentally replacing the pre-activation proof.
        with args.checkpoint.open('x', encoding='utf-8') as stream:
            make_private(args.checkpoint)
            json.dump(result, stream, sort_keys=True)
        print(json.dumps({'completed_readings': len(result['completed']), 'saved': True}))
    else:
        result = compare(args.root, json.loads(args.checkpoint.read_text()))
        print(json.dumps(result, sort_keys=True))
        if result['missing_saved_readings'] or result['repeated_unchanged_readings'] or not all(
                p['same_review'] for p in result['progress'].values()):
            raise SystemExit(1)


if __name__ == '__main__':
    main()
