"""Durable collection reading, account policy and varied full-body selection."""
import json
from email_agent.application.semantic_mail import digest
from email_agent.application.navigation_discovery import VERSION

# Consent to collection-first navigation is independent of its cached prompt
# revision. Upgrading the reader must invalidate readings, not turn it off.
POLICY_VERSION = "collection-navigation-1"

class NavigationDiscoveryStore:
    def initialize_navigation_discovery(self):
        with self.connect() as db,db:
            db.execute("""CREATE TABLE IF NOT EXISTS navigation_discovery_policy(
                account_id TEXT PRIMARY KEY,version TEXT NOT NULL)""")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_frames'").fetchone():
                db.execute("""CREATE INDEX IF NOT EXISTS navigation_unresolved_readings
                    ON semantic_frames(account_id,json_extract(payload,'$.review_required'),
                        json_extract(payload,'$.rebuild_id'),message_id)""")

    def navigation_policy(self,account):
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='navigation_discovery_policy'").fetchone():return False
            row=db.execute("SELECT version FROM navigation_discovery_policy WHERE account_id=?",(account,)).fetchone()
            return bool(row and row[0] in (POLICY_VERSION, VERSION))

    def enable_navigation_discovery(self,account):
        if account not in ("personal","university"):raise ValueError("Unknown account")
        self.initialize_navigation_discovery()
        with self.connect() as db,db:
            db.execute("INSERT OR REPLACE INTO navigation_discovery_policy VALUES(?,?)",(account,POLICY_VERSION))

    @staticmethod
    def navigation_reading_key(account,review):return "navigation-reading:"+digest([VERSION,account,review])

    def discovery_reading(self,account,value=None):
        key=self.navigation_reading_key(account,self.rebuild(account))
        if value is not None:
            self.cache(key,json.dumps(value))
            self.cache("navigation-proof:"+value["request_key"],json.dumps(value))
            return value
        raw=self.cache(key)
        try:saved=json.loads(raw) if raw else None
        except (ValueError,TypeError):return None
        return saved if isinstance(saved,dict) and saved.get("version")==VERSION and saved.get("account")==account else None

    def discovery_sample(self,account):
        # Deterministic time buckets, then round-robin senders; neither is a
        # classification rule. Bodies must be complete and are never clipped.
        with self.connect() as db:
            pending_guard="""
                AND NOT EXISTS(SELECT 1 FROM hybrid_tasks waiting
                    WHERE waiting.account_id=m.account_id AND waiting.message_id=m.message_id
                      AND waiting.status='awaiting_category_approval')""" if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='hybrid_tasks'").fetchone() else ""
            ids=[r[0] for r in db.execute("""
                WITH eligible AS (
                    SELECT m.message_id,m.sender,m.internal_date_ms,
                      CASE WHEN (json_extract(f.payload,'$.review_required')=1 OR json_extract(f.payload,'$.navigation_unresolved')=1)
                           AND json_extract(f.payload,'$.rebuild_id') IS ? THEN 1 ELSE 0 END unresolved,
                      NTILE(6) OVER(ORDER BY m.internal_date_ms,m.message_id) bucket
                    FROM messages m JOIN message_content_state c USING(account_id,message_id)
                    JOIN message_category_assignments a USING(account_id,message_id)
                    LEFT JOIN semantic_frames f USING(account_id,message_id)
                    WHERE m.account_id=? AND c.status='complete' AND a.source!='manual'
                    """+pending_guard+"""
                      AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))
                ), varied AS (
                    SELECT *,ROW_NUMBER() OVER(PARTITION BY bucket,sender ORDER BY internal_date_ms DESC,message_id) sender_position
                    FROM eligible)
                , balanced AS (
                    SELECT *,ROW_NUMBER() OVER(PARTITION BY bucket ORDER BY sender_position,sender,message_id) bucket_position
                    FROM varied)
                SELECT message_id FROM balanced ORDER BY unresolved DESC,bucket_position,bucket,message_id LIMIT 96
                """,(self.rebuild(account),account))]
        rows={}
        for start in range(0,len(ids),16):rows.update(self.message_rows(account,ids[start:start+16]))
        selected=[];size=0
        for id in ids:
            row=rows.get(id)
            if not row or not row["content_complete"] or not row.get("body"):continue
            n=len(row["body"].encode())
            if size+n>95000:continue
            selected.append(row);size+=n
            if len(selected)>=24:break
        # A mailbox with few readable emails may use all of them. Large
        # messages that cannot fit the shared bound remain in their normal queue.
        return selected

    def navigation_candidate_valid(self,account,frame):
        if not self.navigation_policy(account):return True
        marker=frame.get("navigation_reading")
        raw=self.cache("navigation-proof:"+str(marker))
        try:saved=json.loads(raw) if raw else None
        except (ValueError,TypeError):return False
        attrs=frame.get("attributes") or {}
        if not isinstance(saved,dict) or saved.get("account")!=account or saved.get("review_id")!=self.rebuild(account) or marker!=saved.get("request_key"):return False
        return any(c["name"]==attrs.get("category_name") and c["scope"]==attrs.get("category_scope")
            for c in saved.get("candidates",[]))

    def discovery_trigger(self,account):
        with self.connect() as db:
            rows=[tuple(r) for r in db.execute("""SELECT f.message_id,f.input_fingerprint FROM semantic_frames f
                JOIN message_category_assignments a USING(account_id,message_id)
                JOIN messages m USING(account_id,message_id)
                WHERE f.account_id=? AND a.category_id='other' AND a.source!='manual'
                AND (json_extract(f.payload,'$.review_required')=1 OR json_extract(f.payload,'$.navigation_unresolved')=1)
                AND json_extract(f.payload,'$.rebuild_id') IS ?
                AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))
                ORDER BY f.message_id""",(account,self.rebuild(account)))]
        return dict(count=len(rows),fingerprint=digest(rows))

    def discovery_refresh_needed(self,account,reading):
        trigger=self.discovery_trigger(account)
        return trigger["count"]>0 and reading.get("refresh_trigger")!=trigger["fingerprint"]

    def reopen_discovery_unknowns(self,account):
        with self.connect() as db,db:
            rows=db.execute("""SELECT f.message_id,f.payload FROM semantic_frames f
                JOIN message_category_assignments a USING(account_id,message_id)
                WHERE f.account_id=? AND a.category_id='other' AND a.source!='manual'
                AND (json_extract(f.payload,'$.review_required')=1 OR json_extract(f.payload,'$.navigation_unresolved')=1)
                AND json_extract(f.payload,'$.rebuild_id') IS ?""",(account,self.rebuild(account))).fetchall()
            for row in rows:
                frame=json.loads(row["payload"])
                frame.update(understood=False,review_required=False,navigation_unresolved=False,analysis_reason="collection_navigation_refreshed")
                db.execute("INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)",
                    (account,row["message_id"],row["payload"],json.dumps(frame)))
                db.execute("UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?",(json.dumps(frame),account,row["message_id"]))
                db.execute("""UPDATE hybrid_tasks SET status='waiting_cloud',reason='New collection context available',
                    due=0,lease=0,attempts=0 WHERE account_id=? AND message_id=?""",(account,row["message_id"]))

    def defer_previous_navigation_proposals(self,account):
        """Version the unapproved work only; preserve user decisions/assignments."""
        with self.connect() as db,db:
            db.execute("BEGIN IMMEDIATE")
            rows=db.execute("""SELECT id,payload FROM semantic_taxonomy_proposals p
                WHERE account_id=? AND status IN ('suggested','deferred')
                AND json_extract(payload,'$.publication_kind')='category'
                AND json_extract(payload,'$.navigation_reading') IS NULL
                AND NOT EXISTS(SELECT 1 FROM semantic_taxonomy_audit a WHERE a.proposal_id=p.id AND a.action='approved')""",(account,)).fetchall()
            messages=set()
            for row in rows:
                plan=json.loads(row["payload"])
                messages.update(plan.get("evidence_fingerprints",{}))
                db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=?",(row["id"],))
                db.execute("""INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json)
                    VALUES(?,'navigation_policy_replaced',?,?)""",(row["id"],row["payload"],json.dumps(dict(version=VERSION))))
            for message in messages:
                current=db.execute("""SELECT f.payload FROM semantic_frames f JOIN message_category_assignments a USING(account_id,message_id)
                    WHERE f.account_id=? AND f.message_id=? AND a.source!='manual' AND a.category_id='other'""",(account,message)).fetchone()
                if not current:continue
                frame=json.loads(current[0])
                frame.update(understood=False,analysis_reason="collection_navigation_required",
                    quality_feedback="Read the account collection first. Reconsider the broad area; old individual-message root proposals are not authoritative.")
                db.execute("INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)",
                    (account,message,current[0],json.dumps(frame)))
                db.execute("UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?",(json.dumps(frame),account,message))
                db.execute("""UPDATE hybrid_tasks SET status='waiting_cloud',reason='Collection navigation review required',
                    due=0,lease=0,attempts=0 WHERE account_id=? AND message_id=?""",(account,message))
            return dict(proposals=len(rows),messages=len(messages),assignments_changed=0)
