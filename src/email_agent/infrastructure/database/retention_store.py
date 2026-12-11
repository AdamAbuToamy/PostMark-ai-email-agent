"""Durable retention examples and exact-body review receipts; no Gmail writes."""
import hashlib
import json
import time
from email_agent.application.retention_review import CONTRACT
from email_agent.application.semantic_organizer import row_fingerprint


def initialize(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS retention_feedback(id INTEGER PRIMARY KEY,account_id TEXT NOT NULL,message_id TEXT NOT NULL,action TEXT NOT NULL,origin TEXT NOT NULL,sender TEXT NOT NULL,subject TEXT NOT NULL,body TEXT NOT NULL,digest TEXT NOT NULL,created_at REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS retention_feedback_account ON retention_feedback(account_id,id);
    CREATE INDEX IF NOT EXISTS retention_feedback_message ON retention_feedback(account_id,message_id,id);
    CREATE INDEX IF NOT EXISTS retention_feedback_sender ON retention_feedback(account_id,lower(sender),id);
    CREATE TABLE IF NOT EXISTS inbox_retention_reviews(account_id TEXT,message_id TEXT,input_fingerprint TEXT NOT NULL,content_digest TEXT NOT NULL,subject TEXT NOT NULL,sender TEXT NOT NULL,headers TEXT NOT NULL,labels TEXT NOT NULL,feedback_revision INTEGER NOT NULL,result TEXT NOT NULL,attempt_id INTEGER,updated_at REAL NOT NULL,PRIMARY KEY(account_id,message_id));
    CREATE TABLE IF NOT EXISTS inbox_retention_retries(account_id TEXT,message_id TEXT,failures INTEGER NOT NULL,due REAL NOT NULL,PRIMARY KEY(account_id,message_id));
    ''')


def record_feedback(db, account, message, action, origin):
    if action not in ('trash','keep') or origin not in ('user','external_labels'): raise ValueError('Invalid retention feedback')
    row=db.execute('''SELECT m.sender,m.subject,b.body_text,c.digest,c.status FROM messages m
        LEFT JOIN message_search_content b USING(account_id,message_id)
        LEFT JOIN message_content_state c USING(account_id,message_id) WHERE m.account_id=? AND m.message_id=?''',(account,message)).fetchone()
    if not row: return
    body=row[2] or ''
    if row[4]!='complete' or hashlib.sha256(body.encode()).hexdigest()!=row[3]: body=''
    digest=hashlib.sha256(body.encode()).hexdigest()
    previous=db.execute('SELECT action,digest FROM retention_feedback WHERE account_id=? AND message_id=? ORDER BY id DESC LIMIT 1',(account,message)).fetchone()
    if previous and tuple(previous)==(action,digest): return
    db.execute('INSERT INTO retention_feedback(account_id,message_id,action,origin,sender,subject,body,digest,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
        (account,message,action,origin,row[0],row[1],body[:2000],digest,time.time()))


def observe_labels(db, account, message, old_labels, labels):
    """Observe transitions only, never bootstrap existing Trash as a preference."""
    if old_labels is None or labels is None: return
    before,after=set(old_labels),set(labels)
    if ('TRASH' in before)==('TRASH' in after): return
    # Ambiguous in-flight app writes are not user feedback. Later reconciliation
    # updates local labels directly; only external sync calls this observer.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='cleanup_items'").fetchone():
        if db.execute("SELECT 1 FROM cleanup_items WHERE account_id=? AND message_id=? AND status IN ('running','uncertain')",(account,message)).fetchone(): return
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='action_previews'").fetchone():
        if db.execute("SELECT 1 FROM action_previews WHERE account_id=? AND status='running'",(account,)).fetchone(): return
    record_feedback(db,account,message,'trash' if 'TRASH' in after else 'keep','external_labels')


def current_receipt(db,account,message):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='inbox_retention_reviews'").fetchone(): return None
    row=db.execute('''SELECT r.result,r.input_fingerprint,r.updated_at FROM inbox_retention_reviews r
        JOIN messages m USING(account_id,message_id) JOIN message_content_state c USING(account_id,message_id)
        LEFT JOIN message_list_headers h USING(account_id,message_id)
        WHERE r.account_id=? AND r.message_id=? AND c.status='complete' AND r.content_digest=c.digest
        AND r.subject=m.subject AND r.sender=m.sender AND r.headers=COALESCE(h.headers,'{}') AND r.labels=m.label_ids
        AND r.feedback_revision=COALESCE((SELECT MAX(id) FROM retention_feedback WHERE account_id=r.account_id),0)''',(account,message)).fetchone()
    if not row: return None
    return dict(json.loads(row[0]),input_fingerprint=row[1],verified_at=row[2])


class RetentionStore:
    def __init__(self,semantic): self.semantic=semantic

    def initialize(self):
        with self.semantic.connect() as db: initialize(db)

    def select(self,account,limit):
        with self.semantic.connect() as db:
            revision=db.execute('SELECT COALESCE(MAX(id),0) FROM retention_feedback WHERE account_id=?',(account,)).fetchone()[0]
            # Balance campaign-labelled and other Inbox mail in each normal
            # batch. Metadata routes review; it never authorizes a Trash write.
            rows=db.execute('''WITH eligible AS (
                SELECT m.message_id,COALESCE(t.failures,0) generation,m.internal_date_ms,
                CASE WHEN EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='CATEGORY_PROMOTIONS') THEN 1 ELSE 0 END campaign_lane,
                CASE WHEN r.message_id IS NULL THEN 0 ELSE 1 END reviewed,
                EXISTS(SELECT 1 FROM retention_feedback x WHERE x.account_id=m.account_id AND lower(x.sender)=lower(m.sender)) known_sender,
                CASE WHEN json_extract(f.payload,'$.retention.action')='trash' THEN 0 ELSE 1 END prior_trash
                FROM messages m
                JOIN message_content_state c USING(account_id,message_id) JOIN cleanup_policy p USING(account_id)
                JOIN message_category_assignments a USING(account_id,message_id)
                LEFT JOIN message_list_headers h USING(account_id,message_id)
                LEFT JOIN semantic_frames f USING(account_id,message_id)
                LEFT JOIN inbox_retention_reviews r USING(account_id,message_id)
                LEFT JOIN inbox_retention_retries t USING(account_id,message_id)
                WHERE m.account_id=? AND p.enabled=1 AND a.source!='manual' AND m.labels_known=1 AND c.status='complete' AND c.characters>0
                AND (p.include_existing=1 OR m.internal_date_ms>p.enabled_at_ms)
                AND EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='INBOX')
                AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM','SENT','DRAFT','STARRED','IMPORTANT','CATEGORY_PERSONAL'))
                AND COALESCE((SELECT f.action FROM retention_feedback f WHERE f.account_id=m.account_id AND f.message_id=m.message_id ORDER BY f.id DESC LIMIT 1),'')!='keep'
                AND COALESCE(t.due,0)<=?
                AND (r.message_id IS NULL OR r.content_digest!=c.digest OR r.subject!=m.subject OR r.sender!=m.sender OR r.headers!=COALESCE(h.headers,'{}') OR r.labels!=m.label_ids OR r.feedback_revision!=?
                  OR (json_extract(r.result,'$.action')='trash' AND r.updated_at<?))
                ), ranked AS (
                    SELECT *,ROW_NUMBER() OVER(PARTITION BY campaign_lane ORDER BY reviewed,known_sender DESC,prior_trash,internal_date_ms DESC,message_id) review_turn FROM eligible
                ) SELECT message_id,generation FROM ranked ORDER BY review_turn,campaign_lane DESC LIMIT ?''',
                (account,time.time(),revision,time.time()-86400,limit)).fetchall()
        loaded=self.semantic.message_rows(account,[r[0] for r in rows]); out=[]
        for id,generation in rows:
            row=loaded.get(id)
            if row and row['content_complete'] and row['body'].strip():
                row.update(retention_generation=generation,retention_feedback_revision=revision);out.append(row)
        return out

    def examples(self,account,rows):
        senders=[r['sender'].casefold() for r in rows]
        with self.semantic.connect() as db:
            latest="SELECT f.* FROM retention_feedback f WHERE f.account_id=? AND f.id=(SELECT MAX(x.id) FROM retention_feedback x WHERE x.account_id=f.account_id AND x.message_id=f.message_id)"
            related=[dict(r) for r in db.execute(latest+" AND lower(f.sender) IN (SELECT value FROM json_each(?)) ORDER BY f.id DESC LIMIT 8",(account,json.dumps(senders)))]
            recent=[dict(r) for r in db.execute(latest+" ORDER BY f.id DESC LIMIT 8",(account,))]
        values={r['id']:r for r in related+recent}
        ordered=sorted(values.values(),key=lambda r:(r['sender'].casefold() not in senders,-r['id']))
        return [dict(id=r['id'],action=r['action'],origin=r['origin'],sender=r['sender'],subject=r['subject'],body=r['body']) for r in ordered if r['body']][:8]

    def defer(self,account,rows):
        with self.semantic.connect() as db,db:
            for row in rows:
                failures=row['retention_generation']+1
                db.execute('INSERT INTO inbox_retention_retries VALUES(?,?,?,?) ON CONFLICT(account_id,message_id) DO UPDATE SET failures=excluded.failures,due=excluded.due',
                    (account,row['message_id'],failures,time.time()+min(3600,60*2**min(failures,6))))

    def save(self,account,row,verdict,attempt_id):
        with self.semantic.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            revision=db.execute('SELECT COALESCE(MAX(id),0) FROM retention_feedback WHERE account_id=?',(account,)).fetchone()[0]
            current=self.semantic.message_row(account,row['message_id'])
            if revision!=row['retention_feedback_revision'] or not current or not current['content_complete'] or row_fingerprint(current)!=row_fingerprint(row) or current['labels']!=row['labels']: return False
            policy=db.execute('SELECT * FROM cleanup_policy WHERE account_id=? AND enabled=1',(account,)).fetchone()
            if not policy: return False
            headers,labels=db.execute('SELECT COALESCE(h.headers,\'{}\'),m.label_ids FROM messages m LEFT JOIN message_list_headers h USING(account_id,message_id) WHERE m.account_id=? AND m.message_id=?',(account,row['message_id'])).fetchone()
            now=time.time()
            db.execute('INSERT OR REPLACE INTO inbox_retention_reviews VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (account,row['message_id'],row_fingerprint(row),row['content_digest'],row['subject'],row['sender'],headers,labels,revision,json.dumps(verdict),attempt_id,now))
            db.execute('DELETE FROM inbox_retention_retries WHERE account_id=? AND message_id=?',(account,row['message_id']))
            if verdict['action']=='trash' and (policy['include_existing'] or row['internal_date_ms']>policy['enabled_at_ms']):
                db.execute("INSERT INTO cleanup_items(account_id,message_id,revision,status) VALUES(?,?,?,'queued') ON CONFLICT(account_id,message_id) DO UPDATE SET revision=excluded.revision,status='queued' WHERE cleanup_items.status IN ('skipped','cancelled','review')",(account,row['message_id'],policy['revision']))
            return True
