"""Durable initial-mail lifecycle. No inference, Gmail writes or category rules."""
import json,time,uuid
from email_agent.application.mail_lifecycle import classification_finished

class MailLifecycleStore:
    def __init__(self,organizer_store):
        self.store=organizer_store

    @staticmethod
    def account(account):
        if account not in ("personal","university"):raise ValueError("Unknown account")

    def initialize(self):
        with self.store.connect() as db,db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS organization_rebuilds(account_id TEXT PRIMARY KEY,id TEXT NOT NULL,started_at REAL NOT NULL,status TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS mailbox_baselines(
                    id TEXT PRIMARY KEY,account_id TEXT NOT NULL,state TEXT NOT NULL,
                    started_at REAL NOT NULL,completed_at REAL,recent_cutoff_ms INTEGER);
                CREATE UNIQUE INDEX IF NOT EXISTS mailbox_one_active_baseline
                    ON mailbox_baselines(account_id) WHERE state='active';
                CREATE TABLE IF NOT EXISTS mailbox_baseline_members(
                    baseline_id TEXT NOT NULL,message_id TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'pending',user_event_floor INTEGER NOT NULL,checked INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(baseline_id,message_id));
                CREATE TABLE IF NOT EXISTS mailbox_lifecycle_audit(
                    id INTEGER PRIMARY KEY,account_id TEXT NOT NULL,baseline_id TEXT NOT NULL,
                    message_id TEXT,event TEXT NOT NULL,detail TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                """)
            if 'recent_cutoff_ms' not in {r[1] for r in db.execute("PRAGMA table_info(mailbox_baselines)")}:
                db.execute("ALTER TABLE mailbox_baselines ADD COLUMN recent_cutoff_ms INTEGER")
    def _begin(self,db,account,recent_cutoff_ms=None):
        id=uuid.uuid4().hex
        db.execute("INSERT INTO mailbox_baselines(id,account_id,state,started_at,completed_at,recent_cutoff_ms) VALUES(?,?,'active',?,NULL,?)",(id,account,time.time(),recent_cutoff_ms))
        db.execute("INSERT INTO mailbox_lifecycle_audit(account_id,baseline_id,event,detail) VALUES(?,?,'baseline_started','{}')",(account,id))
        return id

    def tick(self,account,limit=500):
        self.account(account)
        with self.store.connect() as db,db:
            db.execute("BEGIN IMMEDIATE")
            run=db.execute("SELECT * FROM mailbox_baselines WHERE account_id=? ORDER BY started_at DESC LIMIT 1",(account,)).fetchone()
            if run and run["state"]=="completed":return dict(changed=0,phase="monitoring")
            id=run["id"] if run else self._begin(db,account)
            # Keep enrolling historical discovery and arrivals until the atomic completion.
            floor=db.execute("SELECT COALESCE(MAX(id),0) FROM local_message_state_audit").fetchone()[0]
            db.execute("""INSERT OR IGNORE INTO mailbox_baseline_members(baseline_id,message_id,user_event_floor)
                SELECT ?,message_id,? FROM (SELECT message_id FROM messages WHERE account_id=?
                    UNION SELECT message_id FROM history_observations WHERE account_id=?)""",(id,floor,account,account))
            db.execute("""UPDATE mailbox_baseline_members SET state='excluded' WHERE baseline_id=? AND state='pending'
                AND EXISTS(SELECT 1 FROM messages m,json_each(m.label_ids) l
                WHERE m.account_id=? AND m.message_id=mailbox_baseline_members.message_id AND l.value IN ('TRASH','SPAM'))""",(id,account))
            ids=[r[0] for r in db.execute("""SELECT b.message_id FROM mailbox_baseline_members b
                JOIN message_category_assignments a ON a.account_id=? AND a.message_id=b.message_id
                WHERE b.baseline_id=? AND b.state='pending' AND a.status='classified' AND a.category_id!='other'
                ORDER BY b.checked,b.message_id LIMIT ?""",(account,id,limit))]
            rows={}
            for offset in range(0,len(ids),16):rows.update(self.store.message_rows(account,ids[offset:offset+16]))
            db.executemany("UPDATE mailbox_baseline_members SET checked=checked+1 WHERE baseline_id=? AND message_id=?",[(id,message) for message in ids])
            changed=0
            for message,row in rows.items():
                if not classification_finished(row):continue
                # Do not undo an explicit user state change made since enrollment.
                floor=db.execute("SELECT user_event_floor FROM mailbox_baseline_members WHERE baseline_id=? AND message_id=?",(id,message)).fetchone()[0]
                overridden=db.execute("SELECT 1 FROM local_message_state_audit WHERE account_id=? AND message_id=? AND id>?",(account,message,floor)).fetchone()
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='message_workflow'").fetchone():
                    overridden=overridden or db.execute("SELECT 1 FROM message_workflow WHERE account_id=? AND message_id=? AND source='manual' AND state!='done'",(account,message)).fetchone()
                old=db.execute("SELECT state FROM local_message_state WHERE account_id=? AND message_id=?",(account,message)).fetchone()
                previous=old[0] if old else "new"
                cutoff=run["recent_cutoff_ms"] if run else None
                recent=bool(cutoff is not None and (not row.get("internal_date_ms") or row["internal_date_ms"]>=cutoff))
                target="new" if recent else "done"
                if not overridden and previous!=target:
                    db.execute("""INSERT INTO local_message_state(account_id,message_id,state) VALUES(?,?,?)
                        ON CONFLICT(account_id,message_id) DO UPDATE SET state=excluded.state,updated_at=CURRENT_TIMESTAMP""",(account,message,target))
                    db.execute("INSERT INTO local_message_state_audit(account_id,message_id,previous_state,state) VALUES(?,?,?,?)",(account,message,previous,target))
                    changed+=1
                db.execute("UPDATE mailbox_baseline_members SET state=? WHERE baseline_id=? AND message_id=?",("user_override" if overridden else "recent" if recent else "done",id,message))
                db.execute("INSERT INTO mailbox_lifecycle_audit(account_id,baseline_id,message_id,event,detail) VALUES(?,?,?,'baseline_settled',?)",(account,id,message,json.dumps(dict(previous_state=previous,state=target,recent=recent,user_override=bool(overridden)))))
            pending=db.execute("SELECT COUNT(*) FROM mailbox_baseline_members WHERE baseline_id=? AND state='pending'",(id,)).fetchone()[0]
            history=db.execute("SELECT completed FROM history_progress WHERE account_id=?",(account,)).fetchone()
            legacy=db.execute("SELECT legacy_pages FROM history_observation_runs WHERE account_id=?",(account,)).fetchone()
            delta=db.execute("SELECT next_token,last_success FROM automation_delta WHERE account_id=?",(account,)).fetchone()
            sync=db.execute("SELECT lease FROM sync_runtime WHERE account_id=?",(account,)).fetchone()
            if not pending and history and history[0] and not (legacy and legacy[0]) and delta and not delta[0] and delta[1] and not (sync and sync[0]>time.time()):
                db.execute("UPDATE mailbox_baselines SET state='completed',completed_at=? WHERE id=?",(time.time(),id))
                db.execute("INSERT INTO mailbox_lifecycle_audit(account_id,baseline_id,event,detail) VALUES(?,?,'baseline_completed','{}')",(account,id))
                return dict(changed=changed,phase="monitoring")
            return dict(changed=changed,phase="initial_review",pending=pending)

    def status(self,account):
        self.account(account)
        with self.store.connect() as db,db:
            run=db.execute("SELECT * FROM mailbox_baselines WHERE account_id=? ORDER BY started_at DESC LIMIT 1",(account,)).fetchone()
            if not run:return dict(phase="initial_review",run_id=None,counts={})
            counts=dict(db.execute("SELECT state,COUNT(*) FROM mailbox_baseline_members WHERE baseline_id=? GROUP BY state",(run["id"],)).fetchall())
            return dict(phase="monitoring" if run["state"]=="completed" else "initial_review",run_id=run["id"],counts=counts,completed_at=run["completed_at"])

    def reclassify(self,account,expected_run):
        """New analysis revision; retain current categories, local state and manual decisions."""
        self.account(account)
        with self.store.connect() as db,db:
            db.execute("BEGIN IMMEDIATE")
            run=db.execute("SELECT * FROM mailbox_baselines WHERE account_id=? ORDER BY started_at DESC LIMIT 1",(account,)).fetchone()
            if not run or run["id"]!=expected_run or run["state"]!="completed":
                raise ValueError("A full mailbox review is already in progress or its state changed")
            if db.execute("SELECT 1 FROM hybrid_attempts WHERE account_id=? AND status='running' AND lease_until>?",(account,time.time())).fetchone():
                raise ValueError("Analysis is running; retry when the current requests finish")
            id=self._begin(db,account,int((time.time()-3*86400)*1000))
            db.execute("INSERT OR REPLACE INTO organization_rebuilds VALUES(?,?,?,'active')",(account,id,time.time()))
            db.execute("""INSERT INTO hybrid_tasks(account_id,message_id,content_key,status,reason)
                SELECT m.account_id,m.message_id,COALESCE(c.digest,'missing'),
                    CASE WHEN c.status='complete' THEN 'waiting_cloud' ELSE 'waiting_body' END,'Full mailbox reclassification requested'
                FROM messages m JOIN message_category_assignments a USING(account_id,message_id)
                LEFT JOIN message_content_state c USING(account_id,message_id)
                WHERE m.account_id=? AND a.source!='manual' AND NOT EXISTS(
                    SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))
                ON CONFLICT(account_id,message_id) DO UPDATE SET status=excluded.status,
                    reason=excluded.reason,due=0,lease=0,attempts=0""",(account,))
            return dict(run_id=id,phase="initial_review")
