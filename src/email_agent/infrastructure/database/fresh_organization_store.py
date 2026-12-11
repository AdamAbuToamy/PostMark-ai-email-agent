"""Reversible account-local restart; no Gmail or provider operations."""
import json,time,uuid
from email_agent.domain.message_category import MessageCategoryAssignment
from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction

class FreshOrganizationStore:
    def __init__(self,store):self.store=store
    def initialize(self):
        with self.store.connect() as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS organization_rebuilds(account_id TEXT PRIMARY KEY,id TEXT NOT NULL,started_at REAL NOT NULL,status TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS organization_rebuild_before(reset_id TEXT,account_id TEXT,message_id TEXT,assignment TEXT NOT NULL,PRIMARY KEY(reset_id,account_id,message_id))')
            db.execute('CREATE TABLE IF NOT EXISTS taxonomy.account_category_archive(account_id TEXT,category_id TEXT,reset_id TEXT,PRIMARY KEY(account_id,category_id))')
    def start(self,account,*,restart_from=None,include_manual=False,keep_recent_days=None):
        if account not in ('personal','university'):raise ValueError('Unknown account')
        self.initialize()
        if keep_recent_days is not None:
            if type(keep_recent_days) is not int or not 0<=keep_recent_days<=30:raise ValueError('Invalid recent-mail window')
            from email_agent.infrastructure.database.mail_lifecycle_store import MailLifecycleStore
            MailLifecycleStore(self.store).initialize()
        id=uuid.uuid4().hex
        categories=[c['id'] for c in self.store.catalog(account) if c['id']!='other']
        with taxonomy_transaction(self.store.path,self.store.categories) as db:
            existing=db.execute("SELECT * FROM organization_rebuilds WHERE account_id=? AND status='active'",(account,)).fetchone()
            if existing and restart_from is None:return dict(id=existing['id'],already_started=True,reset=0)
            if restart_from is not None and (not existing or existing['id']!=restart_from):raise ValueError('Review changed; a repeated restart cannot reset current progress')
            now=time.time()
            if keep_recent_days is not None:
                db.execute("UPDATE mailbox_baselines SET state='superseded' WHERE account_id=? AND state='active'",(account,))
                db.execute("INSERT INTO mailbox_baselines(id,account_id,state,started_at,recent_cutoff_ms) VALUES(?,?,'active',?,?)",(id,account,now,int((now-keep_recent_days*86400)*1000)))
                db.execute("INSERT INTO mailbox_lifecycle_audit(account_id,baseline_id,event,detail) VALUES(?,?,'fresh_review_started',?)",(account,id,json.dumps(dict(keep_recent_days=keep_recent_days))))
            if db.execute("SELECT 1 FROM hybrid_attempts WHERE account_id=? AND status='running' AND lease_until>?",(account,now)).fetchone():raise ValueError('Finish in-flight inference before restarting organization')
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='tag_batch_leases'").fetchone() and db.execute('SELECT 1 FROM tag_batch_leases WHERE account_id=? AND expires>?',(account,now)).fetchone():raise ValueError('Finish the active tag batch before restarting organization')
            db.execute("INSERT OR REPLACE INTO organization_rebuilds VALUES(?,?,?,'active')",(account,id,now))
            from email_agent.infrastructure.database.tag_store import reset_evidence
            reset_evidence(db,account,id)
            db.executemany('INSERT OR REPLACE INTO taxonomy.account_category_archive VALUES(?,?,?)',[(account,c,id) for c in categories])
            rows=db.execute("SELECT a.* FROM message_category_assignments a JOIN messages m USING(account_id,message_id) WHERE a.account_id=? AND (a.source!='manual' OR ?) AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))",(account,int(include_manual))).fetchall()
            # A fresh review owns a fresh queue, including removal of excluded
            # and orphaned legacy tasks. Immutable request/audit ledgers remain.
            db.execute('DELETE FROM hybrid_tasks WHERE account_id=?',(account,))
            db.execute('DELETE FROM hybrid_escalations WHERE account_id=?',(account,))
            for row in rows:
                message=row['message_id'];before=dict(row)
                db.execute('INSERT INTO organization_rebuild_before VALUES(?,?,?,?)',(id,account,message,json.dumps(before)))
                value=MessageCategoryAssignment(account,message,'other','automatic','needs_review','Fresh local inbox review requested by user','rebuild:'+id)
                if include_manual and before['source']=='manual':
                    SQLiteMessageCategoryRepository._put_in_transaction(db,value,reset_review=id)
                else:
                    SQLiteMessageCategoryRepository._put_in_transaction(db,value)
                saved=db.execute('SELECT payload FROM semantic_frames WHERE account_id=? AND message_id=?',(account,message)).fetchone()
                if saved:
                    frame=json.loads(saved['payload']);old=json.dumps(frame)
                    frame.update(suggested_category_id=None,understood=False,analysis_reason='fresh_review_required')
                    frame.pop('rebuild_id',None)
                    frame.pop('proposed_primary_missing',None);frame.pop('section_proposal_quality_verified',None)
                    for field in ('proposed_section_name','section_fit','navigation_fits','section_unresolved','structure_proof','quality_feedback','fit_rejection_count','navigation_unresolved'):frame.pop(field,None)
                    frame['attributes']={k:v for k,v in (frame.get('attributes') or {}).items() if k not in ('category_name','category_scope','category_kind','category_domain','section_name','section_id')}
                    db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,message,old,json.dumps(frame)))
                    db.execute('UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?',(json.dumps(frame),account,message))
                db.execute("INSERT INTO hybrid_tasks(account_id,message_id,content_key,status,reason) SELECT ?,?,COALESCE(digest,'missing'),CASE WHEN status='complete' THEN 'waiting_cloud' ELSE 'waiting_body' END,'Fresh account-local review' FROM message_content_state WHERE account_id=? AND message_id=? ON CONFLICT(account_id,message_id) DO UPDATE SET status=excluded.status,reason=excluded.reason,due=0,lease=0,attempts=0",(account,message,account,message))
            for table in ('semantic_policies','semantic_content_patterns'):
                db.execute(f'UPDATE {table} SET enabled=0 WHERE account_id=?',(account,))
            db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE account_id=? AND status IN ('suggested','approved','deferred','needs_review')",(account,))
            db.execute('DELETE FROM semantic_dimension_reviews WHERE account_id=?',(account,))
            db.execute('DELETE FROM hybrid_routing WHERE account_id=?',(account,))
            db.execute('DELETE FROM hybrid_scan_cursors WHERE account_id=?',(account,))
            db.execute('DELETE FROM hybrid_group_cursors WHERE account_id=?',(account,))
            db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'fresh_inbox_started',?)",(account,json.dumps(dict(reset_id=id,messages=len(rows),archived_categories=len(categories),previous_review=dict(existing) if existing else None,gmail_changes=0))))
        return dict(id=id,reset=len(rows),archived_categories=len(categories),previous_review=dict(existing) if existing else None,gmail_changes=0)

    def clear_pending_automatic_feedback(self,account,review_id):
        """Finish fresh-review hint isolation without changing assignments or user feedback."""
        from email_agent.infrastructure.database.category_visibility import active_rebuild
        with self.store.connect() as db,db:
            if active_rebuild(db,account)!=review_id:raise ValueError('Fresh review identity changed')
            rows=db.execute("SELECT message_id,payload FROM semantic_frames WHERE account_id=? AND json_extract(payload,'$.analysis_reason')='fresh_review_required' AND json_extract(payload,'$.rebuild_id') IS NULL AND (json_type(payload,'$.quality_feedback') IS NOT NULL OR json_type(payload,'$.fit_rejection_count') IS NOT NULL)",(account,)).fetchall()
            changed=0
            for row in rows:
                frame=json.loads(row['payload'])
                for field in ('quality_feedback','fit_rejection_count','navigation_unresolved'):frame.pop(field,None)
                after=json.dumps(frame)
                updated=db.execute('UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=? AND payload=?',(after,account,row['message_id'],row['payload'])).rowcount
                if updated:
                    db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,row['message_id'],row['payload'],after));changed+=1
            db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'fresh_automatic_feedback_cleared',?)",(account,json.dumps(dict(review_id=review_id,messages=changed))))
        return changed

    def hold(self,account,proposal_id):
        with self.store.connect() as db,db:
            row=db.execute("SELECT payload,status FROM semantic_taxonomy_proposals WHERE account_id=? AND id=?",(account,proposal_id)).fetchone()
            if not row or row['status']!='suggested':return
            plan=json.loads(row['payload'])
            if not plan.get('requires_approval'):return
            for a in plan['assignments']:
                db.execute("UPDATE hybrid_tasks SET status='awaiting_category_approval',reason=?,lease=0,due=0 WHERE account_id=? AND message_id=? AND lease<=? AND EXISTS(SELECT 1 FROM message_category_assignments current WHERE current.account_id=hybrid_tasks.account_id AND current.message_id=hybrid_tasks.message_id AND current.category_id='other' AND current.source!='manual')",('Awaiting category proposal '+proposal_id,account,a['message_id'],time.time()))

    def regroup_pending(self,account,revision='broad-domains-1'):
        """Once per review, reassess unapproved flat proposals as broad domains.

        Preserve published/manual assignments and all old evidence in history.
        The caller drains in-flight requests first; no inference runs here.
        """
        with self.store.connect() as db,db:
            review=db.execute("SELECT id FROM organization_rebuilds WHERE account_id=? AND status='active'",(account,)).fetchone()
            if not review:return dict(messages=0,proposals=0)
            marker=json.dumps(dict(review_id=review['id'],policy=revision))
            if db.execute("SELECT 1 FROM local_organization_audit WHERE account_id=? AND kind='category_granularity_changed' AND json_extract(payload,'$.review_id')=? AND json_extract(payload,'$.policy')=?",(account,review['id'],revision)).fetchone():return dict(messages=0,proposals=0)
            if db.execute("SELECT 1 FROM hybrid_attempts WHERE account_id=? AND status='running' AND lease_until>?",(account,time.time())).fetchone():raise ValueError('Wait for in-flight analysis before regrouping proposals')
            plans=db.execute("SELECT * FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('suggested','deferred') AND json_extract(payload,'$.review_policy')='direct-review-1' AND json_extract(payload,'$.publication_kind')='category' AND COALESCE(json_extract(payload,'$.converted_from_category'),0)=0",(account,)).fetchall()
            names={json.loads(p['payload'])['name'] for p in plans}
            rows=db.execute("SELECT f.* FROM semantic_frames f JOIN message_category_assignments a USING(account_id,message_id) JOIN messages m USING(account_id,message_id) WHERE f.account_id=? AND a.category_id='other' AND a.source!='manual' AND json_extract(f.payload,'$.rebuild_id')=? AND (json_extract(f.payload,'$.attributes.category_name') IN (SELECT value FROM json_each(?)) OR (?='broad-domains-2' AND json_extract(f.payload,'$.review_decision_version')='direct-review-1' AND json_extract(f.payload,'$.attributes.category_domain') IS NULL AND json_extract(f.payload,'$.understood')=1 AND COALESCE(json_extract(f.payload,'$.review_required'),0)=0)) AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))",(account,review['id'],json.dumps(sorted(names)),revision)).fetchall()
            for row in rows:
                frame=json.loads(row['payload']);frame.update(understood=False,analysis_reason='broader_category_requested',regroup_revision=revision)
                after=json.dumps(frame)
                db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,row['message_id'],row['payload'],after))
                db.execute('UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?',(after,account,row['message_id']))
                db.execute("UPDATE hybrid_tasks SET status='waiting_cloud',reason='Reassess broad category and internal group requested by user',due=0,lease=0,attempts=0 WHERE account_id=? AND message_id=?",(account,row['message_id']))
            for plan in plans:
                db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded',proposal_key=? WHERE id=?",(plan['proposal_key']+':'+revision+':'+plan['id'],plan['id']))
                db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'broader_domain_requested',?,?)",(plan['id'],plan['payload'],json.dumps(dict(previous_key=plan['proposal_key'],reason='User requested broad categories and automatic internal groups'))))
            db.execute("DELETE FROM organizer_walk WHERE account_id=? AND (stage LIKE 'purpose:%' OR stage='taxonomy')",(account,))
            db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'category_granularity_changed',?)",(account,marker))
            return dict(messages=len(rows),proposals=len(plans))

    @staticmethod
    def rejected(db,account,message,fingerprint):
        plans=[json.loads(r[0]) for r in db.execute("SELECT payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='dismissed' AND EXISTS(SELECT 1 FROM json_each(payload,'$.assignments') a WHERE json_extract(a.value,'$.message_id')=?) ORDER BY created_at DESC",(account,message))]
        return [dict(name=p['name'],scope=p.get('reason',''),reason='User rejected this purpose; do not repeat it with a synonymous or narrower name') for p in plans if p.get('evidence_fingerprints',{}).get(message)==fingerprint]
