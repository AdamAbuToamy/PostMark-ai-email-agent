"""Durable, bounded review cache; writes proposals, never Gmail or assignments."""
import json,time
from email_agent.application.excluded_mail_review import VERSION
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.domain.message import EmailMessage

class ExcludedReviewStore:
    def __init__(self,semantic,assignments,daily_limit=None):
        if daily_limit is not None and (type(daily_limit) is not int or daily_limit<0):raise ValueError('Invalid review limit')
        self.semantic,self.assignments,self.daily_limit=semantic,assignments,daily_limit
    def initialize(self):
        with self.semantic.connect() as db,db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS excluded_review_versions(version INTEGER PRIMARY KEY);
            INSERT OR IGNORE INTO excluded_review_versions VALUES(1);
            CREATE TABLE IF NOT EXISTS excluded_review_policy(account_id TEXT PRIMARY KEY,enabled INTEGER NOT NULL,reference TEXT NOT NULL,due REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS excluded_review_budget(day INTEGER PRIMARY KEY,requests INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS excluded_review_retries(account_id TEXT,message_id TEXT,content_digest TEXT,failures INTEGER NOT NULL,retry_at REAL NOT NULL,reason TEXT NOT NULL,PRIMARY KEY(account_id,message_id));
            INSERT OR IGNORE INTO excluded_review_versions VALUES(2);
            CREATE TABLE IF NOT EXISTS excluded_mail_reviews(account_id TEXT,message_id TEXT,version TEXT,input_fingerprint TEXT,content_digest TEXT,subject TEXT,sender TEXT,headers_json TEXT,labels_json TEXT,result TEXT,provider TEXT,model TEXT,attempt_id INTEGER,updated_at REAL,PRIMARY KEY(account_id,message_id));
            """)
        from email_agent.infrastructure.database.mail_recovery_store import MailRecoveryStore
        MailRecoveryStore(self.semantic).initialize()
    def configure(self,account,enabled,reference):
        if account not in ('personal','university') or type(enabled) is not bool or not reference:raise ValueError('Explicit account review reference required')
        with self.semantic.connect() as db,db:db.execute('INSERT INTO excluded_review_policy VALUES(?,?,?,0) ON CONFLICT(account_id) DO UPDATE SET enabled=excluded.enabled,reference=excluded.reference',(account,int(enabled),reference))
    def due(self,account):
        with self.semantic.connect() as db:
            p=db.execute('SELECT enabled,due FROM excluded_review_policy WHERE account_id=?',(account,)).fetchone()
            b=db.execute('SELECT requests FROM excluded_review_budget WHERE day=?',(int(time.time()//86400),)).fetchone()
            return bool(p and p['enabled'] and p['due']<=time.time() and (self.daily_limit is None or not b or b[0]<self.daily_limit))
    def reserve(self,account):
        with self.semantic.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            p=db.execute('SELECT enabled,due FROM excluded_review_policy WHERE account_id=?',(account,)).fetchone()
            if not p or not p['enabled'] or p['due']>time.time():return False
            day=int(time.time()//86400)
            db.execute('INSERT OR IGNORE INTO excluded_review_budget VALUES(?,0)',(day,))
            if self.daily_limit is not None and db.execute('SELECT requests FROM excluded_review_budget WHERE day=?',(day,)).fetchone()[0]>=self.daily_limit:return False
            db.execute('UPDATE excluded_review_budget SET requests=requests+1 WHERE day=?',(day,))
            db.execute('UPDATE excluded_review_policy SET due=? WHERE account_id=?',(time.time()+120,account));return True
    def finish_turn(self,account):
        with self.semantic.connect() as db,db:db.execute('UPDATE excluded_review_policy SET due=? WHERE account_id=?',(time.time()+30,account))
    def select(self,account,limit):
        with self.semantic.connect() as db:
            ids=[r[0] for r in db.execute("""SELECT m.message_id FROM messages m JOIN message_content_state c USING(account_id,message_id)
                LEFT JOIN message_list_headers h USING(account_id,message_id) LEFT JOIN excluded_mail_reviews x USING(account_id,message_id) LEFT JOIN mail_recovery_policy p USING(account_id) LEFT JOIN excluded_review_retries retry USING(account_id,message_id)
                WHERE m.account_id=? AND m.labels_known=1 AND c.status='complete'
                AND EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('SPAM','TRASH'))
                AND NOT (COALESCE(retry.content_digest IS c.digest AND retry.retry_at>?,0))
                AND (x.message_id IS NULL OR (p.enabled=1 AND x.updated_at<?) OR x.version!=? OR x.content_digest IS NOT c.digest OR x.subject IS NOT m.subject OR x.sender IS NOT m.sender OR x.headers_json IS NOT COALESCE(h.headers,'{}') OR x.labels_json IS NOT m.label_ids)
                ORDER BY CASE WHEN x.message_id IS NULL THEN 0 WHEN CASE WHEN json_valid(x.result) THEN json_extract(x.result,'$.restore_recommended') ELSE 0 END=1 THEN 0 WHEN x.version!=? THEN 1 ELSE 2 END,x.updated_at,m.internal_date_ms DESC LIMIT ?""",(account,time.time(),time.time()-86400,VERSION,VERSION,max(1,min(6,limit))))]
            generations={r['message_id']:dict(r) for r in db.execute('SELECT message_id,content_digest,failures FROM excluded_review_retries WHERE account_id=?',(account,))}
        loaded=self.semantic.message_rows(account,ids)
        for id,row in loaded.items():
            retry=generations.get(id)
            row['mailbox_retry_generation']=retry['failures'] if retry and retry['content_digest']==row['content_digest'] else 0
        return [loaded[id] for id in ids if id in loaded]
    def defer(self,account,row,reason):
        with self.semantic.connect() as db,db:
            old=db.execute('SELECT failures,content_digest FROM excluded_review_retries WHERE account_id=? AND message_id=?',(account,row['message_id'])).fetchone()
            failures=old['failures']+1 if old and old['content_digest']==row['content_digest'] else 1
            due=time.time()+min(900,60*2**min(4,failures-1))
            db.execute('INSERT OR REPLACE INTO excluded_review_retries VALUES(?,?,?,?,?,?)',(account,row['message_id'],row['content_digest'],failures,due,reason))
            return due
    def save(self,account,row,result,provider=None,model=None,attempt_id=None):
        # Validate input and save cache before publishing the advisory queue row.
        with self.semantic.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            policy=db.execute('SELECT enabled FROM excluded_review_policy WHERE account_id=?',(account,)).fetchone()
            if not policy or not policy[0]:return False
            current=self.semantic.message_row(account,row['message_id'])
            if not current or not current['content_complete'] or row_fingerprint(current)!=row_fingerprint(row) or current['labels']!=row['labels'] or not set(current['labels'] or ())&{'SPAM','TRASH'}:return False
            raw=db.execute('SELECT m.label_ids,h.headers FROM messages m LEFT JOIN message_list_headers h USING(account_id,message_id) WHERE m.account_id=? AND m.message_id=?',(account,row['message_id'])).fetchone()
            db.execute('INSERT OR REPLACE INTO excluded_mail_reviews VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(account,row['message_id'],VERSION,row_fingerprint(row),row['content_digest'],row['subject'],row['sender'],raw['headers'] or '{}',raw['label_ids'],json.dumps(result),provider,model,attempt_id,time.time()))
            db.execute('DELETE FROM excluded_review_retries WHERE account_id=? AND message_id=?',(account,row['message_id']))
            if result['restore_recommended']:
                message=EmailMessage(row['message_id'],account,row['sender'],row['subject'],row['internal_date_ms'],tuple(row['labels']))
                reason='AI review: '+result['reason']
                if result['risk']!='none':reason+=' Sender verification required before any restoration.'
                self.assignments.propose_review_in_transaction(db,message,reason[:500])
            else:
                for prior in db.execute("SELECT id FROM placement_reviews WHERE account_id=? AND message_id=? AND status='proposed' AND reason LIKE 'AI review:%'",(account,row['message_id'])).fetchall():
                    db.execute("UPDATE placement_reviews SET status='superseded' WHERE id=?",(prior[0],))
                    db.execute("INSERT INTO placement_audit(review_id,decision,reason) VALUES(?,'superseded','Current verified AI evidence no longer recommends restoration')",(prior[0],))
        return True
