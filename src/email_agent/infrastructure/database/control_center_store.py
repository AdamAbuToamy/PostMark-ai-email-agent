"""SQLite operational controls; never spawns processes or calls Gmail/AI."""
import time
import json
from email_agent.application.hybrid_ai import PROVIDERS
from email_agent.infrastructure.database.continuous_store import ContinuousStore,organization_predicate


class SQLiteControlCenterStore:
    def __init__(self, continuous: ContinuousStore, activity_registry=None):
        self.work = continuous
        self.activity_registry=activity_registry

    def sync_snapshot(self, account):
        progress = self.work.progress(account)
        with self.work.connect() as db:
            enabled = db.execute('SELECT sync_enabled FROM automation_accounts WHERE account_id=?', (account,)).fetchone()
            runtime = db.execute('SELECT lease,stage FROM sync_runtime WHERE account_id=?', (account,)).fetchone()
            daily_used=db.execute("SELECT COUNT(*) FROM automation_requests WHERE created_at>=date('now')").fetchone()[0]
            retries = db.execute("SELECT COUNT(*) FROM mail_work WHERE account_id=? AND stage IN ('metadata','body') AND status='retry' AND COALESCE(error_kind,'')!='read_budget_wait'", (account,)).fetchone()[0]
            last_read=db.execute("SELECT MAX(t) FROM (SELECT MAX(created_at) t FROM automation_events WHERE account_id=? AND stage IN ('metadata','body') AND status='done' UNION ALL SELECT last_success FROM automation_delta WHERE account_id=?)",(account,account)).fetchone()[0]
            eligible = db.execute("SELECT COUNT(*) FROM mail_work WHERE account_id=? AND stage IN ('metadata','body') AND status='failed' AND attempts<3 AND wire_attempts<6 AND COALESCE(error_kind,'')!='inaccessible'", (account,)).fetchone()[0]
        on = bool(enabled and enabled[0])
        active_lease = bool(runtime and runtime['lease'] > time.time())
        running = active_lease
        stage_names={'body':'Reading message content','metadata':'Reading message details','delta':'Checking new mail','inventory':'Discovering older mail','oauth':'Connecting Gmail'}
        runtime_stage=runtime['stage'] if running else None
        if runtime_stage:runtime_stage=stage_names.get(runtime_stage.split('_')[0],runtime_stage)
        coverage = progress['coverage']
        reason = 'Daily local Gmail read ceiling reached' if daily_used>=self.work.DAILY_READ_LIMIT else coverage['wait_reason']
        reconnect=progress['last_error']=='gmail_reconnect_required'
        if reconnect:reason='Reconnect Gmail to receive new mail'
        next_read=None
        if daily_used>=self.work.DAILY_READ_LIMIT:
            from datetime import datetime,timedelta,timezone
            next_read=(datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)).timestamp()
        running = bool(active_lease and on and not reason)
        state = 'Pausing' if not on and active_lease else 'Paused' if not on else 'Reconnect required' if reconnect else 'Waiting' if reason else 'Syncing' if running else 'Queued' if coverage['bodies_remaining'] or not progress['inventory_complete'] else 'Up to date'
        stage = runtime_stage if running else 'Discovering mail' if not progress['inventory_complete'] else 'Reading message content' if coverage['bodies_remaining'] else 'Monitoring new mail'
        return dict(enabled=on, state=state, running=running, stage=stage, inventory_complete=progress['inventory_complete'],
            discovered=coverage['discovered'], bodies_available=coverage['bodies_available'], bodies_remaining=coverage['bodies_remaining'],
            last_success=last_read, failures=coverage['failed'], retries=retries, retryable=eligible,
            note='Reconnect Gmail; cached email organization continues.' if on and reconnect else 'Waiting for reading capacity; resumes automatically.' if on and reason else 'Finishes the current read before pausing.' if state=='Pausing' else 'The existing worker continues automatically.' if on and state=='Queued' else '',
            diagnostic=reason, next_read_at=next_read, last_run=progress['last_run'],last_error=progress['last_error'])

    def control_sync(self, account, action):
        with self.work.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT sync_enabled FROM automation_accounts WHERE account_id=?',(account,)).fetchone()
            before=bool(row and row[0]); changed=0
            if action in ('resume','pause'):
                value=action=='resume'
                db.execute('INSERT INTO automation_accounts(account_id,enabled,sync_enabled) VALUES(?,0,?) ON CONFLICT(account_id) DO UPDATE SET sync_enabled=excluded.sync_enabled',(account,int(value)))
                changed=int(before!=value)
            else:
                changed=db.execute("UPDATE mail_work SET status='retry',due=0,lease=0 WHERE account_id=? AND stage IN ('metadata','body') AND status='failed' AND attempts<3 AND wire_attempts<6 AND COALESCE(error_kind,'')!='inaccessible'",(account,)).rowcount
            if changed:db.execute("INSERT INTO automation_events(account_id,stage,status,reason) VALUES(?,'sync_control',?,'User control; checkpoints and attempt limits preserved')",(account,action))
        return dict(changed=changed, sync=self.sync_snapshot(account))

    def progress_revision(self,account):
        from email_agent.infrastructure.database.read_revisions import read_revision
        revision=read_revision(self.work.path,account)
        with self.work.connect() as db:
            discovered=db.execute('SELECT COUNT(*) FROM history_observations WHERE account_id=?',(account,)).fetchone()[0]
            activity=db.execute('SELECT MAX(id) FROM hybrid_events WHERE account_id=?',(account,)).fetchone()[0]
        return revision,discovered,activity

    def counters(self, account, *, light=False):
        with self.work.connect() as db:
            new=db.execute("SELECT COUNT(*) FROM messages m LEFT JOIN local_message_state n USING(account_id,message_id) WHERE m.account_id=? AND EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='INBOX') AND COALESCE(n.state,'new')='new'",(account,)).fetchone()[0]
            awaiting=db.execute("SELECT COUNT(DISTINCT message_id) FROM mail_work WHERE account_id=? AND stage='semantic' AND status NOT IN ('done','local_resolved')",(account,)).fetchone()[0]
            cleanup=db.execute("SELECT COUNT(*) FROM cleanup_assessments WHERE account_id=? AND verdict='eligible'",(account,)).fetchone()[0]
            latest=db.execute("SELECT updated_at,source,json_extract(payload,'$.model') model FROM semantic_frames WHERE account_id=? AND source IN ("+','.join('?' for _ in PROVIDERS)+") AND json_extract(payload,'$.understood')=1 AND json_extract(payload,'$.analysis_reason') IS NULL ORDER BY updated_at DESC LIMIT 1",(account,*PROVIDERS)).fetchone()
            verified=db.execute("SELECT updated_at,source,json_extract(payload,'$.model') model FROM semantic_frames WHERE account_id=? AND json_extract(payload,'$.understood')=1 AND json_extract(payload,'$.quality_verified')=1 AND json_extract(payload,'$.analysis_reason') IS NULL AND json_extract(payload,'$.input_coverage.body_complete')=1 ORDER BY updated_at DESC LIMIT 1",(account,)).fetchone()
        result=dict(new_mail=new,awaiting_analysis=awaiting,cleanup_candidates=cleanup,latest_classification=dict(latest) if latest else None,latest_verified_classification=dict(verified) if verified else None)
        result['activity']=self.activity(account,light=light)
        if not light:result['progress']=self.progress(account)
        return result

    def progress(self,account):
        with self.work.connect() as db:
            from email_agent.infrastructure.database.tag_store import enabled,tag_progress
            if enabled(db,account):return tag_progress(db,account)
            from email_agent.domain.document_types import DOCUMENTS,document_type
            # Normalize distinct saved codes once; a Python SQLite callback per
            # message causes GIL contention with concurrent worker/status reads.
            document_codes=[r[0] for r in db.execute("SELECT DISTINCT COALESCE(json_extract(payload,'$.dimensions.document_type'),json_extract(payload,'$.message_type')) FROM semantic_frames WHERE account_id=?",(account,))]
            known_codes=json.dumps([value for value in document_codes if document_type(value) in DOCUMENTS])
            tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            pending_workflow="EXISTS(SELECT 1 FROM semantic_dimension_reviews d WHERE d.account_id=f.account_id AND d.message_id=f.message_id AND d.input_fingerprint=f.input_fingerprint AND d.dimension='workflow' AND d.state='pending')" if 'semantic_dimension_reviews' in tables else '0'
            from email_agent.infrastructure.database.category_visibility import active_rebuild
            rebuild=active_rebuild(db,account)
            db.create_function('current_review',0,lambda:rebuild,deterministic=True)
            # One unique known-message population, including newly indexed delta mail.
            rows=db.execute(f"""WITH ids AS (SELECT message_id FROM history_observations WHERE account_id=? UNION SELECT message_id FROM messages WHERE account_id=?),flags AS MATERIALIZED (
                SELECT i.message_id,c.status='complete' body,
                {organization_predicate(db)} organized,
                t.status='analyzed_other' AND a.category_id='other' retained_other,
                t.status IN ('waiting_cloud','ready_local','local_processing','cloud_processing','failed') AND a.source!='manual' review_pending,
                EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='TRASH') trashed,
                EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='SPAM') spam,
                COALESCE(a.source='manual',0) manual,
                COALESCE(c.status='complete' AND json_extract(f.payload,'$.quality_verified')=1
                    AND (current_review() IS NULL OR json_extract(f.payload,'$.rebuild_id')=current_review())
                    AND ((json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL) OR (json_extract(f.payload,'$.review_decision_version')='direct-review-1' AND json_extract(f.payload,'$.review_required')=1))
                    AND json_extract(f.payload,'$.input_coverage.body_complete')=1,0) primary_reviewed,
                COALESCE(json_extract(f.payload,'$.document_quality_verified')=1
                    AND COALESCE(json_extract(f.payload,'$.workflow_needs_escalation'),0)=0
                    AND NOT ({pending_workflow}),0) details_reviewed,
                COALESCE(a.category_id!='other' AND a.status='classified'
                    AND json_extract(f.payload,'$.dimensions.primary_category') IS NOT NULL
                    AND json_extract(f.payload,'$.dimensions.primary_category')!='other'
                    AND (COALESCE(json_extract(f.payload,'$.dimensions.document_type'),json_extract(f.payload,'$.message_type')) IN (SELECT value FROM json_each(?))
                    OR (json_extract(f.payload,'$.section_proposal_quality_verified')=1
                        AND EXISTS(SELECT 1 FROM semantic_policies policy WHERE policy.account_id=a.account_id AND policy.target_category=a.category_id AND policy.enabled=1))),0) useful_group,
                COALESCE(a.category_id!='other' AND a.status='classified',0) assigned,
                COALESCE(t.status='awaiting_category_approval',0) awaiting_approval,
                COALESCE(json_extract(f.payload,'$.review_required')=1,0) human_review,
                a.category_id='other' remaining_other,
                t.status='blocked' OR EXISTS(SELECT 1 FROM mail_work w WHERE w.account_id=? AND w.message_id=i.message_id AND w.status IN ('failed','empty','attachment_only')) blocked,
                COALESCE(m.labels_known,0)=0 metadata_missing
                FROM ids i LEFT JOIN message_content_state c ON c.account_id=? AND c.message_id=i.message_id
                LEFT JOIN messages m ON m.account_id=? AND m.message_id=i.message_id
                LEFT JOIN message_category_assignments a ON a.account_id=? AND a.message_id=i.message_id
                LEFT JOIN semantic_frames f ON f.account_id=? AND f.message_id=i.message_id
                LEFT JOIN hybrid_tasks t ON t.account_id=? AND t.message_id=i.message_id),review AS MATERIALIZED (
                SELECT *,NOT trashed AND NOT manual AND (current_review() IS NULL OR NOT spam) eligible,primary_reviewed analyzed FROM flags)
                SELECT COUNT(*) total,COALESCE(SUM(body),0) bodies,
                COALESCE(SUM(organized),0) organized,
                COALESCE(SUM(CASE WHEN organized AND review_pending THEN 1 ELSE 0 END),0) quality_review,
                COALESCE(SUM(remaining_other),0) remaining_other,
                COALESCE(SUM(CASE WHEN COALESCE(organized,0)=0 AND COALESCE(blocked,0)=0 AND body AND NOT metadata_missing AND retained_other THEN 1 ELSE 0 END),0) retained_other,
                COALESCE(SUM(CASE WHEN COALESCE(organized,0)=0 AND blocked THEN 1 ELSE 0 END),0) failed_blocked,
                COALESCE(SUM(CASE WHEN COALESCE(organized,0)=0 AND COALESCE(blocked,0)=0 AND (COALESCE(body,0)=0 OR metadata_missing) THEN 1 ELSE 0 END),0) waiting_gmail
                ,COALESCE(SUM(eligible),0) review_total
                ,COALESCE(SUM(trashed),0) review_excluded_trash
                ,COALESCE(SUM(NOT trashed AND manual),0) review_excluded_manual
                ,COALESCE(SUM(NOT trashed AND NOT manual AND spam AND current_review() IS NOT NULL),0) review_excluded_spam
                ,COALESCE(SUM(eligible AND analyzed AND assigned),0) review_assigned
                ,COALESCE(SUM(eligible AND analyzed),0) review_analyzed
                ,COALESCE(SUM(eligible AND analyzed AND details_reviewed AND useful_group),0) review_complete
                ,COALESCE(SUM(eligible AND analyzed AND NOT assigned AND awaiting_approval),0) review_awaiting_approval
                ,COALESCE(SUM(eligible AND analyzed AND NOT assigned AND NOT awaiting_approval AND NOT human_review),0) review_awaiting_category
                ,COALESCE(SUM(eligible AND analyzed AND human_review),0) review_needs_review
                ,COALESCE(SUM(eligible AND COALESCE(body,0)=0),0) review_needs_body
                ,COALESCE(SUM(eligible AND body AND NOT primary_reviewed),0) review_needs_primary
                ,COALESCE(SUM(eligible AND primary_reviewed AND NOT details_reviewed),0) review_needs_details
                ,COALESCE(SUM(eligible AND analyzed AND details_reviewed AND NOT useful_group),0) review_waiting_grouping
                FROM review""",(account,account,known_codes,*((account,)*6))).fetchone()
        p=dict(rows)
        review={key.removeprefix('review_'):p.pop(key) for key in list(p) if key.startswith('review_')}
        review['review_id']=rebuild;review['policy']=None
        review['needs_ai']=review['total']-review['analyzed']
        review['needs_organization']=review['total']-review['complete']
        review['denominator']='Known account messages excluding Trash, Spam and preserved manual decisions' if rebuild else 'Known account messages excluding Trash and preserved manual decisions'
        p['review']=review
        p['waiting_ai']=p['total']-p['organized']-p['failed_blocked']-p['waiting_gmail']-p['retained_other'];p['denominator']='Unique discovered or locally indexed messages'
        return p

    def tag_engine(self,account,activity):
        """Current worker settings without legacy routing/history inventories."""
        from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore
        registry=self.activity_registry or SQLiteHybridStore(self.work.path)
        local=registry.provider('ollama')
        local_state='Disabled' if not local['enabled'] else 'Busy' if any(r['provider']=='ollama' for r in activity['active']) else 'Connected' if local['last_state']=='metadata_connected' else 'Offline' if local['last_state']=='offline' else 'Checking'
        availability={'ready':'Available','busy':'In use','cooldown':'Rate limited','unavailable':'Unavailable'}[activity['model_availability']]
        with self.work.connect() as db:
            policy=db.execute('SELECT enabled,revision FROM local_organization_policy WHERE account_id=?',(account,)).fetchone()
            on=db.execute('SELECT enabled FROM automation_accounts WHERE account_id=?',(account,)).fetchone()
        return dict(local=local_state,local_enabled=bool(local['enabled']),cloud=availability,cloud_state=availability,preference=registry.preference(account),free_only=registry.free_only(account),organization_enabled=bool(on and on[0]),local_policy=dict(policy) if policy else dict(enabled=False,revision=0),work=activity['message_counts'])

    def activity(self,account,light=False,include_mail=False):
        from email_agent.infrastructure.database.activity_store import SQLiteActivityStore
        return SQLiteActivityStore(self.work,self.activity_registry).activity(account,light,include_mail)
