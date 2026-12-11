"""Durable, account-local tag evidence. No sender/category assignment rules."""
import json,time,uuid,unicodedata
from email_agent.application.organization_contract import ScopeReviewPending
from email_agent.application.tag_analysis import VERSION
from email_agent.application.semantic_mail import digest,local_frame
from email_agent.application.semantic_organizer import row_fingerprint


def enabled(db,account):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='tag_pipeline_policy'").fetchone():return False
    row=db.execute('SELECT enabled,version FROM tag_pipeline_policy WHERE account_id=?',(account,)).fetchone()
    return bool(row and row[0] and row[1]==VERSION)


def name_key(value):return ' '.join(unicodedata.normalize('NFKC',value).casefold().split())

class SQLiteTagStore:
    def __init__(self,semantic,work):self.semantic,self.work=semantic,work
    def initialize(self):
        with self.semantic.connect() as db,db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS tag_pipeline_versions(version INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS tag_pipeline_policy(account_id TEXT PRIMARY KEY,enabled INTEGER NOT NULL,version TEXT NOT NULL,reference TEXT NOT NULL,started_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS tag_concepts(id TEXT PRIMARY KEY,account_id TEXT NOT NULL,kind TEXT,root_id TEXT,name TEXT NOT NULL,name_key TEXT NOT NULL,scope TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'collecting',category_id TEXT,created_at REAL NOT NULL,updated_at REAL NOT NULL,UNIQUE(account_id,kind,root_id,name_key));
            CREATE INDEX IF NOT EXISTS tag_concept_root ON tag_concepts(account_id,root_id,kind,state);
            CREATE TABLE IF NOT EXISTS tag_analyses(account_id TEXT NOT NULL,message_id TEXT NOT NULL,input_fingerprint TEXT NOT NULL,content_digest TEXT,review_id TEXT,version TEXT NOT NULL,root_id TEXT,relationship_id TEXT,purpose_id TEXT,intent TEXT NOT NULL,confidence REAL NOT NULL,uncertain INTEGER NOT NULL,evidence TEXT NOT NULL,provider TEXT NOT NULL,model TEXT NOT NULL,attempt_id INTEGER,subject TEXT NOT NULL,sender TEXT NOT NULL,updated_at REAL NOT NULL,PRIMARY KEY(account_id,message_id));
            CREATE INDEX IF NOT EXISTS tag_analysis_root ON tag_analyses(account_id,review_id,version,root_id,relationship_id,purpose_id);
            CREATE TABLE IF NOT EXISTS tag_analysis_history(id INTEGER PRIMARY KEY,account_id TEXT,message_id TEXT,before_json TEXT,after_json TEXT,created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS tag_memberships(account_id TEXT NOT NULL,message_id TEXT NOT NULL,tag_id TEXT NOT NULL,primary_tag INTEGER NOT NULL,evidence TEXT NOT NULL,input_fingerprint TEXT NOT NULL,PRIMARY KEY(account_id,message_id,tag_id));
            CREATE INDEX IF NOT EXISTS tag_membership_support ON tag_memberships(account_id,tag_id,message_id);
            CREATE TABLE IF NOT EXISTS tag_navigation_nodes(account_id TEXT NOT NULL,root_id TEXT NOT NULL,relationship_id TEXT NOT NULL DEFAULT '',purpose_id TEXT NOT NULL DEFAULT '',category_id TEXT NOT NULL,parent_id TEXT NOT NULL,PRIMARY KEY(account_id,root_id,relationship_id,purpose_id));
            CREATE TABLE IF NOT EXISTS tag_auxiliary_turns(account_id TEXT PRIMARY KEY,mail_turns INTEGER NOT NULL,idle_turns INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS tag_batch_leases(account_id TEXT PRIMARY KEY,owner TEXT NOT NULL,expires REAL NOT NULL);
            INSERT OR IGNORE INTO tag_pipeline_versions VALUES(1);
            """)
            columns={r[1] for r in db.execute('PRAGMA table_info(tag_analyses)')}
            if 'headers_json' not in columns:db.execute('ALTER TABLE tag_analyses ADD COLUMN headers_json TEXT')
            if 'relationship_name' not in columns:db.execute('ALTER TABLE tag_analyses ADD COLUMN relationship_name TEXT')
            db.execute('INSERT OR IGNORE INTO tag_pipeline_versions VALUES(6)')
            db.execute('INSERT OR IGNORE INTO tag_pipeline_versions VALUES(2)')
            db.execute('CREATE TABLE IF NOT EXISTS tag_organization_checkpoints(account_id TEXT PRIMARY KEY,revision TEXT NOT NULL)')
            db.execute('INSERT OR IGNORE INTO tag_pipeline_versions VALUES(3)')
            db.execute('CREATE TABLE IF NOT EXISTS tag_contract_health(provider TEXT,model TEXT,contract TEXT,fingerprint TEXT,revision INTEGER,failures INTEGER NOT NULL,until REAL NOT NULL,PRIMARY KEY(provider,model,contract,fingerprint,revision))')
            db.execute('INSERT OR IGNORE INTO tag_pipeline_versions VALUES(4)')
        from email_agent.infrastructure.database.root_consolidation_store import initialize
        with self.semantic.connect() as db:initialize(db)
        from email_agent.infrastructure.database.tag_retry_store import initialize as initialize_retries
        with self.semantic.connect() as db:initialize_retries(db)
        from email_agent.infrastructure.database.tag_icon_store import initialize as initialize_icons
        with self.semantic.connect() as db:initialize_icons(db)
        from email_agent.infrastructure.database.relationship_recheck_store import initialize as initialize_relationships
        with self.semantic.connect() as db,db:initialize_relationships(db)
        from email_agent.infrastructure.database.mail_recovery_store import MailRecoveryStore
        MailRecoveryStore(self.semantic).initialize()
    def queue_identity_rechecks(self,account=None,message_ids=None):
        from email_agent.infrastructure.database.relationship_recheck_store import queue
        return queue(self,account=account,message_ids=message_ids)

    def activate(self,account,reference):
        if account not in ('personal','university') or not reference:raise ValueError('Explicit account-local activation reference required')
        self.initialize()
        with self.semantic.connect() as db,db:
            db.execute('INSERT INTO tag_pipeline_policy VALUES(?,1,?,?,?) ON CONFLICT(account_id) DO UPDATE SET enabled=1,version=excluded.version,reference=excluded.reference',(account,VERSION,reference,time.time()))
            if db.execute('SELECT 1 FROM tag_root_scope_policy LIMIT 1').fetchone():
                db.execute('INSERT OR IGNORE INTO tag_root_scope_policy VALUES(?,?)',(account,'Existing application-wide comparative root review: '+reference))
    def active(self,account):
        with self.semantic.connect() as db:return enabled(db,account)
    def claim(self,account):
        owner=uuid.uuid4().hex;now=time.time()
        with self.semantic.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT expires FROM tag_batch_leases WHERE account_id=?',(account,)).fetchone()
            if old and old[0]>now:return None
            db.execute('INSERT OR REPLACE INTO tag_batch_leases VALUES(?,?,?)',(account,owner,now+120))
        return owner
    def release(self,account,owner):
        with self.semantic.connect() as db,db:db.execute('DELETE FROM tag_batch_leases WHERE account_id=? AND owner=?',(account,owner))
    def context(self,account):
        from email_agent.domain.navigation import ancestry
        catalog=self.semantic.model_catalog(account,include_observed=False,include_ineligible=True)
        with self.semantic.connect() as db:
            retired={r[0] for r in db.execute('SELECT c.category_id FROM tag_root_merges m JOIN tag_concepts c ON c.id=m.source_root AND c.account_id=m.account_id WHERE m.account_id=? AND m.review_id=?',(account,self.semantic.rebuild(account)))}
        roots=[n for n in catalog if n.get('kind')=='root' and n['id'] not in retired];now=time.time()
        with self.semantic.connect() as db,db:
            for node in roots:
                id='tagroot_'+digest([account,node['id']])[:24]
                old=db.execute('SELECT id FROM tag_concepts WHERE account_id=? AND kind=? AND category_id=?',(account,'root',node['id'])).fetchone()
                if old:id=old[0]
                db.execute("INSERT INTO tag_concepts VALUES(?,?,?,NULL,?,?,?,'published',?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,name_key=excluded.name_key,scope=excluded.scope,state='published'",(id,account,'root',node['name'],name_key(node['name']),node.get('purpose',''),node['id'],now,now))
            root_map={r['category_id']:r['id'] for r in db.execute("SELECT id,category_id FROM tag_concepts WHERE account_id=? AND kind='root' AND state='published'",(account,))}
            # Existing definitions are untyped context. AI, not a name rule,
            # decides whether one is a relationship or a concrete purpose.
            for node in catalog:
                if node.get('kind')!='section':continue
                if db.execute('SELECT 1 FROM tag_navigation_nodes WHERE account_id=? AND category_id=?',(account,node['id'])).fetchone():continue
                path=ancestry(node['id'],catalog)
                if not path or path[0]['id'] not in root_map:continue
                key='taglegacy_'+digest([account,node['id']])[:24]
                db.execute("INSERT OR IGNORE INTO tag_concepts VALUES(?,?,NULL,?,?,?,?,'published',?,?,?)",(key,account,root_map[path[0]['id']],node['name'],name_key(node['name']),node.get('purpose',''),node['id'],now,now))
            roots=[dict(id=r['id'],name=r['name'],scope=r['scope'],state=r['state'],category_id=r['category_id']) for r in db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND kind='root' AND state IN ('collecting','published') ORDER BY state DESC,created_at",(account,))]
            tags=[dict(id=r['id'],root_id=r['root_id'],kind=r['kind'],name=r['name'],scope=r['scope']) for r in db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND (kind IS NULL OR kind!='root') AND state IN ('collecting','published') ORDER BY created_at LIMIT 500",(account,))]
            rejected=[dict(name=r['name'],scope=r['scope']) for r in db.execute("SELECT name,scope FROM tag_concepts WHERE account_id=? AND kind='root' AND state='rejected' ORDER BY updated_at DESC LIMIT 32",(account,))]
            from email_agent.infrastructure.database.root_consolidation_store import enrich
            visible={r['id'] for r in roots};tags=[t for t in tags if t['root_id'] in visible]
            for r in db.execute("SELECT c.name,c.scope FROM tag_root_merges m JOIN tag_concepts c ON c.id=m.source_root AND c.account_id=m.account_id WHERE m.account_id=? AND m.review_id=?",(account,self.semantic.rebuild(account))):rejected.append(dict(r))
            from email_agent.infrastructure.database.tag_icon_store import enrich as enrich_icons
            return enrich_icons(db,account,enrich(db,account,dict(roots=roots,tags=tags,rejections=rejected)))
    def auxiliary_lane(self,account,has_mail,lanes):
        if not lanes:return None
        with self.semantic.connect() as db,db:
            db.execute('INSERT OR IGNORE INTO tag_auxiliary_turns VALUES(?,0,0)',(account,))
            row=db.execute('SELECT mail_turns,idle_turns FROM tag_auxiliary_turns WHERE account_id=?',(account,)).fetchone()
            if has_mail:
                db.execute('UPDATE tag_auxiliary_turns SET mail_turns=mail_turns+1 WHERE account_id=?',(account,))
                if row[0]%4!=3:return None
            db.execute('UPDATE tag_auxiliary_turns SET idle_turns=idle_turns+1 WHERE account_id=?',(account,))
            return lanes[row[1]%len(lanes)]

    def retention_required(self,account):
        with self.semantic.connect() as db:
            if 'include_existing' not in {r[1] for r in db.execute('PRAGMA table_info(cleanup_policy)')}:return False
            return bool(db.execute('SELECT 1 FROM cleanup_policy WHERE account_id=? AND enabled=1 AND include_existing=1',(account,)).fetchone())
    def select(self,account,limit=2):
        from email_agent.infrastructure.database.tag_retry_store import INPUT_POLICY
        requested=max(1,min(3,limit))
        with self.semantic.connect() as db:
            review=self.semantic.rebuild(account)
            retention=" OR (EXISTS(SELECT 1 FROM cleanup_policy cp WHERE cp.account_id=m.account_id AND cp.enabled=1 AND cp.include_existing=1) AND NOT EXISTS(SELECT 1 FROM semantic_frames rf WHERE rf.account_id=m.account_id AND rf.message_id=m.message_id AND json_extract(rf.payload,'$.retention') IS NOT NULL))" if 'include_existing' in {r[1] for r in db.execute('PRAGMA table_info(cleanup_policy)')} else ''
            candidates=[dict(r) for r in db.execute("""WITH candidates AS (SELECT m.message_id,m.internal_date_ms,COALESCE((SELECT MAX(q.created_at) FROM tag_relationship_rechecks q WHERE q.account_id=x.account_id AND q.message_id=x.message_id AND q.input_fingerprint=x.input_fingerprint AND q.relationship_id=x.relationship_id),0) identity_requested_at,CASE WHEN (x.version LIKE 'merge-pending:%' OR x.version LIKE 'scope-pending:%' OR t.reason LIKE 'Gmail Inbox recovery:%' OR recovery.status='restored') THEN 0 ELSE 1 END review_priority,ROW_NUMBER() OVER (PARTITION BY m.sender ORDER BY CASE WHEN (x.version LIKE 'merge-pending:%' OR x.version LIKE 'scope-pending:%' OR t.reason LIKE 'Gmail Inbox recovery:%' OR recovery.status='restored') THEN 0 ELSE 1 END,m.internal_date_ms DESC,m.message_id) sender_rank FROM messages m
                JOIN message_content_state c USING(account_id,message_id)
                JOIN message_category_assignments a USING(account_id,message_id)
                LEFT JOIN tag_analyses x USING(account_id,message_id)
                LEFT JOIN message_list_headers h USING(account_id,message_id)
                LEFT JOIN hybrid_tasks t USING(account_id,message_id)
                LEFT JOIN mail_recovery_attempts recovery USING(account_id,message_id)
                WHERE m.account_id=? AND a.source!='manual' AND c.status='complete'
                AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))
                AND (x.message_id IS NULL OR x.version!=? OR x.review_id IS NOT ? OR x.content_digest IS NOT c.digest OR x.subject!=m.subject OR x.sender!=m.sender OR x.headers_json IS NOT COALESCE(h.headers,'{}')"""+retention+""")
                AND NOT EXISTS(SELECT 1 FROM tag_input_holds ih WHERE ih.account_id=m.account_id AND ih.message_id=m.message_id AND ih.content_digest IS c.digest AND ih.subject IS m.subject AND ih.sender IS m.sender AND ih.headers_json IS COALESCE(h.headers,'{}') AND ih.review_id IS ? AND ih.policy=?)
                AND COALESCE(t.lease,0)<=? AND (t.reason NOT LIKE 'Tag pipeline:%' OR t.due<=? OR t.reason IS NULL)
                 ) SELECT message_id,review_priority FROM candidates ORDER BY review_priority,identity_requested_at DESC,sender_rank,internal_date_ms DESC,message_id LIMIT ?""",(account,VERSION,review,review,INPUT_POLICY,time.time(),time.time(),16))]
            ids=[r['message_id'] for r in candidates]
            # A completed connection with no response is different from a
            # connect failure. Retry smaller readings for five minutes; never
            # clip message content or weaken its evidence to meet a deadline.
            if len(ids)>1 and db.execute("""SELECT 1 FROM hybrid_attempts a
                JOIN hybrid_attempt_diagnostics d ON d.attempt_id=a.id
                WHERE a.account_id=? AND a.created_at>? AND a.status='failed'
                AND json_extract(a.usage,'$.task_role')='tag_analysis'
                AND json_extract(d.payload,'$.context.transport_error')='ReadTimeout'
                LIMIT 1""",(account,time.time()-300)).fetchone():requested=1
        loaded=self.semantic.message_rows(account,ids)
        if ids:
            with self.semantic.connect() as db:
                for feedback in db.execute("SELECT x.message_id,x.input_fingerprint,COALESCE((SELECT q.reason FROM tag_scope_reanalysis q WHERE q.account_id=x.account_id AND q.message_id=x.message_id AND q.input_fingerprint=x.input_fingerprint AND q.root_id=x.root_id ORDER BY q.rowid DESC LIMIT 1),(SELECT q.reason FROM tag_relationship_rechecks q WHERE q.account_id=x.account_id AND q.message_id=x.message_id AND q.input_fingerprint=x.input_fingerprint AND q.relationship_id=x.relationship_id ORDER BY q.rowid DESC LIMIT 1)) reason,EXISTS(SELECT 1 FROM tag_relationship_rechecks q WHERE q.account_id=x.account_id AND q.message_id=x.message_id AND q.input_fingerprint=x.input_fingerprint AND q.relationship_id=x.relationship_id) identity_recheck FROM tag_analyses x WHERE x.account_id=? AND x.version LIKE 'scope-pending:%' AND x.message_id IN ("+','.join('?' for _ in ids)+')',(account,*ids)):
                    row=loaded.get(feedback['message_id'])
                    if row and feedback['reason'] and row_fingerprint(row)==feedback['input_fingerprint']:
                        row['scope_review_feedback']=feedback['reason']
                        row['relationship_identity_recheck']=bool(feedback['identity_recheck'])
        rows=[loaded[id] for id in ids if id in loaded and loaded[id]['content_complete'] and loaded[id]['decision']['source']!='manual']
        # Inspect a bounded local window before shrinking a wire batch. An
        # unchanged rejected head must not monopolize a single-message lane.
        # The retry state is fingerprint/prompt/model bound, so corrected input
        # regains its normal priority without clearing any safety exclusion.
        retries=self.retry_state(account,rows)
        order={r['message_id']:(r['review_priority'],i) for i,r in enumerate(candidates)}
        rows.sort(key=lambda row:(bool(retries[row['message_id']]['failures']),order[row['message_id']][0],retries[row['message_id']]['failures'],order[row['message_id']][1]))
        return rows[:requested]
    def hold_unreadable(self,account,row):
        from email_agent.infrastructure.database.tag_retry_store import hold
        return hold(self,account,row)
    def retry_state(self,account,rows):
        from email_agent.infrastructure.database.tag_retry_store import state
        return state(self,account,rows)
    def reject_analysis(self,account,row,model,reason):
        from email_agent.infrastructure.database.tag_retry_store import reject
        return reject(self,account,row,model,reason)
    def _concept(self,db,account,kind,root,name,scope):
        row=db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND kind=? AND root_id IS ? AND name_key=? AND state!='superseded'",(account,kind,root,name_key(name))).fetchone()
        if row:
            if row['state']=='rejected':raise ValueError('Rejected meaning cannot be silently recreated')
            return row['id']
        id='tag_'+uuid.uuid4().hex
        db.execute("INSERT INTO tag_concepts VALUES(?,?,?,?,?,?,?,'collecting',NULL,?,?)",(id,account,kind,root,name,name_key(name),scope,time.time(),time.time()))
        return id
    def save(self,account,rows,analyses,provider,model,attempt_id=None):
        from email_agent.infrastructure.database.category_visibility import active_rebuild
        mapped={r['message_id']:r for r in rows}
        if not rows or len(mapped)!=len(rows) or len(analyses)!=len(rows) or {a.message_id for a in analyses}!=set(mapped):raise ValueError('Every batch member needs exactly one analysis')
        with self.semantic.connect() as db,db:
            db.execute('BEGIN IMMEDIATE');review=active_rebuild(db,account)
            if not enabled(db,account) or any(row.get('rebuild_id')!=review for row in rows):raise ValueError('Analysis policy or review changed')
            # Check the complete batch before replacing any saved interpretation.
            for a in analyses:
                row=mapped[a.message_id]
                current=db.execute("SELECT c.digest,c.status,a.source,m.subject,m.sender,h.headers,b.body_text FROM message_content_state c JOIN message_category_assignments a USING(account_id,message_id) JOIN messages m USING(account_id,message_id) LEFT JOIN message_list_headers h USING(account_id,message_id) LEFT JOIN message_search_content b USING(account_id,message_id) WHERE c.account_id=? AND c.message_id=?",(account,a.message_id)).fetchone()
                if not current or current['status']!='complete' or current['source']=='manual' or current['digest']!=row.get('content_digest') or current['subject']!=row['subject'] or current['sender']!=row['sender'] or a.fingerprint!=row_fingerprint(row):raise ValueError('Current message or user decision changed during analysis')
                now=dict(account_id=account,message_id=a.message_id,subject=current['subject'],sender=current['sender'],headers=json.loads(current['headers'] or '{}'),body=current['body_text'] or '')
                if row_fingerprint(now)!=a.fingerprint:raise ValueError('Message metadata changed during analysis')
            for a in analyses:
                row=mapped[a.message_id];root=a.root_id
                if a.reference_repairs:db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'tag_reference_canonicalized',?)",(account,json.dumps(dict(message_id=a.message_id,attempt_id=attempt_id,repairs=list(a.reference_repairs),existing_definitions_changed=0))))
                raw_headers=db.execute('SELECT headers FROM message_list_headers WHERE account_id=? AND message_id=?',(account,a.message_id)).fetchone()
                headers_json=raw_headers[0] if raw_headers and raw_headers[0] else '{}'
                if a.new_root:root=self._concept(db,account,'root',None,a.new_root['name'],a.new_root['scope'])
                root_row=db.execute("SELECT * FROM tag_concepts WHERE id=? AND account_id=? AND kind='root' AND state IN ('collecting','published')",(root,account)).fetchone() if root else None
                if not a.uncertain and not root_row:raise ValueError('Root context changed')
                primary={};tag_ids=[]
                db.execute('DELETE FROM tag_memberships WHERE account_id=? AND message_id=?',(account,a.message_id))
                for t in a.tags:
                    id=t['id']
                    if id:
                        existing=db.execute('SELECT * FROM tag_concepts WHERE id=? AND account_id=? AND root_id=?',(id,account,root)).fetchone()
                        if not existing or existing['kind'] not in (None,t['kind']):raise ValueError('Tag scope changed')
                        if existing['kind'] is None:db.execute('UPDATE tag_concepts SET kind=? WHERE id=?',(t['kind'],id))
                    else:id=self._concept(db,account,t['kind'],root,t['label'],t['definition'])
                    tag_ids.append(id)
                    db.execute('INSERT INTO tag_memberships VALUES(?,?,?,?,?,?)',(account,a.message_id,id,int(t['primary']),json.dumps(t['evidence']),a.fingerprint))
                    if t['primary']:primary[t['kind']]=id
                # Reuse an approved legacy node only after AI chose its meaning
                # from this body, and only at its actual existing parent.
                if root_row and root_row['state']=='published':
                    parent=root_row['category_id']
                    for role in ('relationship','purpose'):
                        tag=primary.get(role)
                        if not tag:continue
                        node=db.execute('SELECT category_id FROM tag_concepts WHERE id=?',(tag,)).fetchone()
                        if node and node[0]:
                            placement=db.execute("SELECT parent_id FROM taxonomy.category_hierarchy WHERE category_id=? AND kind='section' AND state='published'",(node[0],)).fetchone()
                            if placement and placement[0]==parent:
                                db.execute('INSERT OR IGNORE INTO tag_navigation_nodes VALUES(?,?,?,?,?,?)',(account,root,primary.get('relationship','') if role=='purpose' else tag,tag if role=='purpose' else '',node[0],parent))
                        if role=='relationship':
                            bound=db.execute("SELECT category_id FROM tag_navigation_nodes WHERE account_id=? AND root_id=? AND relationship_id=? AND purpose_id=''",(account,root,tag)).fetchone()
                            parent=bound[0] if bound else None
                value=dict(relationship_name=a.relationship_name,account_id=account,message_id=a.message_id,input_fingerprint=a.fingerprint,content_digest=row.get('content_digest'),review_id=review,version=VERSION,root_id=root,relationship_id=primary.get('relationship'),purpose_id=primary.get('purpose'),intent=a.intent,confidence=a.confidence,uncertain=int(a.uncertain),evidence=json.dumps(list(a.evidence)),provider=provider,model=model,attempt_id=attempt_id,subject=row['subject'],sender=row['sender'],headers_json=headers_json,updated_at=time.time())
                old=db.execute('SELECT * FROM tag_analyses WHERE account_id=? AND message_id=?',(account,a.message_id)).fetchone()
                db.execute('INSERT INTO tag_analysis_history(account_id,message_id,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(account,a.message_id,json.dumps(dict(old)) if old else None,json.dumps(value),time.time()))
                fields=list(value);db.execute('INSERT INTO tag_analyses('+','.join(fields)+') VALUES('+','.join('?' for _ in fields)+') ON CONFLICT(account_id,message_id) DO UPDATE SET '+','.join(k+'=excluded.'+k for k in fields if k not in ('account_id','message_id')),tuple(value.values()))
                category=root_row['category_id'] if root_row and root_row['state']=='published' else None
                proof=list(a.evidence)
                proof.extend(e for t in a.tags if t['primary'] for e in t['evidence'][:1])
                frame=dict(primary_intent=a.intent,confidence=a.confidence,source=provider,provider=provider,model=model,prompt_version=VERSION,review_decision_version=VERSION,taxonomy_policy='organic-taxonomy-3',analysis_policy=VERSION,tag_root_id=root,tag_relationship_id=primary.get('relationship'),tag_purpose_id=primary.get('purpose'),tag_ids=tag_ids,rebuild_id=review,understood=not a.uncertain,review_required=a.uncertain,quality_verified=True,quality_basis='validated_single_pass_tags',analysis_reason='uncertain_purpose' if a.uncertain else None,suggested_category_id=category,proposed_primary_missing=not bool(category),message_type='unknown',status=None,entity=None,attributes=dict(category_name=root_row['name'] if root_row else '',category_scope=root_row['scope'] if root_row else '',category_kind='domain'),sensitivities=local_frame(row).get('sensitivities',[]),input_coverage=dict(body_complete=True,body_supplied=True),evidence=[dict(field='excerpt',quote=e['quote']) for e in proof[:4]],related_ids=[],dimensions=dict(primary_category=category,document_type=None,workflow_stage=None,payment_status=None))
                previous=db.execute('SELECT payload FROM semantic_frames WHERE account_id=? AND message_id=?',(account,a.message_id)).fetchone()
                if a.retention:frame['retention']=dict(a.retention,verified_at=time.time(),input_fingerprint=a.fingerprint)
                payload=json.dumps(frame)
                db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,a.message_id,previous[0] if previous else None,payload))
                db.execute('INSERT INTO semantic_frames(account_id,message_id,input_fingerprint,payload,source,version) VALUES(?,?,?,?,?,?) ON CONFLICT(account_id,message_id) DO UPDATE SET input_fingerprint=excluded.input_fingerprint,payload=excluded.payload,source=excluded.source,version=excluded.version,updated_at=CURRENT_TIMESTAMP',(account,a.message_id,a.fingerprint,payload,provider,VERSION))
                reason='Tag pipeline: unclear purpose' if a.uncertain else 'Tag pipeline: collecting root evidence' if not category else 'Tag pipeline: ready to organize'
                db.execute("UPDATE hybrid_tasks SET status='blocked',reason=?,provider=?,model=?,lease=0,due=0 WHERE account_id=? AND message_id=?",(reason,provider,model,account,a.message_id))
        return len(analyses)
    def current_records(self,account,root=None):
        with self.semantic.connect() as db:
            args=[account,VERSION,self.semantic.rebuild(account)]
            extra=''
            if root:extra=' AND x.root_id=?';args.append(root)
            return [dict(r) for r in db.execute("""SELECT x.*,a.category_id current_category FROM tag_analyses x JOIN message_content_state c USING(account_id,message_id) JOIN messages m USING(account_id,message_id) JOIN message_category_assignments a USING(account_id,message_id) LEFT JOIN message_list_headers h USING(account_id,message_id)
                WHERE x.account_id=? AND x.version=? AND x.review_id IS ? AND x.content_digest IS c.digest AND c.status='complete' AND x.subject=m.subject AND x.sender=m.sender AND x.headers_json IS COALESCE(h.headers,'{}') AND a.source!='manual' AND x.uncertain=0
                AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))"""+extra,args)]
    def idle_root_review(self,account):
        from email_agent.infrastructure.database.root_consolidation_store import scoped
        with self.semantic.connect() as db:
            if not scoped(db,account):return None
        context=self.context(account)
        if not any(r.get('review_required') for r in context['roots']) and len(context['roots'])<2:return None
        from email_agent.application.tag_analysis import ROOT_REVIEW_SYSTEM,SCHEMA
        revision=digest([ROOT_REVIEW_SYSTEM,SCHEMA['properties']['root_checks'],SCHEMA['properties']['root_merges'],context['roots'],context.get('rejected_root_merges',[])])
        with self.semantic.connect() as db:
            old=db.execute('SELECT * FROM tag_root_idle_reviews WHERE account_id=?',(account,)).fetchone()
            if old and old['due']>time.time():return None
            if old and old['revision']==revision and (old['complete'] or old['attempts']>=2):return None
        return context,revision
    def finish_idle_root_review(self,account,revision,complete):
        with self.semantic.connect() as db,db:
            db.execute('INSERT INTO tag_root_idle_reviews VALUES(?,?,1,?,?) ON CONFLICT(account_id) DO UPDATE SET attempts=CASE WHEN revision=excluded.revision THEN attempts+1 ELSE 1 END,revision=excluded.revision,due=excluded.due,complete=excluded.complete',(account,revision,time.time()+60,int(complete)))
    def record_root_review(self,account,raw,context,attempt_id):
        from email_agent.infrastructure.database.root_consolidation_store import record
        record(self,account,raw,context,attempt_id)
    def resume_root_merges(self,account):
        """Resume exact saved human approvals for root creation and merges."""
        from email_agent.infrastructure.database.taxonomy_transaction import PublicationBusy
        with self.semantic.connect() as db:
            row=db.execute("SELECT * FROM semantic_taxonomy_proposals WHERE account_id=? AND status='approved' AND json_extract(payload,'$.source')='tag_pipeline' AND json_extract(payload,'$.action') IN ('create','merge_roots') AND json_extract(payload,'$.review_id')=? ORDER BY created_at,id LIMIT 16",(account,self.semantic.rebuild(account))).fetchall()
        for p in [dict(item)|{'payload':json.loads(item['payload'])} for item in row]:
            if not self.semantic.user_approved(account,p['id']):continue
            try:self.semantic.apply(account,p['id'])
            except PublicationBusy:return
            except ScopeReviewPending:continue
            except ValueError:
                # Preserve the approval audit but never block all later mail on
                # stale merge evidence. A new proposal needs fresh human consent.
                with self.semantic.connect() as db,db:
                    db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded',proposal_key=proposal_key||':stale:'||id WHERE id=? AND status='approved'",(p['id'],))
                    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,?,?)",(p['id'],'merge_evidence_changed' if p['payload'].get('action')=='merge_roots' else 'publication_evidence_changed',json.dumps(dict(assignments_changed=0,requires_fresh_preview=True))))
    def finalize_root_merges(self,account):
        from email_agent.infrastructure.database.root_consolidation_store import finalize
        from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction
        with self.semantic.connect() as db:
            if not db.execute("SELECT 1 FROM tag_root_merges WHERE account_id=? AND state='reanalysis' LIMIT 1",(account,)).fetchone():return
        with taxonomy_transaction(self.semantic.path,self.semantic.categories) as db:finalize(db,account)
    def concepts(self,account):
        with self.semantic.connect() as db:return {r['id']:dict(r) for r in db.execute('SELECT * FROM tag_concepts WHERE account_id=?',(account,))}

    @staticmethod
    def contract_key():
        from email_agent.application.tag_analysis import SYSTEM,SCHEMA,WIRE_CONTRACT_VERSION
        return digest([VERSION,SYSTEM,SCHEMA,WIRE_CONTRACT_VERSION])
    def contract_exclusions(self,account):
        with self.semantic.connect() as db:
            return [(r[0],r[1]) for r in db.execute("""SELECT h.provider,h.model FROM tag_contract_health h
                JOIN hybrid_models m USING(provider,model)
                LEFT JOIN hybrid_credential_revisions c USING(provider)
                WHERE h.contract=? AND h.fingerprint=COALESCE(json_extract(m.payload,'$.fingerprint'),'')
                AND h.revision=COALESCE(c.revision,0) AND h.until>?""",(self.contract_key(),time.time()))]
    def record_contract_result(self,model,accepted):
        key=(model.provider,model.model,self.contract_key(),model.fingerprint,self.work.credential_revision(model.provider))
        with self.semantic.connect() as db,db:
            r=db.execute('SELECT failures FROM tag_contract_health WHERE provider=? AND model=? AND contract=? AND fingerprint=? AND revision=?',key).fetchone()
            failures=0 if accepted else (r[0] if r else 0)+1
            until=time.time()+min(900,300*2**min(2,failures-2)) if failures>=2 else 0
            db.execute('INSERT OR REPLACE INTO tag_contract_health VALUES(?,?,?,?,?,?,?)',(*key,failures,until))

    def assigned_targets(self,account,ids):
        if not ids:return {}
        with self.semantic.connect() as db:return {r[0]:r[1] for r in db.execute('SELECT message_id,category_id FROM message_category_assignments WHERE account_id=? AND message_id IN ('+','.join('?' for _ in ids)+')',(account,*ids))}

    def organization_revision(self,account):
        with self.semantic.connect() as db:
            analysis=db.execute('SELECT COALESCE(MAX(id),0) FROM tag_analysis_history WHERE account_id=?',(account,)).fetchone()[0]
            assignments=db.execute('SELECT COALESCE(MAX(id),0) FROM classification_audit WHERE account_id=?',(account,)).fetchone()[0]
            structure=db.execute('SELECT COALESCE(MAX(a.id),0) FROM semantic_taxonomy_audit a JOIN semantic_taxonomy_proposals p ON p.id=a.proposal_id WHERE p.account_id=?',(account,)).fetchone()[0]
            scopes=[tuple(r) for r in db.execute('SELECT root_id,definition,broad,attempt_id FROM tag_root_scope_checks WHERE account_id=? AND review_id=? ORDER BY root_id',(account,self.semantic.rebuild(account)))]
        return digest([VERSION,self.semantic.rebuild(account),analysis,assignments,structure,scopes])
    def organization_checkpoint(self,account,revision=None):
        with self.semantic.connect() as db,db:
            if revision is not None:db.execute('INSERT INTO tag_organization_checkpoints VALUES(?,?) ON CONFLICT(account_id) DO UPDATE SET revision=excluded.revision',(account,revision))
            r=db.execute('SELECT revision FROM tag_organization_checkpoints WHERE account_id=?',(account,)).fetchone()
            return r[0] if r else None

    def published_paths(self,account):
        with self.semantic.connect() as db:
            paths={}
            for r in db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND kind='root' AND state='published'",(account,)):paths[(r['id'],)]=r['category_id']
            for r in db.execute('SELECT * FROM tag_navigation_nodes WHERE account_id=?',(account,)):
                path=tuple(v for v in (r['root_id'],r['relationship_id'],r['purpose_id']) if v)
                paths[path]=r['category_id']
            from email_agent.infrastructure.database.category_visibility import archived_ids
            hidden=archived_ids(db,account)
            visible={r[0] for r in db.execute("SELECT c.id FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE c.source!='retired' AND h.state='published'")} - hidden
            return {path:category for path,category in paths.items() if category in visible}

    def propose_node(self,account,path,ids):
        concepts=self.concepts(account);paths=self.published_paths(account)
        # Only undone plans can veto recreation; loading all proposal history
        # here repeats a large scan for every category/section in every batch.
        with self.semantic.connect() as db:
            undone=(json.loads(row[0]) for row in db.execute(
                "SELECT payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='undone'",(account,)))
            if any(p.get('source')=='tag_pipeline' and p.get('tag_path')==list(path) for p in undone):return None
        leaf=concepts[path[-1]]
        if len(path)==1 and leaf['state']=='collecting':
            from email_agent.infrastructure.database.root_consolidation_store import reviewed
            with self.semantic.connect() as db:
                if not reviewed(db,account,leaf):return None
        parent=paths.get(tuple(path[:-1])) if len(path)>1 else None
        if len(path)>1 and not parent:raise ValueError('Publish the parent first')
        ids=list(dict.fromkeys(ids));target=paths.get(tuple(path))
        if not target and len(ids)<3:raise ValueError('Three distinct messages are required')
        rows={}
        for start in range(0,len(ids),16):rows.update(self.semantic.message_rows(account,ids[start:start+16]))
        if len(rows)!=len(ids):raise ValueError('Evidence no longer exists')
        target=target or 'tagcat_'+digest([account,list(path)])[:24]
        from email_agent.infrastructure.database.tag_icon_store import icon
        with self.semantic.connect() as db:selected_icon=icon(db,account,leaf)
        operations=[] if tuple(path) in paths else [dict(kind='create',id=target,name=leaf['name'],parent_id=parent,icon_key=selected_icon)]
        assignments=[dict(message_id=id,target=target,before=dict(account_id=account,message_id=id,**rows[id]['decision'])) for id in ids if rows[id]['decision']['category_id']!=target]
        if not operations and not assignments:return None
        plan=dict(action='create',name=leaf['name'],reason=leaf['scope'],source='tag_pipeline',analysis_policy=VERSION,tag_path=list(path),operations=operations,assignments=assignments,policies=[],parent_id=parent,publication_kind='category' if len(path)==1 else 'section',requires_approval=bool(operations) and len(path)==1,account_scoped=True,shared_category_names=False,expected_categories=[],semantic_concept=digest(list(path)),review_id=self.semantic.rebuild(account),supporting_count=len(ids),affected=len(assignments),evidence_fingerprints={id:row_fingerprint(rows[id]) for id in ids},preview=[dict(message_id=id,subject=rows[id]['subject'],category=rows[id]['decision']['category_id'],manual=False,semantic=dict(primary_intent=(rows[id].get('semantic') or {}).get('primary_intent'))) for id in ids[:8]])
        with self.semantic.connect() as db:verify_plan(db,account,plan)
        key=digest([VERSION,account,list(path),'create' if operations else sorted(plan['evidence_fingerprints'])])
        id=self.semantic.propose(account,key,plan)
        self.semantic.hold_category_proposal(account,id)
        return id

    def icon_review_due(self,account,revision):
        from email_agent.infrastructure.database.tag_icon_store import due
        return due(self,account,revision)

    def finish_icon_review(self,account,revision):
        from email_agent.infrastructure.database.tag_icon_store import finish
        return finish(self,account,revision)

    def record_icons(self,account,raw,context,attempt_id):
        from email_agent.infrastructure.database.tag_icon_store import record
        record(self,account,raw,context,attempt_id)

    def rename_roots(self,account,analyses):
        from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction
        requests={}
        for a in analyses:
            if a.root_id and a.rename_root:requests.setdefault(a.root_id,set()).add(a.rename_root)
        if not requests:return
        with taxonomy_transaction(self.semantic.path,self.semantic.categories) as db:
            for root,names in requests.items():
                if len(names)!=1:continue  # Conflicting suggestions cannot rename an identity.
                name=next(iter(names))
                c=db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND id=? AND kind='root' AND state='published'",(account,root)).fetchone()
                if not c or c['name']==name:continue
                if any(not current_evidence(db,account,a.message_id) for a in analyses if a.root_id==root):raise ValueError('Rename evidence changed')
                owners={r[0] for r in db.execute('SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?',(c['category_id'],))}
                if owners!={account}:continue
                if db.execute("SELECT 1 FROM tag_concepts WHERE account_id=? AND kind='root' AND id!=? AND state!='rejected' AND name_key=?",(account,root,name_key(name))).fetchone():continue
                before=dict(c)
                db.execute('UPDATE taxonomy.categories SET name=? WHERE id=?',(name,c['category_id']))
                db.execute('UPDATE tag_concepts SET name=?,name_key=?,updated_at=? WHERE id=?',(name,name_key(name),time.time(),root))
                db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'ai_root_rename',?)",(account,json.dumps(dict(before=before,name=name,messages=[a.message_id for a in analyses if a.root_id==root],policy=VERSION))))

    def apply_automatic(self,account,id):
        p=next(p for p in self.semantic.proposals(account) if p['id']==id)
        if p['status']=='applied':return self.semantic.apply(account,id)
        if p['payload'].get('requires_approval'):
            if p['status']=='approved' and self.semantic.user_approved(account,id):return self.semantic.apply(account,id)
            return dict(status='awaiting_approval',affected=0)
        policy=self.semantic.local_policy(account)
        if not policy['enabled']:return dict(status='disabled',affected=0)
        self.semantic.decide(account,id,p['fingerprint'],True,authority='standing')
        return self.semantic.apply(account,id,policy_revision=policy['revision'])


def current_evidence(db,account,message):
    """Validate real persisted reading against current body, metadata and review."""
    from email_agent.infrastructure.database.category_visibility import active_rebuild
    if not enabled(db,account):return None
    row=db.execute("""SELECT x.*,m.subject current_subject,m.sender current_sender,m.label_ids,
        c.digest current_digest,c.status content_status,a.source assignment_source,h.headers,b.body_text
        FROM tag_analyses x JOIN messages m USING(account_id,message_id)
        JOIN message_content_state c USING(account_id,message_id)
        JOIN message_category_assignments a USING(account_id,message_id)
        LEFT JOIN message_list_headers h USING(account_id,message_id) LEFT JOIN message_search_content b USING(account_id,message_id)
        WHERE x.account_id=? AND x.message_id=?""",(account,message)).fetchone()
    if not row or row['version']!=VERSION or row['review_id']!=active_rebuild(db,account) or row['uncertain'] or row['assignment_source']=='manual' or row['content_status']!='complete' or row['content_digest']!=row['current_digest'] or row['subject']!=row['current_subject'] or row['sender']!=row['current_sender'] or set(json.loads(row['label_ids']))&{'TRASH','SPAM'}:return None
    current=dict(account_id=account,message_id=message,subject=row['current_subject'],sender=row['current_sender'],headers=json.loads(row['headers'] or '{}'),body=row['body_text'] or '')
    if row_fingerprint(current)!=row['input_fingerprint'] or row['headers_json']!=(row['headers'] or '{}'):return None
    return dict(row)


def verify_plan(db,account,plan):
    from email_agent.infrastructure.database.category_visibility import active_rebuild
    if not enabled(db,account) or plan.get('analysis_policy')!=VERSION or plan.get('review_id')!=active_rebuild(db,account):raise ValueError('Tag policy or review changed')
    path=plan.get('tag_path');ids=plan.get('evidence_fingerprints',{})
    if not isinstance(path,list) or not 1<=len(path)<=3 or not ids or plan.get('action')!='create' or plan.get('policies'):raise ValueError('Invalid tag publication')
    concepts=[]
    for id in path:
        c=db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND id=? AND state!='rejected'",(account,id)).fetchone()
        if not c:raise ValueError('Unknown tag meaning')
        concepts.append(dict(c))
    if concepts[0]['kind']!='root' or any(c['root_id']!=path[0] for c in concepts[1:]):raise ValueError('Tag root mismatch')
    if len(path)==1 and concepts[0]['state']=='collecting':
        from email_agent.infrastructure.database.root_consolidation_store import reviewed
        if not reviewed(db,account,concepts[0]):raise ScopeReviewPending('Comparative category scope review is still pending')
    if len(path)==3 and (concepts[1]['kind']!='relationship' or concepts[2]['kind']!='purpose'):raise ValueError('Invalid child intersection')
    if len(path)==2 and concepts[1]['kind'] not in ('relationship','purpose'):raise ValueError('Invalid section role')
    rel=path[1] if len(path)>1 and concepts[1]['kind']=='relationship' else ''
    purpose=path[-1] if len(path)>1 and concepts[-1]['kind']=='purpose' else ''
    parent=concepts[0]['category_id'] if len(path)==2 else None
    if len(path)==3:
        p=db.execute("SELECT category_id FROM tag_navigation_nodes WHERE account_id=? AND root_id=? AND relationship_id=? AND purpose_id=''",(account,path[0],rel)).fetchone()
        parent=p[0] if p else None
    if plan.get('parent_id')!=parent or len(path)>1 and not parent:raise ValueError('Parent no longer matches tag path')
    if plan['name']!=concepts[-1]['name'] or plan['reason']!=concepts[-1]['scope']:raise ValueError('Tag definition changed')
    created=plan.get('operations',[])
    if created:
        if len(created)!=1 or created[0].get('kind')!='create' or created[0].get('name')!=plan['name'] or created[0].get('parent_id')!=parent or len(ids)<3:raise ValueError('New nodes need three distinct messages')
        target=created[0]['id']
        if target!='tagcat_'+digest([account,path])[:24]:raise ValueError('Unbound tag target')
    elif len(path)==1:target=concepts[0]['category_id']
    else:
        n=db.execute('SELECT category_id FROM tag_navigation_nodes WHERE account_id=? AND root_id=? AND relationship_id=? AND purpose_id=?',(account,path[0],rel,purpose)).fetchone();target=n[0] if n else None
    if not target:raise ValueError('Unknown published tag path')
    from email_agent.infrastructure.database.category_visibility import archived_ids
    hidden=archived_ids(db,account)
    for category in ([parent] if parent else [])+([] if created else [target]):
        visible=db.execute("SELECT 1 FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id JOIN taxonomy.local_category_accounts o ON o.category_id=c.id WHERE c.id=? AND c.source!='retired' AND h.state='published' AND o.account_id=?",(category,account)).fetchone()
        if category in hidden or not visible:raise ValueError('Published tag ancestor is no longer active for this account')
    for message,fp in ids.items():
        row=current_evidence(db,account,message)
        if not row or row['input_fingerprint']!=fp or row['root_id']!=path[0]:raise ValueError('Tag evidence changed')
        if rel and row['relationship_id']!=rel or purpose and row['purpose_id']!=purpose:raise ValueError('Tag intersection does not support this message')
        if len(path)==2 and purpose and row['relationship_id']:raise ValueError('Purpose-only section cannot pool unrelated relationships')
    for a in plan.get('assignments',[]):
        if a['message_id'] not in ids or a['target']!=target:raise ValueError('Assignment outside saved tag evidence')
    return target


def refresh_generalized_definition(db,account,id,plan):
    """Follow only audited AI generalizations of the same approved root identity.

    The user permits automatic generalization of a category after its initial
    approval. Evidence, identity, parent and merge boundaries remain unchanged.
    """
    path=plan.get('tag_path',[])
    if len(path)!=1 or plan.get('source')!='tag_pipeline' or plan.get('action')!='create':return
    root=db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND id=? AND state='collecting'",(account,path[0])).fetchone()
    if not root or (root['name'],root['scope'])==(plan['name'],plan['reason']):return
    from email_agent.infrastructure.database.category_visibility import active_rebuild
    if plan.get('review_id')!=active_rebuild(db,account):raise ValueError('Review changed')
    current=(plan['name'],plan['reason'])
    for row in db.execute("SELECT payload FROM local_organization_audit WHERE account_id=? AND kind='ai_draft_root_generalized' ORDER BY id",(account,)):
        change=json.loads(row[0]);before=change.get('before',{})
        if before.get('id')==path[0] and (before.get('name'),before.get('scope'))==current:
            current=(change.get('name'),change.get('scope'))
    if current!=(root['name'],root['scope']):raise ValueError('Tag definition changed outside an audited AI generalization')
    from email_agent.infrastructure.database.root_consolidation_store import reviewed
    if not reviewed(db,account,root):raise ScopeReviewPending('Comparative category scope review is still pending')
    before=json.dumps(plan)
    plan.update(name=root['name'],reason=root['scope'])
    for operation in plan.get('operations',[]):operation['name']=root['name']
    # This audit is committed only if the strict original evidence and complete
    # publication transaction below succeed; no approval or assignment is forged.
    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'ai_generalized_definition_refreshed',?,?)",(id,before,json.dumps(plan)))
    db.execute('UPDATE semantic_taxonomy_proposals SET payload=? WHERE account_id=? AND id=?',(json.dumps(plan),account,id))


def apply_plan(db,account,id,plan):
    """Called inside the existing durable two-database publication transaction."""
    from email_agent.domain.message_category import MessageCategoryAssignment
    from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
    refresh_generalized_definition(db,account,id,plan)
    target=verify_plan(db,account,plan);path=plan['tag_path']
    before_categories=[dict(r) for r in db.execute('SELECT * FROM taxonomy.categories')]
    before_hierarchy=[dict(r) for r in db.execute('SELECT * FROM taxonomy.category_hierarchy')]
    before_profiles={r['category_id']:dict(r) for r in db.execute('SELECT * FROM semantic_profiles WHERE account_id=?',(account,))}
    original=json.dumps(plan);rebased=False
    for a in plan['assignments']:
        old=db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,a['message_id'])).fetchone()
        if not old:raise ValueError('User decision or assignment changed before publication')
        if dict(old)!=a['before']:
            stable=all(old[k]==a['before'].get(k) for k in old.keys() if k not in ('reason','rule_version'))
            if old['source']=='manual' or not stable:raise ValueError('User decision or assignment changed before publication')
            a['before']=dict(old);rebased=True
    if rebased:
        db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'tag_operational_metadata_refreshed',?,?)",(id,original,json.dumps(plan)))
    from email_agent.infrastructure.database.tag_icon_store import icon as selected_icon
    leaf=db.execute('SELECT * FROM tag_concepts WHERE account_id=? AND id=?',(account,path[-1])).fetchone()
    for op in plan['operations']:
        if op.get('icon_key','folder-open')=='folder-open':op['icon_key']=selected_icon(db,account,leaf)
        db.execute("INSERT INTO taxonomy.categories(id,name,source,icon_key) VALUES(?,?,'approved',?)",(target,plan['name'],op.get('icon_key','folder-open')))
        db.execute("INSERT INTO taxonomy.category_hierarchy VALUES(?,?,?,'published',?)",(target,plan['parent_id'],'root' if len(path)==1 else 'section',id))
        db.execute('INSERT INTO taxonomy.local_category_accounts VALUES(?,?)',(target,account))
    if len(path)==1:db.execute("UPDATE tag_concepts SET state='published',category_id=?,updated_at=? WHERE account_id=? AND id=?",(target,time.time(),account,path[0]))
    else:
        relationship=path[1] if len(path)==3 or db.execute('SELECT kind FROM tag_concepts WHERE id=?',(path[1],)).fetchone()[0]=='relationship' else ''
        purpose=path[-1] if len(path)==3 or not relationship else ''
        db.execute('INSERT OR REPLACE INTO tag_navigation_nodes VALUES(?,?,?,?,?,?)',(account,path[0],relationship,purpose,target,plan['parent_id']))
    changed=0
    for a in plan['assignments']:
        value=MessageCategoryAssignment(account,a['message_id'],target,'automatic','classified','saved_ai_tags',VERSION)
        if not SQLiteMessageCategoryRepository._put_in_transaction(db,value,approved_proposal=id):raise ValueError('Tag assignment was not accepted')
        changed+=1
        saved=db.execute('SELECT payload FROM semantic_frames WHERE account_id=? AND message_id=?',(account,a['message_id'])).fetchone();before=saved[0];frame=json.loads(before)
        root=db.execute('SELECT category_id FROM tag_concepts WHERE id=?',(path[0],)).fetchone()[0]
        frame.update(suggested_category_id=root,proposed_primary_missing=False,category_approval=dict(proposal_id=id,category_id=root))
        frame['dimensions']['primary_category']=root
        frame['attributes']['section_id']=target if len(path)>1 else None
        db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,a['message_id'],before,json.dumps(frame)))
        db.execute('UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?',(json.dumps(frame),account,a['message_id']))
        db.execute("UPDATE hybrid_tasks SET status='classified',reason='Saved AI tag path published',due=0,lease=0 WHERE account_id=? AND message_id=?",(account,a['message_id']))
    db.execute('INSERT INTO semantic_profiles VALUES(?,?,?,1) ON CONFLICT(account_id,category_id) DO UPDATE SET definition=excluded.definition',(account,target,json.dumps(dict(purpose=plan['reason'],source=VERSION))))
    plan['category_ids']=[target]
    db.execute("UPDATE semantic_taxonomy_proposals SET status='applied',payload=? WHERE account_id=? AND id=?",(json.dumps(plan),account,id))
    after=[dict(db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,a['message_id'])).fetchone()) for a in plan['assignments']]
    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'applied',?,?)",(id,json.dumps(before_categories),json.dumps(dict(plan=plan,affected=changed,actor='tag_pipeline',before_hierarchy=before_hierarchy,before_profiles=before_profiles,added_aliases=[],retirement_journal=[],after_assignments=after))))
    return dict(status='applied',affected=changed,category_ids=[target])


def reject_root(db,account,plan,proposal):
    path=plan.get('tag_path',[])
    if plan.get('action')=='merge_roots' or len(path)!=1:return
    root=path[0]
    c=db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND id=? AND state='collecting'",(account,root)).fetchone()
    if not c:return
    db.execute("UPDATE tag_concepts SET state='rejected',updated_at=? WHERE account_id=? AND id=?",(time.time(),account,root))
    for row in db.execute('SELECT * FROM tag_analyses WHERE account_id=? AND root_id=?',(account,root)).fetchall():
        db.execute('INSERT INTO tag_analysis_history(account_id,message_id,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(account,row['message_id'],json.dumps(dict(row)),json.dumps(dict(rejected_proposal=proposal)),time.time()))
        db.execute("UPDATE tag_analyses SET version=? WHERE account_id=? AND message_id=?",('rejected:'+VERSION,account,row['message_id']))
        db.execute("UPDATE hybrid_tasks SET status='waiting_cloud',reason='Tag pipeline: user rejected root; reassess with feedback',due=0,lease=0 WHERE account_id=? AND message_id=?",(account,row['message_id']))


def tag_progress(db,account):
    from email_agent.infrastructure.database.tag_progress_cache import read
    return read(db,account,lambda:_tag_progress(db,account))


def _tag_progress(db,account):
    from email_agent.infrastructure.database.category_visibility import active_rebuild
    from email_agent.infrastructure.database.tag_retry_store import current_hold_sql
    review=active_rebuild(db,account)
    population="""WITH ids AS (SELECT message_id FROM messages WHERE account_id=? UNION SELECT message_id FROM history_observations WHERE account_id=?)
        SELECT i.message_id,m.label_ids,a.source,a.status,a.category_id,c.status content_status,t.status task_status,
        """+current_hold_sql(db)+""" held, x.version,x.review_id,x.content_digest,x.subject,x.sender,x.uncertain,
        m.subject current_subject,m.sender current_sender,c.digest current_digest,h.headers current_headers,x.headers_json,
        EXISTS(SELECT 1 FROM tag_concepts root WHERE root.id=x.root_id AND root.account_id=x.account_id AND root.state='published'
            AND (a.category_id=root.category_id OR EXISTS(SELECT 1 FROM tag_navigation_nodes n WHERE n.account_id=x.account_id AND n.root_id=x.root_id AND n.category_id=a.category_id
                AND (n.relationship_id='' OR n.relationship_id=x.relationship_id) AND (n.purpose_id='' OR n.purpose_id=x.purpose_id)))) target_matches
        FROM ids i LEFT JOIN messages m ON m.account_id=? AND m.message_id=i.message_id
        LEFT JOIN message_category_assignments a ON a.account_id=? AND a.message_id=i.message_id
        LEFT JOIN message_content_state c ON c.account_id=? AND c.message_id=i.message_id
        LEFT JOIN hybrid_tasks t ON t.account_id=? AND t.message_id=i.message_id
        LEFT JOIN tag_analyses x ON x.account_id=? AND x.message_id=i.message_id LEFT JOIN message_list_headers h ON h.account_id=m.account_id AND h.message_id=i.message_id"""
    p=dict(total=0,bodies=0,organized=0,quality_review=0,remaining_other=0,retained_other=0,failed_blocked=0,waiting_gmail=0)
    r=dict(total=0,excluded_trash=0,excluded_spam=0,excluded_manual=0,analyzed=0,assigned=0,complete=0,awaiting_approval=0,awaiting_category=0,needs_review=0,needs_body=0,needs_primary=0,needs_details=0,waiting_grouping=0)
    # Aggregate in SQLite: iterating thousands of Python rows in concurrent
    # activity polls causes GIL contention and starves the classification worker.
    query="""WITH population AS MATERIALIZED ("""+population+"""), flags AS MATERIALIZED (
        SELECT *,content_status='complete' body,
            EXISTS(SELECT 1 FROM json_each(COALESCE(label_ids,'[]')) WHERE value='TRASH') trash,
            EXISTS(SELECT 1 FROM json_each(COALESCE(label_ids,'[]')) WHERE value='SPAM') spam,
            COALESCE(source='manual',0) manual,
            COALESCE(content_status='complete' AND version=? AND review_id=?
                AND content_digest IS current_digest AND subject IS current_subject
                AND sender IS current_sender AND headers_json IS COALESCE(current_headers,'{}'),0) current
        FROM population), assignments AS MATERIALIZED (
        SELECT *,COALESCE(current AND NOT uncertain AND target_matches
            AND category_id!='other' AND status='classified',0) assigned
        FROM flags), review_flags AS MATERIALIZED (
        SELECT *,NOT trash AND NOT spam AND NOT manual eligible,
            manual OR assigned organized,
            current AND NOT uncertain AND NOT assigned awaiting
        FROM assignments)
        SELECT COUNT(*) total,
            COALESCE(SUM(body),0) bodies,COALESCE(SUM(organized),0) organized,
            COALESCE(SUM(category_id='other'),0) remaining_other,
            COALESCE(SUM(NOT organized AND (held OR current AND uncertain)),0) failed_blocked,
            COALESCE(SUM(NOT organized AND NOT COALESCE(body,0)),0) waiting_gmail,
            COALESCE(SUM(eligible),0) review_total,
            COALESCE(SUM(trash),0) excluded_trash,
            COALESCE(SUM(NOT trash AND spam),0) excluded_spam,
            COALESCE(SUM(NOT trash AND NOT spam AND manual),0) excluded_manual,
            COALESCE(SUM(eligible AND current),0) analyzed,
            COALESCE(SUM(eligible AND assigned),0) assigned,
            COALESCE(SUM(eligible AND awaiting AND task_status='awaiting_category_approval'),0) awaiting_approval,
            COALESCE(SUM(eligible AND awaiting AND COALESCE(task_status,'')!='awaiting_category_approval'),0) awaiting_category,
            COALESCE(SUM(eligible AND (held OR current AND uncertain)),0) needs_review,
            COALESCE(SUM(eligible AND NOT COALESCE(body,0)),0) needs_body,
            COALESCE(SUM(eligible AND body AND NOT current AND NOT held),0) needs_primary
        FROM review_flags"""
    totals=dict(db.execute(query,(*(account,)*7,VERSION,review)).fetchone())
    for key in ('total','bodies','organized','remaining_other','failed_blocked','waiting_gmail'):p[key]=totals[key]
    for key in ('excluded_trash','excluded_spam','excluded_manual','analyzed','assigned','awaiting_approval','awaiting_category','needs_review','needs_body','needs_primary'):r[key]=totals[key]
    r['total']=totals['review_total'];r['complete']=r['assigned']
    r['review_id']=review;r['policy']=VERSION
    r['needs_ai']=r['total']-r['analyzed'];r['needs_organization']=r['total']-r['complete']
    r['denominator']='Known account messages excluding Trash, Spam and preserved manual decisions'
    p['review']=r;p['waiting_ai']=p['total']-p['organized']-p['failed_blocked']-p['waiting_gmail'];p['denominator']='Unique discovered or locally indexed messages'
    return p


def verified_reversal(db,assignment,proposal):
    if not proposal:return False
    p=db.execute("SELECT status FROM semantic_taxonomy_proposals WHERE account_id=? AND id=?",(assignment.account_id,proposal)).fetchone()
    r=db.execute("SELECT after_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='applied' ORDER BY id DESC LIMIT 1",(proposal,)).fetchone()
    if not p or p[0]!='applied' or not r:return False
    saved=json.loads(r[0]);plan=saved['plan']
    if plan.get('source')!='tag_pipeline':return False
    from dataclasses import asdict
    expected=next((a for a in plan['assignments'] if a['message_id']==assignment.message_id),None)
    after=next((a for a in saved['after_assignments'] if a['message_id']==assignment.message_id),None)
    current=db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(assignment.account_id,assignment.message_id)).fetchone()
    return bool(expected and current and dict(current)==after and asdict(assignment)==expected['before'])


def undo_publication(db,account,plan,proposal):
    for op in plan['operations']:
        db.execute('DELETE FROM tag_navigation_nodes WHERE account_id=? AND category_id=?',(account,op['id']))
    if len(plan['tag_path'])==1 and plan['operations']:
        root=plan['tag_path'][0]
        db.execute("UPDATE tag_concepts SET state='collecting',category_id=NULL WHERE account_id=? AND id=?",(account,root))
        reject_root(db,account,plan,proposal)


def reset_evidence(db,account,reference):
    """A fresh user-requested review supersedes structure, preserving its journal."""
    if not enabled(db,account):return
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='tag_concepts'").fetchone():return
    before=[dict(r) for r in db.execute('SELECT * FROM tag_navigation_nodes WHERE account_id=?',(account,))]
    db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'tag_review_restarted',?)",(account,json.dumps(dict(reference=reference,before_nodes=before))))
    db.execute("UPDATE tag_concepts SET state='superseded',updated_at=? WHERE account_id=? AND state IN ('published','collecting')",(time.time(),account))
    db.execute('DELETE FROM tag_navigation_nodes WHERE account_id=?',(account,))
    db.execute('DELETE FROM tag_batch_leases WHERE account_id=?',(account,))


def assignment_proof_sql(db):
    """Shared legacy status counters count the same current tag destinations."""
    review="(SELECT id FROM organization_rebuilds WHERE account_id=x.account_id AND status='active')" if db.execute("SELECT 1 FROM sqlite_master WHERE name='organization_rebuilds'").fetchone() else 'NULL'
    return f"""EXISTS(SELECT 1 FROM tag_analyses x JOIN messages xm USING(account_id,message_id)
        JOIN message_content_state xc USING(account_id,message_id)
        LEFT JOIN message_list_headers xh USING(account_id,message_id)
        JOIN tag_concepts root ON root.id=x.root_id AND root.account_id=x.account_id
        WHERE x.account_id=a.account_id AND x.message_id=a.message_id AND x.version='{VERSION}'
        AND x.review_id IS {review} AND x.content_digest IS xc.digest AND xc.status='complete'
        AND x.subject=xm.subject AND x.sender=xm.sender AND x.headers_json IS COALESCE(xh.headers,'{{}}')
        AND x.uncertain=0 AND root.state='published'
        AND (a.category_id=root.category_id OR EXISTS(SELECT 1 FROM tag_navigation_nodes n
            WHERE n.account_id=x.account_id AND n.root_id=x.root_id AND n.category_id=a.category_id
            AND (n.relationship_id='' OR n.relationship_id=x.relationship_id) AND (n.purpose_id='' OR n.purpose_id=x.purpose_id))))"""
