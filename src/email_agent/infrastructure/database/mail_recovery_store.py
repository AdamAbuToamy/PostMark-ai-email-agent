"""Versioned standing consent and bounded, durable Gmail recovery audit."""
import json
import time
from email_agent.application.excluded_mail_review import VERSION


class MailRecoveryStore:
    DAILY_LIMIT = None  # Continuous user-authorized recovery; provider quotas still apply.

    def __init__(self, semantic):
        self.semantic = semantic

    def initialize(self):
        with self.semantic.connect() as db, db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS mail_recovery_schema(version INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS mail_recovery_policy(account_id TEXT PRIMARY KEY,enabled INTEGER NOT NULL,reference TEXT NOT NULL,enabled_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS mail_recovery_attempts(account_id TEXT,message_id TEXT,input_fingerprint TEXT,review_attempt_id INTEGER,policy_reference TEXT,status TEXT,detail TEXT,created_at REAL,updated_at REAL,next_check REAL,PRIMARY KEY(account_id,message_id));
            CREATE TABLE IF NOT EXISTS mail_recovery_audit(id INTEGER PRIMARY KEY,account_id TEXT,message_id TEXT,event TEXT,detail TEXT,created_at REAL);
            INSERT OR IGNORE INTO mail_recovery_schema VALUES(1);
            """)

    def configure(self, account, enabled, reference):
        if account not in ('personal','university') or type(enabled) is not bool or not isinstance(reference,str) or not reference.strip():
            raise ValueError('Explicit account-bound automatic recovery consent required')
        with self.semantic.connect() as db, db:
            db.execute('INSERT INTO mail_recovery_policy VALUES(?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET enabled=excluded.enabled,reference=excluded.reference,enabled_at=CASE WHEN enabled=1 AND excluded.enabled=1 AND reference=excluded.reference THEN enabled_at ELSE excluded.enabled_at END',(account,int(enabled),reference,time.time()))
            db.execute('INSERT INTO mail_recovery_audit(account_id,event,detail,created_at) VALUES(?,?,?,?)',(account,'policy_changed',json.dumps(dict(enabled=enabled,reference=reference)),time.time()))

    def policy(self, account):
        if account not in ('personal','university'):raise ValueError('Unknown account')
        with self.semantic.connect() as db:
            p=db.execute('SELECT enabled,reference,enabled_at FROM mail_recovery_policy WHERE account_id=?',(account,)).fetchone()
            counts={r[0]:r[1] for r in db.execute('SELECT status,COUNT(*) FROM mail_recovery_attempts WHERE account_id=? GROUP BY status',(account,))}
            budget=db.execute('SELECT requests FROM excluded_review_budget WHERE day=?',(int(time.time()//86400),)).fetchone() if db.execute("SELECT 1 FROM sqlite_master WHERE name='excluded_review_budget'").fetchone() else None
            review_budget=dict(used=budget[0] if budget else 0,limit=None,resumes_at=None)
            return dict(enabled=bool(p and p['enabled']),reference=p['reference'] if p else None,enabled_at=p['enabled_at'] if p else None,daily_limit=self.DAILY_LIMIT,counts=counts,review_budget=review_budget)

    def _candidates(self, db, account, include_claimed=False):
        rows=db.execute("""SELECT x.message_id,x.input_fingerprint,x.attempt_id,x.result,m.label_ids,p.reference
            FROM excluded_mail_reviews x JOIN messages m USING(account_id,message_id)
            JOIN message_content_state c USING(account_id,message_id)
            LEFT JOIN message_list_headers h USING(account_id,message_id)
            JOIN excluded_review_policy e USING(account_id)
            JOIN mail_recovery_policy p USING(account_id)
            WHERE x.account_id=? AND p.enabled=1 AND e.enabled=1 AND c.status='complete' AND m.labels_known=1
            AND x.version=? AND x.updated_at>=?
            AND x.content_digest IS c.digest AND x.subject IS m.subject AND x.sender IS m.sender
            AND x.headers_json IS COALESCE(h.headers,'{}') AND x.labels_json IS m.label_ids
            AND EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('SPAM','TRASH'))
            AND EXISTS(SELECT 1 FROM placement_reviews r WHERE r.account_id=x.account_id AND r.message_id=x.message_id AND r.status='proposed' AND r.reason LIKE 'AI review:%')
            AND NOT EXISTS(SELECT 1 FROM placement_reviews r WHERE r.account_id=x.account_id AND r.message_id=x.message_id AND r.status='dismissed')
            AND NOT EXISTS(SELECT 1 FROM message_category_assignments a WHERE a.account_id=x.account_id AND a.message_id=x.message_id AND a.source='manual')
            ORDER BY x.updated_at DESC,x.message_id""",(account,VERSION,time.time()-86400))
        for row in rows:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='retention_feedback'").fetchone():
                choice=db.execute('SELECT action,origin FROM retention_feedback WHERE account_id=? AND message_id=? ORDER BY id DESC LIMIT 1',(account,row['message_id'])).fetchone()
                if choice and tuple(choice)==('trash','user'):continue
            prior=db.execute('SELECT status,next_check FROM mail_recovery_attempts WHERE account_id=? AND message_id=?',(account,row['message_id'])).fetchone()
            if not include_claimed and prior and not (prior['status']=='retry' and prior['next_check']<=time.time()):continue
            try:result=json.loads(row['result']);labels=json.loads(row['label_ids'])
            except (ValueError,TypeError):continue
            if not isinstance(result,dict) or result.get('restore_recommended') is not True or result.get('auto_restore_eligible') is not True or result.get('risk')!='none':continue
            proof=result.get('evidence')
            if not isinstance(proof,list) or not proof or any(not isinstance(p,dict) or not p.get('source_id') or not p.get('quote') for p in proof):continue
            yield dict(message_id=row['message_id'],fingerprint=row['input_fingerprint'],review_attempt_id=row['attempt_id'],reference=row['reference'],labels=labels,reason=result.get('reason',''))

    def candidate(self, account):
        with self.semantic.connect() as db:
            if self.DAILY_LIMIT is not None and db.execute('SELECT COUNT(*) FROM mail_recovery_attempts WHERE created_at>=?',(int(time.time()//86400)*86400,)).fetchone()[0]>=self.DAILY_LIMIT:return None
            return next(self._candidates(db,account),None)

    def eligible(self, account, candidate):
        with self.semantic.connect() as db:
            return any(r==candidate for r in self._candidates(db,account,True))

    def claim(self, account, candidate):
        with self.semantic.connect() as db, db:
            db.execute('BEGIN IMMEDIATE')
            if self.DAILY_LIMIT is not None and db.execute('SELECT COUNT(*) FROM mail_recovery_attempts WHERE created_at>=?',(int(time.time()//86400)*86400,)).fetchone()[0]>=self.DAILY_LIMIT:return False
            if not any(r==candidate for r in self._candidates(db,account)):return False
            now=time.time()
            changed=db.execute("INSERT OR IGNORE INTO mail_recovery_attempts VALUES(?,?,?,?,?,'claimed',?,?,?,?)",(account,candidate['message_id'],candidate['fingerprint'],candidate['review_attempt_id'],candidate['reference'],json.dumps(dict(reason=candidate['reason'],labels_before=candidate['labels'])),now,now,now+120)).rowcount
            if not changed:
                changed=db.execute("UPDATE mail_recovery_attempts SET status='claimed',input_fingerprint=?,review_attempt_id=?,policy_reference=?,detail=?,updated_at=?,next_check=? WHERE account_id=? AND message_id=? AND status='retry' AND next_check<=?",(candidate['fingerprint'],candidate['review_attempt_id'],candidate['reference'],json.dumps(dict(reason=candidate['reason'],labels_before=candidate['labels'])),now,now+120,account,candidate['message_id'],now)).rowcount
            if changed:db.execute('INSERT INTO mail_recovery_audit(account_id,message_id,event,detail,created_at) VALUES(?,?,?,?,?)',(account,candidate['message_id'],'claimed',json.dumps(candidate),now))
            return bool(changed)

    def interrupted(self, account):
        with self.semantic.connect() as db:
            row=db.execute("SELECT message_id FROM mail_recovery_attempts WHERE account_id=? AND status IN ('claimed','uncertain') AND next_check<=? ORDER BY created_at LIMIT 1",(account,time.time())).fetchone()
            return dict(message_id=row[0],interrupted=True) if row else None

    def finish(self, account, id, status, detail):
        if status not in ('restored','uncertain','needs_review','retry'):raise ValueError('Invalid recovery outcome')
        with self.semantic.connect() as db, db:
            saved=db.execute('SELECT detail FROM mail_recovery_attempts WHERE account_id=? AND message_id=?',(account,id)).fetchone()
            detail={**(json.loads(saved[0]) if saved else {}),**detail}
            if status=='restored':
                db.execute("INSERT INTO hybrid_tasks(account_id,message_id,content_key,status,reason,due,lease) SELECT account_id,message_id,digest,'waiting_cloud','Gmail Inbox recovery: verified important mail',0,0 FROM message_content_state WHERE account_id=? AND message_id=? ON CONFLICT(account_id,message_id) DO UPDATE SET status='waiting_cloud',reason=excluded.reason,due=0,lease=0",(account,id))
            db.execute('UPDATE mail_recovery_attempts SET status=?,detail=?,updated_at=?,next_check=? WHERE account_id=? AND message_id=?',(status,json.dumps(detail),time.time(),time.time()+(detail.get('retry_after_seconds',60) if status=='retry' else 60),account,id))
            db.execute('INSERT INTO mail_recovery_audit(account_id,message_id,event,detail,created_at) VALUES(?,?,?,?,?)',(account,id,status,json.dumps(detail),time.time()))