"""Bounded, input-owned legacy identity rechecks; assignments are preserved."""
import json,time
from email_agent.application.relationship_identity import CONTRACT,REASON
from email_agent.application.tag_analysis import VERSION

def initialize(db):
    db.execute('CREATE TABLE IF NOT EXISTS tag_relationship_rechecks(account_id TEXT,message_id TEXT,input_fingerprint TEXT,relationship_id TEXT,contract TEXT,reason TEXT,created_at REAL,PRIMARY KEY(account_id,message_id,input_fingerprint,relationship_id,contract))')

def queue(store,maximum=64,account=None,message_ids=None):
    from email_agent.infrastructure.database.tag_store import current_evidence
    if account is not None and account not in ('personal','university'):raise ValueError('Unknown account')
    if message_ids is not None and (account is None or not message_ids):return 0
    extra='';args=[VERSION,CONTRACT]
    if account is not None:extra+=' AND x.account_id=?';args.append(account)
    if message_ids is not None:
        extra+=' AND x.message_id IN ('+','.join('?' for _ in message_ids)+')';args.extend(message_ids)
    candidates=[]
    with store.semantic.connect() as db:
        available=max(0,min(maximum,64)-db.execute('SELECT COUNT(*) FROM tag_relationship_rechecks WHERE contract=?',(CONTRACT,)).fetchone()[0])
        if not available:return 0
        for row in db.execute("""SELECT x.account_id,x.message_id,x.input_fingerprint,x.relationship_id,x.intent,c.name,m.evidence
            FROM tag_analyses x JOIN tag_concepts c ON c.account_id=x.account_id AND c.id=x.relationship_id
            JOIN tag_memberships m ON m.account_id=x.account_id AND m.message_id=x.message_id AND m.tag_id=x.relationship_id
            JOIN tag_pipeline_policy p ON p.account_id=x.account_id AND p.enabled=1
            JOIN messages b ON b.account_id=x.account_id AND b.message_id=x.message_id
            JOIN message_content_state cs ON cs.account_id=x.account_id AND cs.message_id=x.message_id
            JOIN message_category_assignments a ON a.account_id=x.account_id AND a.message_id=x.message_id
            LEFT JOIN message_list_headers h ON h.account_id=x.account_id AND h.message_id=x.message_id
            WHERE x.version=? AND x.relationship_name IS NULL AND x.uncertain=0
            AND a.source!='manual' AND cs.status='complete' AND x.content_digest IS cs.digest
            AND x.subject=b.subject AND x.sender=b.sender AND x.headers_json IS COALESCE(h.headers,'{}')
            AND NOT EXISTS(SELECT 1 FROM json_each(b.label_ids) WHERE value IN ('SPAM','TRASH'))
            AND NOT EXISTS(SELECT 1 FROM tag_relationship_rechecks q WHERE q.account_id=x.account_id AND q.message_id=x.message_id AND q.input_fingerprint=x.input_fingerprint AND q.relationship_id=x.relationship_id AND q.contract=?)
            """+extra+" ORDER BY x.updated_at DESC",args):
            candidates.append(dict(row))
            if len(candidates)>=available:break
    count=0
    with store.semantic.connect() as db,db:
        db.execute('BEGIN IMMEDIATE')
        for row in candidates:
            if db.execute('SELECT COUNT(*) FROM tag_relationship_rechecks WHERE contract=?',(CONTRACT,)).fetchone()[0]>=64:break
            current=current_evidence(db,row['account_id'],row['message_id'])
            if not current or current['input_fingerprint']!=row['input_fingerprint'] or current['relationship_id']!=row['relationship_id']:continue
            inserted=db.execute('INSERT OR IGNORE INTO tag_relationship_rechecks VALUES(?,?,?,?,?,?,?)',(row['account_id'],row['message_id'],row['input_fingerprint'],row['relationship_id'],CONTRACT,REASON,time.time())).rowcount
            if not inserted:continue
            before=dict(db.execute('SELECT * FROM tag_analyses WHERE account_id=? AND message_id=?',(row['account_id'],row['message_id'])).fetchone())
            db.execute('INSERT INTO tag_analysis_history(account_id,message_id,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(row['account_id'],row['message_id'],json.dumps(before),json.dumps(dict(relationship_identity_recheck=CONTRACT,reason=REASON,assignments_changed=0)),time.time()))
            db.execute('UPDATE tag_analyses SET version=? WHERE account_id=? AND message_id=?',('scope-pending:'+VERSION,row['account_id'],row['message_id']))
            db.execute("UPDATE hybrid_tasks SET status='waiting_cloud',due=0,lease=0,reason=? WHERE account_id=? AND message_id=?",(REASON,row['account_id'],row['message_id']))
            count+=1
    return count
