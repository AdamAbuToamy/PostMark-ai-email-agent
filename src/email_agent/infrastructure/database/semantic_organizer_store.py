"""Durable frames, bounded campaigns and transactional taxonomy proposals."""
import time
from contextlib import closing, contextmanager
from pathlib import Path
from email_agent.application.organization_contract import ScopeReviewPending
import json
import sqlite3
import uuid
from email_agent.application.semantic_mail import digest, feature, discover_facets
from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
from email_agent.domain.message_category import MessageCategoryAssignment
from email_agent.infrastructure.database.category_visibility import active_rebuild


def input_fingerprint(row):
    from email_agent.application.semantic_organizer import row_fingerprint
    return row_fingerprint(row)


from email_agent.infrastructure.database.local_organization_store import LocalOrganizationStore


from email_agent.infrastructure.database.semantic_fit_store import SemanticFitStore


from email_agent.infrastructure.database.navigation_discovery_store import NavigationDiscoveryStore


from email_agent.infrastructure.database.section_layout_store import SectionLayoutStore


class SQLiteSemanticOrganizerStore(LocalOrganizationStore,SemanticFitStore,NavigationDiscoveryStore,SectionLayoutStore):
    HOLD='Semantic sensitivity or unresolved meaning; retain for organization'

    def __init__(self,path,categories):self.path,self.categories=Path(path),Path(categories)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path,timeout=30)) as db:
            db.row_factory=sqlite3.Row
            db.execute('ATTACH DATABASE ? AS taxonomy',(str(self.categories),))
            yield db

    def repair_generated_icons(self,choices):
        """Repair only the unchanged fallback saved by an applied generated creation."""
        from email_agent.domain.category_icons import validate_category_icon
        changed=[]
        with self.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            for category,icon in choices.items():
                validate_category_icon(icon)
                if icon=='folder-open':continue
                current=db.execute("SELECT icon_key FROM taxonomy.categories WHERE id=? AND source='approved'",(category,)).fetchone()
                if not current or current['icon_key']!='folder-open':continue
                creator=None
                for proposal in db.execute("SELECT id,payload FROM semantic_taxonomy_proposals WHERE status='applied'"):
                    plan=json.loads(proposal['payload'])
                    if plan.get('source') not in ('local','gemini','groq','mistral','openrouter','ollama'):continue
                    if any(op.get('kind')=='create' and op.get('id')==category and op.get('icon_key','folder-open')=='folder-open' for op in plan.get('operations',[])):creator=proposal['id'];break
                if not creator:continue
                before=dict(category_id=category,icon_key=current['icon_key']);after=dict(category_id=category,icon_key=icon)
                db.execute('UPDATE taxonomy.categories SET icon_key=? WHERE id=? AND icon_key=?',(icon,category,'folder-open'))
                db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'semantic_icon_repaired',?,?)",(creator,json.dumps(before),json.dumps(after)))
                changed.append(after)
        return changed

    def initialize(self):
        self.initialize_semantic_fit()
        self.initialize_navigation_discovery()
        with self.connect() as db,db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS organizer_schema_versions(version INTEGER PRIMARY KEY);
                INSERT OR IGNORE INTO organizer_schema_versions VALUES(12);
                INSERT OR IGNORE INTO organizer_schema_versions VALUES(13);
                CREATE TABLE IF NOT EXISTS section_plan_checks(
                    account_id TEXT,message_id TEXT,input_fingerprint TEXT,context_revision TEXT,
                    due REAL NOT NULL DEFAULT 0,PRIMARY KEY(account_id,message_id));
                INSERT OR IGNORE INTO organizer_schema_versions VALUES(1);
                CREATE TABLE IF NOT EXISTS semantic_frames(account_id TEXT,message_id TEXT,input_fingerprint TEXT NOT NULL,payload TEXT NOT NULL,source TEXT NOT NULL,version TEXT NOT NULL,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(account_id,message_id));
                CREATE INDEX IF NOT EXISTS semantic_frame_thread ON semantic_frames(account_id,json_extract(payload,'$.thread_key'));
                CREATE INDEX IF NOT EXISTS semantic_frame_entity ON semantic_frames(account_id,json_extract(payload,'$.entity'));
                CREATE TABLE IF NOT EXISTS semantic_frame_history(id INTEGER PRIMARY KEY,account_id TEXT,message_id TEXT,before_json TEXT,after_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS organizer_campaigns(id TEXT PRIMARY KEY,scope TEXT NOT NULL,model TEXT NOT NULL,request_cap INTEGER NOT NULL,body_cap INTEGER NOT NULL,requests_used INTEGER NOT NULL DEFAULT 0,bodies_used INTEGER NOT NULL DEFAULT 0,consented INTEGER NOT NULL DEFAULT 0,status TEXT NOT NULL DEFAULT 'preview',created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS organizer_batches(campaign_id TEXT,ordinal INTEGER,input_json TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',result TEXT,PRIMARY KEY(campaign_id,ordinal));
                CREATE TABLE IF NOT EXISTS organizer_cache(fingerprint TEXT PRIMARY KEY,result TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS semantic_taxonomy_proposals(id TEXT PRIMARY KEY,account_id TEXT,proposal_key TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'suggested',fingerprint TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(account_id,proposal_key));
                CREATE TABLE IF NOT EXISTS semantic_taxonomy_audit(id INTEGER PRIMARY KEY,proposal_id TEXT,action TEXT,before_json TEXT,after_json TEXT,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS semantic_profiles(account_id TEXT,category_id TEXT,definition TEXT NOT NULL,approved INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(account_id,category_id));
                CREATE TABLE IF NOT EXISTS semantic_policies(id TEXT PRIMARY KEY,account_id TEXT,target_category TEXT,conditions TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,proposal_id TEXT);
                CREATE TABLE IF NOT EXISTS semantic_relationships(account_id TEXT,message_id TEXT,other_id TEXT,kind TEXT,basis TEXT,confidence REAL,PRIMARY KEY(account_id,message_id,other_id,kind));
                CREATE TABLE IF NOT EXISTS organizer_recurring(account_id TEXT PRIMARY KEY,enabled INTEGER NOT NULL DEFAULT 0,policy TEXT NOT NULL,consented_at TEXT,last_campaign TEXT);
                CREATE TABLE IF NOT EXISTS organizer_daily_budget(day TEXT PRIMARY KEY,used INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS taxonomy.category_aliases(alias TEXT PRIMARY KEY,target TEXT NOT NULL);
                UPDATE organizer_campaigns SET status='needs_attention' WHERE status IN ('running','ready')
                    AND EXISTS(SELECT 1 FROM organizer_batches b WHERE b.campaign_id=organizer_campaigns.id AND b.status='failed')
                    AND NOT EXISTS(SELECT 1 FROM organizer_batches b WHERE b.campaign_id=organizer_campaigns.id AND b.status IN ('pending','running'));
                INSERT OR IGNORE INTO organizer_schema_versions VALUES(2);
                CREATE TABLE IF NOT EXISTS organizer_walk(account_id TEXT,stage TEXT,cursor TEXT NOT NULL,PRIMARY KEY(account_id,stage));
                INSERT OR IGNORE INTO organizer_schema_versions VALUES(5);
                CREATE TABLE IF NOT EXISTS semantic_pattern_seeded(proposal_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS semantic_content_patterns(account_id TEXT,signature TEXT,target_category TEXT,proposal_id TEXT,definition TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,PRIMARY KEY(account_id,signature,target_category));
                INSERT OR IGNORE INTO organizer_schema_versions VALUES(6);
            ''')
            needs_rebase=not db.execute('SELECT 1 FROM organizer_schema_versions WHERE version=3').fetchone()
            old_rows=db.execute('SELECT account_id,message_id,input_fingerprint FROM semantic_frames').fetchall() if needs_rebase else []
        self.initialize_local_policy()
        with self.connect() as db,db:
            if not db.execute('SELECT 1 FROM organizer_schema_versions WHERE version=7').fetchone():
                # Legacy approved drafts predate account-scoped publication.
                # Repair only where creation history and real membership agree.
                for category in db.execute("SELECT id FROM taxonomy.categories c WHERE c.id LIKE 'sem_%' AND NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts o WHERE o.category_id=c.id)").fetchall():
                    creators=[]
                    for proposal in db.execute("SELECT id,account_id,payload FROM semantic_taxonomy_proposals WHERE status='applied'"):
                        if any(op['kind']=='create' and op['id']==category[0] for op in json.loads(proposal['payload'])['operations']):creators.append(proposal)
                    owners={r['account_id'] for r in creators}|{r[0] for r in db.execute('SELECT DISTINCT account_id FROM message_category_assignments WHERE category_id=?',(category[0],))}
                    if creators and len(owners)==1:
                        owner=next(iter(owners))
                        db.execute('INSERT OR IGNORE INTO taxonomy.local_category_accounts VALUES(?,?)',(category[0],owner))
                        db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'account_scope_repaired',?)",(creators[0]['id'],json.dumps(dict(category_id=category[0],account_id=owner))))
                db.execute('INSERT OR IGNORE INTO organizer_schema_versions VALUES(7)')
            if not db.execute('SELECT 1 FROM organizer_schema_versions WHERE version=8').fetchone():
                # Only retries consumed by the obsolete WAL guard are restored.
                blocked=db.execute("""SELECT t.* FROM local_tool_attempts t JOIN semantic_taxonomy_proposals p ON p.id=t.proposal_id
                    WHERE p.status='approved' AND t.fingerprint=p.fingerprint AND EXISTS(SELECT 1 FROM local_organization_audit a
                    WHERE a.account_id=t.account_id AND json_extract(a.payload,'$.proposal_id')=t.proposal_id
                    AND json_extract(a.payload,'$.error')='Atomic taxonomy publication requires rollback journals; no change applied')""").fetchall()
                for row in blocked:
                    db.execute('UPDATE local_tool_attempts SET attempts=0 WHERE account_id=? AND proposal_id=? AND fingerprint=?',(row['account_id'],row['proposal_id'],row['fingerprint']))
                    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'publication_retry_enabled',?)",(row['proposal_id'],json.dumps({'previous_attempts':row['attempts'],'reason':'Native rollback journal publication repaired'})))
                db.execute('INSERT OR IGNORE INTO organizer_schema_versions VALUES(8)')
        from email_agent.infrastructure.database.organization_monitor import initialize_monitor
        with self.connect() as db,db:initialize_monitor(db)
        if needs_rebase:
            from email_agent.application.semantic_organizer import row_fingerprint
            for old in old_rows:
                row=self.message_row(old['account_id'],old['message_id'])
                if row and old['input_fingerprint']==row_fingerprint(row,include_labels=True):
                    with self.connect() as db,db:db.execute('UPDATE semantic_frames SET input_fingerprint=? WHERE account_id=? AND message_id=? AND input_fingerprint=?',(input_fingerprint(row),old['account_id'],old['message_id'],old['input_fingerprint']))
            with self.connect() as db,db:db.execute('INSERT OR IGNORE INTO organizer_schema_versions VALUES(3)')

    def snapshot(self,account,limit=10000,balanced=False):
        with self.connect() as db:
            order="ROW_NUMBER() OVER (PARTITION BY a.category_id,json_extract(f.payload,'$.primary_intent') ORDER BY m.internal_date_ms DESC),m.internal_date_ms DESC" if balanced else 'm.internal_date_ms DESC,m.message_id'
            rows=db.execute('''SELECT m.*,h.headers,b.body_text,c.status content_status,a.category_id,a.source assignment_source,a.status,a.reason,a.rule_version,
                f.payload semantic_json,f.input_fingerprint
                FROM messages m LEFT JOIN message_list_headers h USING(account_id,message_id)
                LEFT JOIN message_search_content b USING(account_id,message_id)
                LEFT JOIN message_content_state c USING(account_id,message_id)
                LEFT JOIN message_category_assignments a USING(account_id,message_id)
                LEFT JOIN semantic_frames f USING(account_id,message_id)
                WHERE m.account_id=? ORDER BY '''+order+' LIMIT ?',(account,limit)).fetchall()
        return [self.row(row) for row in rows]

    def grouping_snapshot(self,account):return self.snapshot(account,balanced=True)

    def profile_frames(self,account):
        """Same bounded order as grouping_snapshot, without bodies/header copies."""
        with self.connect() as db:
            rows=db.execute("""SELECT a.category_id,f.payload FROM messages m
                LEFT JOIN message_category_assignments a USING(account_id,message_id)
                LEFT JOIN semantic_frames f USING(account_id,message_id) WHERE m.account_id=?
                ORDER BY ROW_NUMBER() OVER(PARTITION BY a.category_id,json_extract(f.payload,'$.primary_intent') ORDER BY m.internal_date_ms DESC),m.internal_date_ms DESC LIMIT 10000""",(account,))
            for category,payload in rows:
                if payload:yield category or 'other',json.loads(payload)


    def grouping_revision(self,account):
        from email_agent.application.semantic_mail import digest
        with self.connect() as db:
            # Startup installs account-scoped triggers for changes to saved evidence.
            # Do not deserialize the entire mailbox merely to test whether it changed.
            available=db.execute("SELECT 1 FROM sqlite_master WHERE name='organization_read_revisions'").fetchone()
            revision=db.execute('SELECT revision FROM organization_read_revisions WHERE account_id=?',(account,)).fetchone() if available else None
            if revision is not None:
                rows=['durable-read-revision-1',revision[0]]
            else:
                # Standalone tools/older fixtures retain the exact uncached behavior.
                rows=[tuple(r) for r in db.execute('SELECT f.message_id,f.input_fingerprint,f.payload,a.category_id,a.source,a.status FROM semantic_frames f LEFT JOIN message_category_assignments a USING(account_id,message_id) WHERE f.account_id=? ORDER BY f.message_id',(account,))]
        return digest([rows,self.catalog(account),self.local_policy(account),[(p['id'],p['status']) for p in self.proposals(account)]])

    def grouping_checkpoint(self,account,revision=None,stage='group_complete'):
        with self.connect() as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS organizer_walk(account_id TEXT,stage TEXT,cursor TEXT NOT NULL,PRIMARY KEY(account_id,stage))')
            if revision is not None:db.execute("INSERT INTO organizer_walk VALUES(?,?,?) ON CONFLICT(account_id,stage) DO UPDATE SET cursor=excluded.cursor",(account,stage,revision))
            row=db.execute('SELECT cursor FROM organizer_walk WHERE account_id=? AND stage=?',(account,stage)).fetchone()
            return row[0] if row else None

    def walk(self,account,limit):
        """Persisted full-mailbox local walk; a recent preview is not coverage."""
        with self.connect() as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS organizer_walk(account_id TEXT,stage TEXT,cursor TEXT NOT NULL,PRIMARY KEY(account_id,stage))')
            row=db.execute("SELECT cursor FROM organizer_walk WHERE account_id=? AND stage='local'",(account,)).fetchone()
            cursor=row[0] if row else ''
            ids=[r[0] for r in db.execute('SELECT message_id FROM messages WHERE account_id=? AND message_id>? ORDER BY message_id LIMIT ?',(account,cursor,limit))]
            if not ids:ids=[r[0] for r in db.execute('SELECT message_id FROM messages WHERE account_id=? ORDER BY message_id LIMIT ?',(account,limit))]
            db.execute("INSERT INTO organizer_walk VALUES(?,'local',?) ON CONFLICT(account_id,stage) DO UPDATE SET cursor=excluded.cursor",(account,ids[-1] if ids else ''))
        return [r for id in ids if (r:=self.message_row(account,id)) is not None]

    def review_member_ids(self,account,name,offset=0,frozen_ids=()):
        """All unique pending members, bounded evidence page; never infer."""
        with self.connect() as db:
            where="""f.account_id=? AND json_extract(f.payload,'$.rebuild_id')=(SELECT id FROM organization_rebuilds WHERE account_id=? AND status='active')
                AND json_extract(f.payload,'$.review_decision_version')='direct-review-1' AND json_extract(f.payload,'$.attributes.category_name')=?
                AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.quality_verified')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL
                AND a.source!='manual' AND a.category_id='other' AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))"""
            joins='semantic_frames f JOIN message_category_assignments a USING(account_id,message_id) JOIN messages m USING(account_id,message_id)'
            args=(account,account,name)
            query='SELECT f.message_id message_id FROM '+joins+' WHERE '+where+' UNION SELECT value message_id FROM json_each(?)'
            args=(*args,json.dumps(list(frozen_ids)))
            total=db.execute('SELECT count(*) FROM ('+query+')',args).fetchone()[0]
            ids=[r[0] for r in db.execute('SELECT message_id FROM ('+query+') ORDER BY message_id LIMIT 8 OFFSET ?',(*args,offset))]
            return ids,total

    def planning_groups(self,account,limit=8):
        """Rotate semantic purposes across all ages, with bounded representative IDs."""
        with self.connect() as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS organizer_walk(account_id TEXT,stage TEXT,cursor TEXT NOT NULL,PRIMARY KEY(account_id,stage))')
            previous=db.execute("SELECT cursor FROM organizer_walk WHERE account_id=? AND stage='taxonomy'",(account,)).fetchone()
            cursor=previous[0] if previous else ''
            direct="json_extract(f.payload,'$.review_decision_version')='direct-review-1'"
            purpose="CASE WHEN ("+direct+" OR json_extract(f.payload,'$.section_proposal_quality_verified')=1) AND json_extract(f.payload,'$.attributes.category_scope') IS NOT NULL THEN json_extract(f.payload,'$.attributes.category_name') ELSE json_extract(f.payload,'$.primary_intent') END"
            scope="(a.category_id='other' OR json_extract(f.payload,'$.section_proposal_quality_verified')=1 AND json_extract(f.payload,'$.attributes.category_scope') IS NOT NULL)"
            if self.canonical_mode():scope="(((COALESCE("+direct+",0)=0 AND (json_extract(f.payload,'$.section_proposal_quality_verified')=1 OR json_extract(f.payload,'$.taxonomy_quality_verified')=1)) OR ("+direct+" AND a.category_id='other')) AND json_extract(f.payload,'$.attributes.category_scope') IS NOT NULL)"
            review=active_rebuild(db,account)
            db.create_function('current_review',0,lambda:review,deterministic=True)
            scope+=" AND (current_review() IS NULL OR json_extract(f.payload,'$.rebuild_id')=current_review())"
            scope+=" AND NOT EXISTS(SELECT 1 FROM messages eligible_mail,json_each(eligible_mail.label_ids) excluded WHERE eligible_mail.account_id=f.account_id AND eligible_mail.message_id=f.message_id AND excluded.value IN ('TRASH','SPAM'))"
            query=f"""SELECT {purpose} purpose,COUNT(*) n FROM semantic_frames f
                JOIN message_category_assignments a USING(account_id,message_id) JOIN message_content_state c USING(account_id,message_id)
                WHERE f.account_id=? AND {scope} AND a.source!='manual' AND c.status='complete'
                AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL
                AND json_extract(f.payload,'$.confidence')>=.85 AND {purpose}>?
                GROUP BY purpose ORDER BY purpose LIMIT ?"""
            groups=db.execute(query,(account,cursor,limit)).fetchall()
            if not groups:groups=db.execute(query,(account,'',limit)).fetchall()
            selected=[]
            for group in groups:
                ids=[r[0] for r in db.execute(f"""SELECT f.message_id FROM semantic_frames f JOIN message_category_assignments a USING(account_id,message_id)
                    JOIN message_content_state c USING(account_id,message_id) JOIN messages m USING(account_id,message_id)
                    WHERE f.account_id=? AND {scope} AND a.source!='manual' AND c.status='complete'
                    AND {purpose}=? AND json_extract(f.payload,'$.understood')=1
                    AND json_extract(f.payload,'$.analysis_reason') IS NULL AND json_extract(f.payload,'$.confidence')>=.85
                    ORDER BY ROW_NUMBER() OVER(PARTITION BY COALESCE(json_extract(f.payload,'$.thread_key'),m.sender) ORDER BY f.message_id),f.message_id LIMIT 8""",(account,group['purpose']))]
                selected.append((group['purpose'],ids,group['n']))
            db.execute("INSERT INTO organizer_walk VALUES(?,'taxonomy',?) ON CONFLICT(account_id,stage) DO UPDATE SET cursor=excluded.cursor",(account,groups[-1]['purpose'] if groups else ''))
        return [(name,[dict(r,group_size=count) for id in ids if (r:=self.message_row(account,id))]) for name,ids,count in selected]

    def semantic_counts(self,account):
        from collections import Counter
        states=Counter();causes=Counter();sources=Counter();count=0
        with self.connect() as db:
            rows=db.execute('''SELECT a.source,f.source frame_source,json_extract(f.payload,'$.understood') understood,
                json_extract(f.payload,'$.analysis_reason') reason,json_extract(f.payload,'$.sensitivities') sensitivities,c.status content_status
                FROM messages m LEFT JOIN message_category_assignments a USING(account_id,message_id)
                LEFT JOIN semantic_frames f USING(account_id,message_id) LEFT JOIN message_content_state c USING(account_id,message_id) WHERE m.account_id=?''',(account,))
            for r in rows:
                count+=1
                if r['source']=='manual':states['protected']+=1
                elif r['content_status']!='complete' or not r['understood'] or r['reason']:
                    states['awaiting_analysis']+=1;causes['body_missing' if r['content_status']!='complete' else r['reason'] or 'not_analyzed']+=1
                elif set(json.loads(r['sensitivities'] or '[]'))&{'financial','transactional','security','personal'}:states['protected']+=1
                else:states['organized']+=1
                if r['frame_source']:sources[r['frame_source']]+=1
        return dict(indexed=count,states=dict(states),awaiting_causes=dict(causes),sources=dict(sources))

    def message_row(self,account,id):
        return self.message_rows(account,[id]).get(id)

    def message_rows(self,account,ids):
        if not ids:return {}
        if len(ids)>16:raise ValueError('Message evidence reads are bounded to16 rows')
        with self.connect() as db:
            rows=db.execute('''SELECT m.*,h.headers,b.body_text,c.status content_status,c.digest content_digest,a.category_id,a.source assignment_source,a.status,a.reason,a.rule_version,
                f.payload semantic_json,f.input_fingerprint FROM messages m
                LEFT JOIN message_list_headers h USING(account_id,message_id)
                LEFT JOIN message_search_content b USING(account_id,message_id)
                LEFT JOIN message_content_state c USING(account_id,message_id)
                LEFT JOIN message_category_assignments a USING(account_id,message_id)
                LEFT JOIN semantic_frames f USING(account_id,message_id)
                WHERE m.account_id=? AND m.message_id IN ('''+','.join('?' for _ in ids)+')',(account,*ids)).fetchall()
            result={row['message_id']:self.row(row) for row in rows}
            rebuild=active_rebuild(db,account)
            if rebuild:
                from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
                for row in result.values():
                    row['rebuild_id']=rebuild
                    row['rejected_categories']=FreshOrganizationStore.rejected(db,account,row['message_id'],input_fingerprint(row))
                reading=db.execute("SELECT result FROM organizer_cache WHERE fingerprint=?",(self.navigation_reading_key(account,rebuild),)).fetchone()
                try:context=json.loads(reading[0]) if reading else {}
                except (ValueError,TypeError):context={}
                if isinstance(context,dict) and context.get("request_key"):
                    for row in result.values():row["navigation_revision"]=context["request_key"]
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='important_contacts'").fetchone():
                from email.utils import parseaddr
                contacts={r[0] for r in db.execute('SELECT address FROM important_contacts WHERE account_id=?',(account,))}
                for row in result.values():row['important_contact']=parseaddr(row['sender'])[1].casefold() in contacts
            return result

    @staticmethod
    def row(row):
        result=dict(account_id=row['account_id'],message_id=row['message_id'],sender=row['sender'],subject=row['subject'],
            internal_date_ms=row['internal_date_ms'],labels=json.loads(row['label_ids']) if row['labels_known'] else None,
            headers=json.loads(row['headers']) if row['headers'] else {},body=(row['body_text'] or ''),
            decision=dict(category_id=row['category_id'],source=row['assignment_source'],status=row['status'],reason=row['reason'] or '',rule_version=row['rule_version']),
            content_digest=row['content_digest'] if 'content_digest' in row.keys() else None,content_complete=row['content_status']=='complete' if 'content_status' in row.keys() else False,semantic=json.loads(row['semantic_json']) if row['semantic_json'] else None,input_fingerprint=row['input_fingerprint'])
        return result

    def put_frame(self,row,frame,version):
        canonical=self.canonical_mode()
        if canonical:
            from email_agent.domain.canonical_taxonomy import primary_id
            target=frame.get('suggested_category_id')
            from email_agent.domain.navigation import ancestry
            with self.connect() as db:
                hierarchy=[dict(id=h["category_id"],parent_id=h["parent_id"],kind=h["kind"])
                    for h in db.execute("SELECT category_id,parent_id,kind FROM taxonomy.category_hierarchy WHERE state='published'")]
            path=ancestry(target,hierarchy)
            frame.setdefault('dimensions',{})['primary_category']=path[0]["id"] if path else primary_id(target)
        payload=json.dumps(frame,sort_keys=True);fingerprint=input_fingerprint(row)
        with self.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            current=db.execute('''SELECT m.*,h.headers,b.body_text,c.status content_status,a.category_id,a.source assignment_source,a.status,a.reason,a.rule_version,NULL semantic_json,NULL input_fingerprint
                FROM messages m LEFT JOIN message_list_headers h USING(account_id,message_id)
                LEFT JOIN message_search_content b USING(account_id,message_id) LEFT JOIN message_content_state c USING(account_id,message_id) LEFT JOIN message_category_assignments a USING(account_id,message_id)
                WHERE m.account_id=? AND m.message_id=?''',(row['account_id'],row['message_id'])).fetchone()
            if not current or input_fingerprint(self.row(current))!=fingerprint:raise ValueError('Message evidence changed during analysis; retain current user decision')
            old=db.execute('SELECT payload,input_fingerprint FROM semantic_frames WHERE account_id=? AND message_id=?',(row['account_id'],row['message_id'])).fetchone()
            if old and old['payload']==payload and old['input_fingerprint']==fingerprint:return False
            db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(row['account_id'],row['message_id'],old['payload'] if old else None,payload))
            db.execute('''INSERT INTO semantic_frames(account_id,message_id,input_fingerprint,payload,source,version) VALUES(?,?,?,?,?,?)
                ON CONFLICT(account_id,message_id) DO UPDATE SET input_fingerprint=excluded.input_fingerprint,payload=excluded.payload,source=excluded.source,version=excluded.version,updated_at=CURRENT_TIMESTAMP''',(row['account_id'],row['message_id'],fingerprint,payload,frame['source'],version))
            if canonical:
                from email_agent.application.academic_metadata import needs_academic_metadata
                for dimension,needed in [('workflow',frame.get('workflow_needs_escalation')),('document',frame.get('document_quality_verified') is not True or needs_academic_metadata(frame))]:
                    if needed:db.execute("INSERT INTO semantic_dimension_reviews(account_id,message_id,dimension,reason,input_fingerprint,state) VALUES(?,?,?,?,?,'pending') ON CONFLICT(account_id,message_id,dimension) DO UPDATE SET reason=excluded.reason,state=CASE WHEN semantic_dimension_reviews.input_fingerprint!=excluded.input_fingerprint THEN 'pending' ELSE semantic_dimension_reviews.state END,due=CASE WHEN semantic_dimension_reviews.input_fingerprint!=excluded.input_fingerprint THEN 0 ELSE semantic_dimension_reviews.due END,attempts=CASE WHEN semantic_dimension_reviews.input_fingerprint!=excluded.input_fingerprint THEN 0 ELSE semantic_dimension_reviews.attempts END,input_fingerprint=excluded.input_fingerprint",(row['account_id'],row['message_id'],dimension,'Independent capability not established; primary classification retained',fingerprint))
                    else:db.execute('DELETE FROM semantic_dimension_reviews WHERE account_id=? AND message_id=? AND dimension=?',(row['account_id'],row['message_id'],dimension))
            if set(frame['sensitivities'])&{'financial','transactional','security','personal'}:
                db.execute("INSERT OR IGNORE INTO cleanup_protections(account_id,scope,identity,reason) VALUES(?,'message',?,?)",(row['account_id'],row['message_id'],self.HOLD))
            # Exact provider threads or same-domain/reference evidence, never a
            # company name alone. Existing links retain their earlier evidence.
            own_refs={r['key'] for r in frame.get('references',[])}
            others=db.execute("SELECT message_id,payload FROM semantic_frames WHERE account_id=? AND message_id<>? AND ((? IS NOT NULL AND json_extract(payload,'$.thread_key')=?) OR (?=1 AND json_extract(payload,'$.entity')=?))",(row['account_id'],row['message_id'],frame.get('thread_key'),frame.get('thread_key'),int(bool(own_refs)),frame.get('entity'))).fetchall()
            for other in others:
                payload_other=json.loads(other['payload']);kind=None
                if frame.get('thread_key') and frame['thread_key']==payload_other.get('thread_key'):kind='provider_thread'
                elif frame.get('entity')==payload_other.get('entity') and own_refs&{r['key'] for r in payload_other.get('references',[])}:kind='shared_reference'
                if kind:db.execute('INSERT OR IGNORE INTO semantic_relationships VALUES(?,?,?,?,?,?)',(row['account_id'],row['message_id'],other['message_id'],kind,'observed',1.0))
            for other_id in frame.get('related_ids',[]):
                if other_id!=row['message_id'] and db.execute('SELECT 1 FROM messages WHERE account_id=? AND message_id=?',(row['account_id'],other_id)).fetchone():
                    db.execute('INSERT OR REPLACE INTO semantic_relationships VALUES(?,?,?,?,?,?)',(row['account_id'],row['message_id'],other_id,'semantic_relation','AI interpretation',frame['confidence']))
        return True

    def assign_semantic(self,row,frame):
        from email_agent.application.classify_messages import decide
        from email_agent.domain.message import EmailMessage
        target=frame['suggested_category_id'];account,id=row['account_id'],row['message_id']
        if not self.frame_fit_verified(row,frame):return False
        if row['decision']['source']=='manual' or (target==row['decision']['category_id'] and row['decision']['status']=='classified'):return False
        local,status,reason=decide(EmailMessage(id,account,row['sender'],row['subject']),row['body'])
        from email_agent.application.semantic_mail import supported_semantic_purpose
        understood_other=target=='other' and row['decision']['category_id']=='other' and supported_semantic_purpose(frame)
        from email_agent.domain.canonical_taxonomy import primary_id
        canonical=self.canonical_mode()
        equivalent=canonical and primary_id(local) and primary_id(local)==primary_id(target)
        from email_agent.application.semantic_mail import local_frame,paid_purchase_target
        paid_receipt=frame.get('quality_verified') and not frame.get('analysis_reason') and paid_purchase_target(local_frame(row),target)
        active={c['id'] for c in self.catalog(account)}
        if target not in active:return False
        if frame.get('review_decision_version')!='direct-review-1' and ((target=='other' and not understood_other) or (status=='classified' and reason.startswith(('content_','explicit_submitted_application_')) and local!=target and not equivalent and not paid_receipt)):return False
        if target=='job_applications':
            from email_agent.application.job_evidence import employment_evidence
            from email_agent.application.semantic_mail import supported_application_frame
            semantic_application=supported_application_frame(frame)
            if reason=='recruitment_advertisement' or not (employment_evidence(row['subject'],row['sender'],row['body']) or semantic_application):return False
        with self.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            current=db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,id)).fetchone()
            if not current or current['source']=='manual' or any(current[key]!=value for key,value in row['decision'].items()):raise ValueError('Classification changed during semantic analysis')
            if not db.execute("SELECT 1 FROM taxonomy.categories WHERE id=? AND source!='retired'",(target,)).fetchone():raise ValueError('Category is no longer active')
            changed=SQLiteMessageCategoryRepository._put_in_transaction(db,MessageCategoryAssignment(account,id,target,'automatic','classified','semantic_full_message_evidence','semantic-full-1'))
            if changed and frame.get('review_decision_version')=='direct-review-1' and target!='other':
                db.execute("UPDATE hybrid_tasks SET status='classified',reason='Saved model decision bound to approved category',due=0,lease=0 WHERE account_id=? AND message_id=? AND lease<=?",(account,id,time.time()))
            db.execute("INSERT INTO message_attention VALUES(?,?,'protected') ON CONFLICT(account_id,message_id) DO UPDATE SET state='protected'",(account,id))
            return bool(changed)

    def create_campaign(self,scope,model,request_cap,body_cap,batches):
        id=uuid.uuid4().hex
        with self.connect() as db,db:
            db.execute('INSERT INTO organizer_campaigns(id,scope,model,request_cap,body_cap) VALUES(?,?,?,?,?)',(id,json.dumps(scope),model,request_cap,body_cap))
            for ordinal,batch in enumerate(batches):db.execute('INSERT INTO organizer_batches(campaign_id,ordinal,input_json) VALUES(?,?,?)',(id,ordinal,json.dumps(batch)))
        return id

    def campaign(self,id):
        with self.connect() as db:
            row=db.execute('SELECT * FROM organizer_campaigns WHERE id=?',(id,)).fetchone()
            if not row:raise ValueError('Unknown organizing scope')
            return dict(row)|{'scope':json.loads(row['scope'])}

    def consent(self,id):
        with self.connect() as db,db:
            db.execute("UPDATE organizer_campaigns SET consented=1,status='ready' WHERE id=? AND status IN ('preview','needs_attention')",(id,))

    def batches(self,id):
        with self.connect() as db:
            return [dict(row)|{'input':json.loads(row['input_json'])} for row in db.execute('SELECT * FROM organizer_batches WHERE campaign_id=? ORDER BY ordinal',(id,))]

    def claim_batch(self,id,ordinal):
        with self.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            campaign=db.execute('SELECT * FROM organizer_campaigns WHERE id=?',(id,)).fetchone()
            row=db.execute('SELECT status FROM organizer_batches WHERE campaign_id=? AND ordinal=?',(id,ordinal)).fetchone()
            if not campaign or not campaign['consented'] or campaign['status'] not in ('ready','running') or not row or row['status']!='pending':return False
            db.execute("UPDATE organizer_batches SET status='running' WHERE campaign_id=? AND ordinal=?",(id,ordinal))
            db.execute("UPDATE organizer_campaigns SET status='running' WHERE id=?",(id,))
            return True

    def reserve_request(self,id,day=None,daily_cap=0):
        with self.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT request_cap,requests_used,consented FROM organizer_campaigns WHERE id=?',(id,)).fetchone()
            if not row or not row['consented'] or row['requests_used']>=row['request_cap']:return False
            if day:
                db.execute('INSERT OR IGNORE INTO organizer_daily_budget(day) VALUES(?)',(day,))
                if db.execute('SELECT used FROM organizer_daily_budget WHERE day=?',(day,)).fetchone()[0]>=daily_cap:return False
                db.execute('UPDATE organizer_daily_budget SET used=used+1 WHERE day=?',(day,))
            db.execute('UPDATE organizer_campaigns SET requests_used=requests_used+1 WHERE id=?',(id,))
            return True

    def reserve_body(self,id):
        with self.connect() as db,db:
            cursor=db.execute('UPDATE organizer_campaigns SET bodies_used=bodies_used+1 WHERE id=? AND consented=1 AND bodies_used<body_cap',(id,))
            return cursor.rowcount==1

    def finish_batch(self,id,ordinal,status,result):
        with self.connect() as db,db:
            db.execute('UPDATE organizer_batches SET status=?,result=? WHERE campaign_id=? AND ordinal=?',(status,json.dumps(result),id,ordinal))
            remaining=db.execute("SELECT COUNT(*) FROM organizer_batches WHERE campaign_id=? AND status!='done'",(id,)).fetchone()[0]
            if not remaining:db.execute("UPDATE organizer_campaigns SET status='completed' WHERE id=?",(id,))
            elif status=='failed' or not db.execute("SELECT 1 FROM organizer_batches WHERE campaign_id=? AND status IN ('pending','running')",(id,)).fetchone():db.execute("UPDATE organizer_campaigns SET status='needs_attention' WHERE id=?",(id,))

    def cache(self,key,result=None):
        with self.connect() as db,db:
            if result is not None:db.execute('INSERT OR REPLACE INTO organizer_cache VALUES(?,?)',(key,result));return result
            row=db.execute('SELECT result FROM organizer_cache WHERE fingerprint=?',(key,)).fetchone()
            return row[0] if row else None

    def catalog(self,account=None):
        with self.connect() as db:
            rows=[dict(row) for row in db.execute("SELECT id,name,source,icon_key FROM taxonomy.categories WHERE source!='retired' AND (? IS NULL OR NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts v WHERE v.category_id=taxonomy.categories.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts v WHERE v.category_id=taxonomy.categories.id AND v.account_id=?)) ORDER BY name",(account,account))]
            from email_agent.infrastructure.database.category_visibility import archived_ids
            hidden=archived_ids(db,account)
            return [r for r in rows if r['id'] not in hidden]

    def section_observations(self,account):
        with self.connect() as db,db:
            from email_agent.domain.document_types import document_type
            db.create_function('document_kind',1,document_type,deterministic=True)
            cursor=db.execute('SELECT position FROM canonical_draft_cursors WHERE account_id=?',(account,)).fetchone();position=cursor[0] if cursor else ''
            rows=db.execute("""WITH eligible AS (SELECT f.message_id,f.payload,CASE WHEN h.kind='section' THEN h.parent_id ELSE h.category_id END parent_id,
                json_extract(f.payload,'$.dimensions.document_type') document_type FROM semantic_frames f
                JOIN message_category_assignments a USING(account_id,message_id) JOIN message_content_state c USING(account_id,message_id)
                JOIN taxonomy.category_hierarchy h ON h.category_id=a.category_id
                JOIN messages m USING(account_id,message_id)
                WHERE f.account_id=? AND a.source!='manual' AND h.state='published' AND h.kind IN ('root','section') AND c.status='complete'
                AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))
                AND NOT EXISTS(SELECT 1 FROM semantic_policies p WHERE p.account_id=a.account_id AND p.target_category=a.category_id AND p.enabled=1
                    AND document_kind(json_extract(p.conditions,'$.document_type'))=document_kind(json_extract(f.payload,'$.dimensions.document_type')))
                AND json_extract(f.payload,'$.document_quality_verified')=1
                AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL),
                ranked AS (SELECT *,parent_id||':'||document_type cluster_key,
                    COUNT(*) OVER(PARTITION BY parent_id,document_type) cluster_size,
                    ROW_NUMBER() OVER(PARTITION BY parent_id,document_type ORDER BY message_id) ordinal FROM eligible)
                , chosen AS (SELECT DISTINCT cluster_key FROM ranked WHERE cluster_size>=3
                    AND document_type NOT IN ('unknown','other','message','notification','update','correspondence','conversation')
                    ORDER BY CASE WHEN cluster_key>? THEN 0 ELSE 1 END,cluster_key LIMIT 4)
                SELECT ranked.* FROM ranked JOIN chosen USING(cluster_key) WHERE ordinal<=16
                ORDER BY CASE WHEN cluster_key>? THEN 0 ELSE 1 END,cluster_key,ordinal""",(account,position,position)).fetchall()
            if rows:db.execute('INSERT INTO canonical_draft_cursors VALUES(?,?) ON CONFLICT(account_id) DO UPDATE SET position=excluded.position',(account,rows[-1]['cluster_key']))
            return [dict(message_id=r['message_id'],parent_id=r['parent_id'],cluster_size=r['cluster_size'],frame=json.loads(r['payload'])) for r in rows]

    def retitle_discovered_category(self,account,expected,name,reason,rows,analysis):
        """Rename a local discovered root; preserve ID, approved scope and members."""
        from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction
        from email_agent.application.semantic_organizer import row_fingerprint
        from email_agent.application.navigation_labels import require_english_navigation
        from email_agent.application.semantic_fit import contract,scope_contract,scope_hash,usable_scope,scope_audit_current
        require_english_navigation(name)
        guarded=self.fit_required(account)
        renamed=dict(expected,name=name)
        old_hash,new_hash=scope_hash(expected),scope_hash(renamed)
        with taxonomy_transaction(self.path,self.categories) as db:
            if guarded:
                review=db.execute("SELECT payload FROM semantic_scope_audits WHERE account_id=? AND scope_hash=?",(account,new_hash)).fetchone()
                audit=json.loads(review[0]) if review else {}
                if not (scope_audit_current(audit,renamed) and audit.get("qualified") is True and usable_scope(audit,renamed)):
                    raise ValueError("A renamed title requires current qualified scope review")
            actual=db.execute("SELECT c.name,h.kind,h.state FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE c.id=?",(expected["id"],)).fetchone()
            owners={r[0] for r in db.execute("SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?",(expected["id"],))}
            if not actual or actual["name"]!=expected["name"] or actual["kind"]!="root" or actual["state"]!="published" or owners!={account}:
                raise ValueError("Only unchanged account-local discovered roots can be retitled")
            profile=db.execute("SELECT definition FROM semantic_profiles WHERE account_id=? AND category_id=?",(account,expected["id"])).fetchone()
            current_scope=json.loads(profile[0]).get("purpose","") if profile else ""
            if current_scope!=expected.get("purpose",""):raise ValueError("Approved scope changed during rename")
            if len(rows)<3:raise ValueError("A collection is required for renaming")
            branch={r[0] for r in db.execute("""WITH RECURSIVE branch(id,depth) AS (
                SELECT ?,1 UNION ALL
                SELECT h.category_id,b.depth+1 FROM taxonomy.category_hierarchy h
                JOIN branch b ON h.parent_id=b.id
                JOIN taxonomy.local_category_accounts o ON o.category_id=h.category_id AND o.account_id=?
                WHERE h.state='published' AND b.depth<3)
                SELECT id FROM branch""",(expected["id"],account))}
            for row in rows:
                assignment=db.execute("SELECT category_id FROM message_category_assignments WHERE account_id=? AND message_id=?",(account,row["message_id"])).fetchone()
                if not assignment or assignment["category_id"] not in branch:
                    raise ValueError("Rename evidence no longer belongs to this parent")
                current=db.execute("SELECT input_fingerprint,payload FROM semantic_frames WHERE account_id=? AND message_id=?",(account,row["message_id"])).fetchone()
                if not current or current[0]!=row_fingerprint(row) or json.loads(current[1]).get("taxonomy_policy")!="organic-taxonomy-3":
                    raise ValueError("Current organic model evidence required")
            if db.execute("""SELECT 1 FROM taxonomy.categories c JOIN taxonomy.local_category_accounts o ON o.category_id=c.id
                WHERE o.account_id=? AND c.id!=? AND lower(trim(c.name))=lower(trim(?)) AND c.source!='retired'""",(account,expected["id"],name)).fetchone():
                raise ValueError("Rename cannot duplicate another category")
            if guarded and old_hash!=new_hash:
                # Only the display title changes: the immutable membership
                # predicate is exactly equal (checked above). Preserve valid
                # entailment proofs, including descendants' root proofs, with
                # explicit provenance and a reversible frame-history entry.
                for saved in db.execute("SELECT message_id,payload FROM semantic_frames WHERE account_id=? AND instr(payload,?)>0",(account,old_hash)):
                    frame=json.loads(saved["payload"]);changed=False
                    proofs=[frame.get("semantic_fit"),frame.get("section_fit"),*(frame.get("navigation_fits") or {}).values()]
                    for proof in proofs:
                        if isinstance(proof,dict) and proof.get("scope_hash")==old_hash and proof.get("contract")==contract() and proof.get("verdict")=="fit":
                            proof.update(scope_hash=new_hash,display_rename_from=old_hash);changed=True
                    if not changed:continue
                    navigation=frame.get("navigation_fits") or {}
                    if old_hash in navigation and navigation[old_hash].get("scope_hash")==new_hash:
                        navigation[new_hash]=navigation.pop(old_hash)
                    if (frame.get("attributes") or {}).get("category_name")==expected["name"]:
                        frame["attributes"]["category_name"]=name
                    updated=json.dumps(frame)
                    db.execute("INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)",(account,saved["message_id"],saved["payload"],updated))
                    db.execute("UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?",(updated,account,saved["message_id"]))
            db.execute("UPDATE taxonomy.categories SET name=? WHERE id=?",(name,expected["id"]))
            db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'model_category_retitled',?)",
                (account,json.dumps(dict(category_id=expected["id"],before=expected["name"],after=name,reason=reason,
                 approved_scope=expected.get("purpose"),analysis=analysis,evidence_fingerprints={r["message_id"]:r["input_fingerprint"] for r in rows}))))
        return dict(category_id=expected["id"],name=name)

    def section_vocabulary(self,account):
        """Only published account-local sections are reusable vocabulary."""
        return [dict(category_id=c["parent_id"],id=c["id"],name=c["name"],scope=c.get("purpose",""))
            for c in self.model_catalog(account,include_observed=False)
            if c.get("kind")=="section"]

    def record_section_observations(self,account,root,boundary,rows,observations,contract):
        from email_agent.infrastructure.database.section_observation_store import SectionObservationStore
        return SectionObservationStore(self).record(account,root,boundary,rows,observations,contract)

    def current_section_observations(self,account,root,boundary,rows,contract):
        from email_agent.infrastructure.database.section_observation_store import SectionObservationStore
        return SectionObservationStore(self).current(account,root,boundary,rows,contract)

    def section_planning_batch(self,account):
        from email_agent.application.section_planning import VERSION,MAX_COHORT_MESSAGES
        from email_agent.application.semantic_organizer import row_fingerprint
        catalog=self.section_planning_catalog(account)
        from email_agent.domain.navigation import section_parent_ids
        parents=section_parent_ids(catalog) if self.navigation_policy(account) else {c["id"] for c in catalog if c.get("kind")=="root"}
        roots={c["id"]:c for c in catalog if c["id"] in parents}
        if not roots:return None
        with self.connect() as db:
            review=active_rebuild(db,account)
            for parent,root in roots.items():
                siblings=[c for c in catalog if c.get("kind")=="section" and c.get("parent_id")==parent]
                revision=digest([VERSION,root,siblings])
                from email_agent.infrastructure.database.section_observation_store import SectionObservationStore
                cohort=SectionObservationStore(self).select(account,root,catalog,revision)
                if cohort:return parent,cohort
                selected=db.execute("""
                    SELECT f.message_id,
                      (ck.message_id IS NULL OR ck.context_revision!=? OR ck.input_fingerprint!=f.input_fingerprint OR ck.due>0) needs_review
                    FROM semantic_frames f
                    JOIN message_category_assignments a USING(account_id,message_id)
                    JOIN messages m USING(account_id,message_id)
                    LEFT JOIN section_plan_checks ck USING(account_id,message_id)
                    WHERE f.account_id=? AND a.category_id=? AND a.status='classified' AND a.source!='manual'
                    AND json_extract(f.payload,'$.taxonomy_policy')='organic-taxonomy-3'
                    AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.quality_verified')=1
                    AND json_extract(f.payload,'$.analysis_reason') IS NULL
                    AND (? IS NULL OR json_extract(f.payload,'$.rebuild_id')=?)
                    AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))
                    AND (ck.message_id IS NULL OR ck.context_revision!=? OR ck.input_fingerprint!=f.input_fingerprint OR ck.due<=?)
                    ORDER BY needs_review DESC,ROW_NUMBER() OVER(PARTITION BY COALESCE(json_extract(f.payload,'$.proposed_section_name'),'')
                        ORDER BY m.internal_date_ms DESC),m.internal_date_ms DESC LIMIT ?
                    """,(revision,account,parent,review,review,revision,time.time(),MAX_COHORT_MESSAGES)).fetchall()
                if not selected or not any(r["needs_review"] for r in selected):continue
                ids=[r["message_id"] for r in selected]
                if len(ids)<3 and not siblings:continue
                rows=list(self.message_rows(account,ids).values())
                rows=[r for r in rows if r["content_complete"] and r["input_fingerprint"]==row_fingerprint(r) and self.frame_fit_verified(r,r.get("semantic") or {})]
                if len(rows)>=3 or siblings and rows:return parent,rows
        return None

    def finish_section_planning(self,account,rows,revision,failed=False,*,retry_after=900):
        with self.connect() as db,db:
            db.executemany("""INSERT INTO section_plan_checks VALUES(?,?,?,?,?)
                ON CONFLICT(account_id,message_id) DO UPDATE SET
                input_fingerprint=excluded.input_fingerprint,context_revision=excluded.context_revision,due=excluded.due""",
                [(account,r["message_id"],r["input_fingerprint"],revision,time.time()+max(1,min(900,retry_after)) if failed else 0) for r in rows])
            cohorts={r.get('_section_cohort_key') for r in rows if r.get('_section_cohort_key')}
            for key in cohorts:
                raw=db.execute('SELECT result FROM organizer_cache WHERE fingerprint=?',(key,)).fetchone()
                try:state=json.loads(raw[0]) if raw else {}
                except (ValueError,TypeError):state={}
                if not isinstance(state,dict):state={}
                selected=[r for r in rows if r.get('_section_cohort_key')==key]
                state['last_checked']=time.time()
                if failed:state.update(due=time.time()+max(1,min(900,retry_after)),waiting_context=selected[0]['_section_cohort_context'])
                else:
                    seen=state.get('seen',{});seen=seen if isinstance(seen,dict) else {}
                    seen.update({r['message_id']:r['input_fingerprint'] for r in selected})
                    state.update(seen=seen,due=0,waiting_context=None)
                db.execute('INSERT OR REPLACE INTO organizer_cache(fingerprint,result) VALUES(?,?)',(key,json.dumps(state)))


    def model_catalog(self,account,*,include_observed=True,include_ineligible=False):
        """Account-scoped observed document meanings; not category CAS state."""
        catalog=self.catalog(account);types={};profiles=self.profiles(account)
        if include_observed:
            with self.connect() as db:
                work_guard="AND NOT EXISTS(SELECT 1 FROM mail_work w WHERE w.account_id=a.account_id AND w.message_id=a.message_id AND w.stage='local' AND w.status!='done')" if db.execute("SELECT 1 FROM sqlite_master WHERE name='mail_work'").fetchone() else ''
                for row in db.execute("""SELECT a.category_id,MIN(json_extract(f.payload,'$.message_type')) message_type,COUNT(*) n FROM semantic_frames f
                    JOIN message_category_assignments a USING(account_id,message_id) JOIN message_content_state c USING(account_id,message_id)
                    WHERE a.account_id=? AND c.status='complete' AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL
                    AND json_extract(f.payload,'$.confidence')>=.85 AND json_extract(f.payload,'$.document_quality_verified')=1 AND length(json_extract(f.payload,'$.message_type')) BETWEEN 1 AND 60
                    """+work_guard+" GROUP BY a.category_id,lower(json_extract(f.payload,'$.message_type')) ORDER BY n DESC",(account,)):
                    members=types.setdefault(row['category_id'],[])
                    if len(members)<8:members.append(row['message_type'])
        if self.canonical_mode():
            from email_agent.domain.canonical_taxonomy import PRIMARY_CATEGORIES
            roots={c.id:c for c in PRIMARY_CATEGORIES}
            with self.connect() as db:hierarchy={r['category_id']:dict(r) for r in db.execute('SELECT * FROM taxonomy.category_hierarchy')}
            catalog=[dict(c,kind=hierarchy.get(c['id'],{}).get('kind'),parent_id=hierarchy.get(c['id'],{}).get('parent_id'),purpose=roots[c['id']].purpose if c['id'] in roots else '') for c in catalog if c['id']=='other' or hierarchy.get(c['id'],{}).get('state')=='published']
        from email_agent.application.organization_decision import category_family,scope_conflict
        from email_agent.domain.canonical_taxonomy import PRIMARY_CATEGORIES
        purposes={c.id:c.purpose for c in PRIMARY_CATEGORIES}
        result=[]
        for c in catalog:
            family=category_family(c['id'],catalog) or profiles.get(c['id'],{}).get('semantic_family')
            observed=[kind for kind in types.get(c['id'],[]) if not scope_conflict(dict(quality_verified=True,document_quality_verified=True,message_type=kind),c['id'],catalog)]
            result.append(dict(c,observed_types=sorted(observed,key=str.casefold),semantic_family=family,purpose=profiles.get(c['id'],{}).get('purpose') or c.get('purpose','') or purposes.get(family,'')))
        return result if include_ineligible else self.eligible_scopes(account,result)

    def supersede_redundant_local_proposals(self,account):
        active={c['id'] for c in self.catalog(account)}-{'other'}
        for proposal in self.proposals(account):
            payload=proposal['payload']
            if payload.get('review_policy')=='direct-review-1':continue
            if proposal['status']!='suggested' or payload.get('source')!='local' or payload.get('action')!='create':continue
            frames=[self.message_row(account,r['message_id']) for r in payload.get('preview',[])]
            hints={(row.get('semantic') or {}).get('category_hint') for row in frames if row}
            if not frames or len(hints)!=1 or not hints<=active:continue
            with self.connect() as db,db:
                db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=? AND status='suggested'",(proposal['id'],))
                db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'superseded',?)",(proposal['id'],json.dumps({'reason':'Observed purpose already matches an active category; use existing category/facets','existing_category':next(iter(hints))})))

    def profiles(self,account):
        with self.connect() as db:return {r['category_id']:json.loads(r['definition']) for r in db.execute('SELECT * FROM semantic_profiles WHERE account_id=?',(account,))}

    def save_observed_profile(self,account,category,profile):
        with self.connect() as db,db:
            db.execute('''INSERT INTO semantic_profiles VALUES(?,?,?,0) ON CONFLICT(account_id,category_id)
                DO UPDATE SET definition=excluded.definition WHERE semantic_profiles.approved=0''',(account,category,json.dumps(profile)))

    def taxonomy_observation(self,account,identity,stage,reason):
        # Reasons are fixed operational codes, never email excerpts or model text.
        with self.connect() as db,db:
            db.execute('INSERT OR IGNORE INTO organization_observations(account_id,identity,stage,reason) VALUES(?,?,?,?)',(account,identity,stage,reason))

    def propose(self,account,proposal_key,payload):
        id=uuid.uuid4().hex;fingerprint=digest(payload)
        with self.connect() as db,db:
            db.execute("INSERT OR IGNORE INTO organization_observations(account_id,identity,stage,reason) VALUES(?,?,'candidate_proposed','Validated plan persisted; not published')",(account,proposal_key))
            if not any(op.get('kind')=='create' for op in payload.get('operations',[])):
                db.execute("INSERT OR IGNORE INTO organization_observations(account_id,identity,stage,reason) VALUES(?,?,'existing_category_reuse_planned','Plan reuses existing taxonomy; assignments await atomic commit')",(account,proposal_key))
            own=set(payload.get('evidence_fingerprints',{}))|{p['message_id'] for p in payload.get('assignments',[])}
            for previous in db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE account_id=?',(account,)):
                if previous['status']=='superseded':continue
                plan=json.loads(previous['payload'])
                if (payload.get('source')=='tag_pipeline') != (plan.get('source')=='tag_pipeline'):continue
                if payload.get('review_id') and plan.get('review_id')!=payload['review_id']:continue
                other=set(plan.get('evidence_fingerprints',{}))|{p['message_id'] for p in plan.get('assignments',[])}
                same_evidence=all(plan.get('evidence_fingerprints',{}).get(id)==payload.get('evidence_fingerprints',{}).get(id) for id in own&other)
                if previous['status']=='dismissed' and own and own==other and same_evidence and plan.get('semantic_revision')==payload.get('semantic_revision') and plan.get('action')==payload.get('action') and plan.get('policies') and [{k:v for k,v in p.get('conditions',{}).items()} for p in plan['policies']]==[{k:v for k,v in p.get('conditions',{}).items()} for p in payload.get('policies',[])]:
                    return previous['id']
                if previous['status']=='suggested' and payload.get('account_scoped') and not plan.get('account_scoped') and plan['action']=='create' and plan['name'].replace('_',' ').casefold()==payload['name'].casefold():
                    db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=?",(previous['id'],))
                    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'scope_upgrade',?)",(previous['id'],json.dumps({'account_scoped':True})))
                    continue
                if previous['status']=='suggested' and plan.get('parent_id')==payload.get('parent_id') and plan['action']=='create' and payload['action']=='create' and own&other and same_evidence and (plan.get('semantic_concept') or plan['name'].casefold())!=(payload.get('semantic_concept') or payload['name'].casefold()):
                    db.execute("UPDATE semantic_taxonomy_proposals SET status='needs_review' WHERE id=?",(previous['id'],))
                    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'conflicting_purposes',?)",(previous['id'],json.dumps(dict(competing_name=payload['name'],reason='Overlapping unchanged evidence has competing primary purposes; preserve current categories'))))
                    return previous['id']
                if previous['status']=='suggested' and payload.get('review_policy')=='direct-review-1' and plan.get('semantic_concept')==payload.get('semantic_concept') and other<=own and same_evidence and (own!=other or plan.get('supporting_count')!=payload.get('supporting_count')):
                    payload['reason']=plan['reason'];fingerprint=digest(payload)
                    db.execute('UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=? WHERE id=?',(json.dumps(payload),fingerprint,previous['id']))
                    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'review_membership_refreshed',?,?)",(previous['id'],previous['payload'],json.dumps(payload)))
                    return previous['id']
                label_refresh=previous['status']=='suggested' and plan.get('source')=='local' and '_' in plan['name'] and plan['name'].replace('_',' ').casefold()==payload['name'].casefold()
                if plan['action'] in ('create','split') and payload['action'] in ('create','split') and (plan.get('semantic_concept') or plan['name'].replace('_',' ').casefold())==(payload.get('semantic_concept') or payload['name'].replace('_',' ').casefold()) and own and other and own<=other and same_evidence and (previous['status']!='deferred' or plan.get('semantic_revision')==payload.get('semantic_revision')) and not label_refresh:
                    return previous['id']
            existing=db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE account_id=? AND proposal_key=?',(account,proposal_key)).fetchone()
            if existing and existing['status']=='superseded' and payload.get('review_policy')=='direct-review-1':
                db.execute('UPDATE semantic_taxonomy_proposals SET proposal_key=? WHERE id=?',(proposal_key+':superseded:'+existing['id'],existing['id']))
                db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'superseded_key_archived',?)",(existing['id'],json.dumps(dict(previous_key=proposal_key))))
                existing=None
            if existing and existing['status'] in ('suggested','deferred','validation_pending') and existing['fingerprint']!=fingerprint:
                db.execute("UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=?,status=? WHERE id=? AND status IN ('suggested','deferred','validation_pending')",(json.dumps(payload),fingerprint,'validation_pending' if payload.get('action')=='merge_roots' else 'suggested',existing['id']))
                db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'refreshed',?,?)",(existing['id'],existing['payload'],json.dumps(payload)))
                return existing['id']
            db.execute('INSERT OR IGNORE INTO semantic_taxonomy_proposals(id,account_id,proposal_key,payload,fingerprint,status) VALUES(?,?,?,?,?,?)',(id,account,proposal_key,json.dumps(payload),fingerprint,'validation_pending' if payload.get('action')=='merge_roots' else 'suggested'))
            row=db.execute('SELECT id FROM semantic_taxonomy_proposals WHERE account_id=? AND proposal_key=?',(account,proposal_key)).fetchone()
            return row[0]

    @staticmethod
    def _review_token_matches(db,row,fingerprint):
        if row['fingerprint']==fingerprint:return True
        current=json.loads(row['payload'])
        if current.get('action')=='merge_roots':
            from email_agent.infrastructure.database.merge_review_store import same_choice
            for saved in db.execute("SELECT before_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='merge_comparison_refreshed'",(row['id'],)):
                before=json.loads(saved[0])
                if digest(before)==fingerprint and same_choice(before,current):return True
            return False
        if current.get('source')=='tag_pipeline' and row['status'] in ('suggested','approved'):
            fields=('source','analysis_policy','review_id','tag_path','name','reason','parent_id','publication_kind','requires_approval','operations','policies','expected_categories')
            for saved in db.execute("SELECT before_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action IN ('refreshed','review_membership_refreshed') ORDER BY id DESC LIMIT 100",(row['id'],)):
                before=json.loads(saved[0])
                if digest(before)!=fingerprint:continue
                if not all(before.get(k)==current.get(k) for k in fields):return False
                if not all(current.get('evidence_fingerprints',{}).get(k)==v for k,v in before.get('evidence_fingerprints',{}).items()):return False
                assignments={a['message_id']:a for a in current.get('assignments',[])}
                for a in before.get('assignments',[]):
                    now=assignments.get(a['message_id'])
                    if not now or now['target']!=a['target'] or any(now['before'].get(k)!=v for k,v in a['before'].items() if k not in ('reason','rule_version')):return False
                return True
            return False
        if current.get('review_policy')!='direct-review-1' or row['status']!='suggested':return False
        fields=('name','reason','parent_id','publication_kind','operations','expected_categories','review_label')
        for saved in db.execute("SELECT before_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='review_membership_refreshed' ORDER BY id DESC LIMIT 50",(row['id'],)):
            before=json.loads(saved[0])
            if digest(before)!=fingerprint:continue
            return all(before.get(k)==current.get(k) for k in fields) and all(current.get('evidence_fingerprints',{}).get(k)==v for k,v in before.get('evidence_fingerprints',{}).items())
        return False

    def revise_proposal(self,account,id,fingerprint,name,parent_id,use_existing=None):
        from email_agent.application.taxonomy_fit import concept
        if not self.canonical_mode():raise ValueError('Canonical taxonomy is not enabled')
        new_root=parent_id=='__root__'
        if parent_id not in self.root_ids(account) and not new_root or not isinstance(name,str) or not 1<=len(name.strip())<=60:raise ValueError('Choose a concise section name and canonical parent')
        with self.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE account_id=? AND id=?',(account,id)).fetchone()
            if not row or not self._review_token_matches(db,row,fingerprint) or row['status'] not in ('suggested','approved','deferred'):raise ValueError('Proposal changed; refresh before revising')
            plan=json.loads(row['payload']);before=json.dumps(plan)
            if new_root and use_existing:raise ValueError('Choose an existing parent before reusing a section')
            if new_root:parent_id=None
            placement_changed=plan.get('parent_id')!=parent_id
            if use_existing:
                target=db.execute("SELECT c.id,c.name,h.parent_id FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE c.id=? AND c.source!='retired' AND h.state='published' AND (NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id AND s.account_id=?))",(use_existing,account)).fetchone()
                if not target or (target['parent_id'] or target['id'])!=parent_id:raise ValueError('Existing section does not belong to this parent/account')
                plan['operations']=[];plan['reused_existing']=use_existing;name=target['name']
                for assignment in plan['assignments']:assignment['target']=use_existing
                for policy in plan['policies']:policy['target']=use_existing
            else:
                duplicate=db.execute("SELECT c.id,c.name FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE h.parent_id IS ? AND c.source!='retired' AND (NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts a WHERE a.category_id=c.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts a WHERE a.category_id=c.id AND a.account_id=?))",(parent_id,account)).fetchall()
                from email_agent.infrastructure.database.category_visibility import archived_ids
                hidden=archived_ids(db,account)
                renamed={op['id'] for op in plan['operations'] if op['kind']=='rename'}
                if any(c['id'] not in hidden|renamed and concept(c['name'])==concept(name) for c in duplicate):raise ValueError('This section already exists; choose Use existing')
                for op in plan['operations']:
                    if op['kind']=='create':
                        if placement_changed:
                            old_target=op['id'];op['id']='sem_'+digest([account,id,parent_id,name.strip(),'user-placement'])[:24]
                            for assignment in plan['assignments']:
                                if assignment['target']==old_target:assignment['target']=op['id']
                            for policy in plan['policies']:
                                if policy['target']==old_target:policy['target']=op['id']
                        op.update(name=name.strip(),parent_id=parent_id)
                    elif op['kind']=='rename':op['name']=name.strip()
            plan.update(converted_from_category=not new_root and (plan.get('publication_kind')=='category' or plan.get('converted_from_category',False)),name=name.strip(),parent_id=parent_id,publication_kind='category' if new_root else 'section',requires_approval=bool(plan['operations']) and new_root)
            new_fingerprint=digest(plan)
            if placement_changed:
                db.execute('UPDATE semantic_taxonomy_proposals SET proposal_key=? WHERE id=?',(digest([row['proposal_key'],'user-placement',parent_id]),id))
            db.execute("UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=?,status='suggested' WHERE account_id=? AND id=?",(json.dumps(plan),new_fingerprint,account,id))
            db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'revised_by_user',?,?)",(id,before,json.dumps(plan)))
        return dict(id=id,fingerprint=new_fingerprint,status='suggested')

    def defer_proposal(self,account,id,reason):
        with self.connect() as db,db:
            changed=db.execute("UPDATE semantic_taxonomy_proposals SET status='deferred' WHERE account_id=? AND id=? AND status='suggested'",(account,id)).rowcount
            if changed:db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'deferred',?)",(id,json.dumps(dict(reason=reason))))

    def proposals(self,account,current_only=False,active_only=False):
        with self.connect() as db:
            where='account_id=?';args=[account]
            if active_only:
                where+=" AND status IN ('suggested','deferred','approved','validation_pending','needs_review')"
            if current_only:
                from email_agent.infrastructure.database.tag_store import enabled
                from email_agent.application.tag_analysis import VERSION
                if enabled(db,account):
                    where+=" AND json_extract(payload,'$.review_id')=? AND json_extract(payload,'$.analysis_policy')=? AND json_extract(payload,'$.source')='tag_pipeline'"
                    args.extend([active_rebuild(db,account),VERSION])
            from email_agent.infrastructure.database.root_consolidation_store import draft_replacements,replacement_for_plan
            replacements=draft_replacements(db,account)
            result=[]
            for row in db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE '+where+' ORDER BY created_at DESC,id',args):
                value=dict(row)|{'payload':json.loads(row['payload'])}
                replacement=replacement_for_plan(db,account,value['payload'],replacements)
                if replacement and row['status'] in ('suggested','deferred'):
                    if active_only:continue
                    value.update(status='superseded',replacement_id=replacement)
                result.append(value)
            return result

    def proposal_notifications(self,account):
        with self.connect() as db:
            from email_agent.infrastructure.database.root_consolidation_store import draft_replacements,replacement_for_plan
            replacements=draft_replacements(db,account)
            rows=db.execute("SELECT id,payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='suggested' AND json_extract(payload,'$.publication_kind')='category' AND json_extract(payload,'$.requires_approval')=1 ORDER BY created_at DESC,id DESC",(account,)).fetchall()
            ids=[r['id'] for r in rows if not replacement_for_plan(db,account,json.loads(r['payload']),replacements)]
            return dict(count=len(ids),ids=ids[:50])

    def decide(self,account,id,fingerprint,approved,authority='user'):
        with self.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')  # Serialize source consent with verified replacement choices.
            row=db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE account_id=? AND id=?',(account,id)).fetchone()
            if not row or not self._review_token_matches(db,row,fingerprint):raise ValueError('Proposal changed; refresh its preview')
            current=json.loads(row['payload'])
            from email_agent.infrastructure.database.root_consolidation_store import replacement_for_plan
            if row['status'] in ('suggested','deferred') and replacement_for_plan(db,account,current):
                raise ValueError('This draft was replaced by a combined category proposal; reload current suggestions')
            if current.get('source')=='tag_pipeline' and current.get('review_id')!=active_rebuild(db,account):raise ValueError('This proposal belongs to an earlier review; reload current suggestions')
            if current.get('source')=='tag_pipeline' and row['status']=='superseded':raise ValueError('This proposal was replaced by a newer structural decision; reload current suggestions')
            if row['status'] in ('applied','dismissed'):return row['status']
            if approved and current.get('action')=='merge_roots':
                from email_agent.infrastructure.database.merge_review_store import require_approval_ready,refresh_comparison,structural_review_current
                require_approval_ready(db,row)
                if not structural_review_current(db,row):row=refresh_comparison(db,row)
                current=json.loads(row['payload'])
            if approved and db.execute("SELECT 1 FROM taxonomy.sqlite_master WHERE name='canonical_taxonomy_version'").fetchone() and db.execute('SELECT 1 FROM taxonomy.canonical_taxonomy_version').fetchone():
                from email_agent.domain.canonical_taxonomy import valid_creation_scope
                plan=json.loads(row['payload'])
                if plan.get('source')=='tag_pipeline' and plan.get('action')=='create' and len(plan.get('tag_path',[]))==1:
                    from email_agent.infrastructure.database.root_consolidation_store import reviewed
                    root=db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND id=? AND state='collecting'",(account,plan['tag_path'][0])).fetchone()
                    if root and not reviewed(db,account,root):raise ScopeReviewPending('Comparative category scope review is still pending; no category was published')
                tag_reuse=plan.get('source')=='tag_pipeline' and not plan.get('operations') and plan.get('publication_kind')=='category'
                if tag_reuse:
                    from email_agent.infrastructure.database.tag_store import verify_plan
                    verify_plan(db,account,plan)  # Existing approved identity, no structural change.
                if plan.get('publication_kind')=='category' and authority!='user' and not tag_reuse:raise ValueError('Explicit user approval is required for top-level categories')
                if not valid_creation_scope(plan,self.section_parent_ids(account,db)):raise ValueError('Choose a canonical parent before approving this section')
            if not approved:
                plan=json.loads(row['payload'])
                if plan.get('review_policy')=='direct-review-1':
                    members=db.execute("SELECT a.*,f.input_fingerprint FROM message_category_assignments a JOIN semantic_frames f USING(account_id,message_id) WHERE a.account_id=? AND a.source!='manual' AND a.category_id='other' AND json_extract(f.payload,'$.review_decision_version')='direct-review-1' AND json_extract(f.payload,'$.attributes.category_name')=? AND json_extract(f.payload,'$.rebuild_id')=?",(account,plan.get('review_label',plan['name']),active_rebuild(db,account))).fetchall()
                    existing={a['message_id'] for a in plan['assignments']};target=next((o['id'] for o in plan['operations'] if o['kind']=='create'),None)
                    for member in members:
                        plan['evidence_fingerprints'][member['message_id']]=member['input_fingerprint']
                        if member['message_id'] not in existing and target:plan['assignments'].append(dict(message_id=member['message_id'],target=target,before={k:member[k] for k in ('account_id','message_id','category_id','source','status','reason','rule_version')}))
                    db.execute('UPDATE semantic_taxonomy_proposals SET payload=? WHERE id=?',(json.dumps(plan),id))
            if not approved and plan.get('source')=='tag_pipeline':
                from email_agent.infrastructure.database.tag_store import reject_root
                reject_root(db,account,plan,id)
            status='approved' if approved else 'dismissed'
            db.execute('UPDATE semantic_taxonomy_proposals SET status=? WHERE id=?',(status,id))
            db.execute('INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,?,?)',(id,status,json.dumps({'fingerprint':fingerprint,'authority':authority})))
            if not approved and active_rebuild(db,account):
                for assignment in plan.get('assignments',[]):
                    message=assignment['message_id']
                    current=db.execute("SELECT 1 FROM message_category_assignments WHERE account_id=? AND message_id=? AND source!='manual' AND category_id='other'",(account,message)).fetchone()
                    if not current:continue
                    saved=db.execute('SELECT payload FROM semantic_frames WHERE account_id=? AND message_id=?',(account,message)).fetchone()
                    if saved:
                        old=saved['payload'];frame=json.loads(old);frame.update(understood=False,analysis_reason='category_proposal_rejected')
                        db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,message,old,json.dumps(frame)))
                        db.execute('UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?',(json.dumps(frame),account,message))
                    db.execute("INSERT INTO hybrid_tasks(account_id,message_id,content_key,status,reason) SELECT ?,?,COALESCE((SELECT digest FROM message_content_state WHERE account_id=? AND message_id=?),'missing'),'waiting_cloud','User rejected proposed category; reassess another purpose' ON CONFLICT(account_id,message_id) DO UPDATE SET status=excluded.status,reason=excluded.reason,due=0,lease=0,attempts=0",(account,message,account,message))
                    db.execute('DELETE FROM hybrid_routing WHERE account_id=? AND message_id=?',(account,message))
            return status

    def approved_decisions(self,account,limit=4):
        with self.connect() as db:
            rows=db.execute("SELECT p.id FROM semantic_taxonomy_proposals p WHERE p.account_id=? AND p.status='approved' AND EXISTS(SELECT 1 FROM semantic_taxonomy_audit a WHERE a.proposal_id=p.id AND a.action='approved' AND json_extract(a.after_json,'$.authority')='user') ORDER BY p.created_at,p.id LIMIT ?",(account,limit)).fetchall()
        return [dict(id=r['id']) for r in rows if self.user_approved(account,r['id'])][:limit]

    def user_approved(self,account,id):
        with self.connect() as db:
            row=db.execute("SELECT a.after_json FROM semantic_taxonomy_audit a JOIN semantic_taxonomy_proposals p ON p.id=a.proposal_id WHERE p.account_id=? AND p.id=? AND p.status='approved' AND a.action='approved' ORDER BY a.id DESC LIMIT 1",(account,id)).fetchone()
            if not row:return False
            authority=json.loads(row[0]).get('authority')
            if authority:return authority=='user'
            # Legacy human approvals had no authority field; automatic attempts
            # are durably identifiable and must not inherit human authority.
            return not db.execute('SELECT 1 FROM local_tool_attempts WHERE account_id=? AND proposal_id=?',(account,id)).fetchone()

    def tag_assignment_descends(self,account,plan,assignment):
        """A verified child placement still satisfies its approved ancestor."""
        from email_agent.infrastructure.database.tag_store import current_evidence
        if plan.get('source')!='tag_pipeline':return False
        with self.connect() as db:
            evidence=current_evidence(db,account,assignment['message_id'])
            if not evidence or evidence['uncertain'] or evidence['input_fingerprint']!=plan.get('evidence_fingerprints',{}).get(assignment['message_id']):return False
            if evidence['root_id']!=plan.get('tag_path',[None])[0]:return False
            current=db.execute('SELECT category_id FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,assignment['message_id'])).fetchone()
            node=db.execute('SELECT * FROM tag_navigation_nodes WHERE account_id=? AND category_id=? AND root_id=?',(account,current[0],evidence['root_id'])).fetchone() if current else None
            if not node or (node['relationship_id'] and node['relationship_id']!=evidence['relationship_id']) or (node['purpose_id'] and node['purpose_id']!=evidence['purpose_id']):return False
            return bool(db.execute("""WITH RECURSIVE ancestors(id,depth) AS (
                SELECT ?,0 UNION ALL SELECT h.parent_id,depth+1 FROM taxonomy.category_hierarchy h
                JOIN ancestors a ON h.category_id=a.id WHERE h.state='published' AND h.parent_id IS NOT NULL AND depth<2)
                SELECT 1 FROM ancestors WHERE id=?""",(current[0],assignment['target'])).fetchone())

    def publication_prerequisites(self):
        from email_agent.infrastructure.database.taxonomy_transaction import publication_prerequisites
        publication_prerequisites(self.path,self.categories)

    def apply(self,account,id,policy_revision=None):
        from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction
        # Already committed work is a read-only no-op. Do not switch journal
        # modes or request exclusive cross-database locks just to return it.
        with self.connect() as db:
            done=db.execute("SELECT payload FROM semantic_taxonomy_proposals WHERE account_id=? AND id=? AND status='applied'",(account,id)).fetchone()
            if done:
                if policy_revision is not None:
                    policy=db.execute('SELECT enabled,revision FROM local_organization_policy WHERE account_id=?',(account,)).fetchone()
                    if not policy or not policy['enabled'] or policy['revision']!=policy_revision:raise ValueError('Autonomous organization revoked or changed')
                return dict(status='applied',affected=0,category_ids=json.loads(done['payload']).get('category_ids',[]))
        with taxonomy_transaction(self.path,self.categories) as db:
            if policy_revision is not None:
                policy=db.execute('SELECT enabled,revision FROM local_organization_policy WHERE account_id=?',(account,)).fetchone()
                if not policy or not policy['enabled'] or policy['revision']!=policy_revision:raise ValueError('Autonomous organization revoked or changed')
            proposal=db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE account_id=? AND id=?',(account,id)).fetchone()
            if not proposal:raise ValueError('Unknown proposal')
            if proposal['status']=='applied':return dict(status='applied',affected=0,category_ids=json.loads(proposal['payload']).get('category_ids',[]))
            if proposal['status']!='approved':raise ValueError('Approve the exact representative preview first')
            plan=json.loads(proposal['payload'])
            if plan.get('source')=='tag_pipeline':
                if plan.get('action')=='merge_roots':
                    from email_agent.infrastructure.database.merge_review_store import require_validated
                    require_validated(db,proposal)
                    from email_agent.infrastructure.database.root_consolidation_store import apply_plan
                else:
                    from email_agent.infrastructure.database.tag_store import apply_plan
                return apply_plan(db,account,id,plan)
            fit_policy=db.execute("SELECT enabled FROM semantic_fit_policy WHERE account_id=?",(account,)).fetchone()
            if fit_policy and fit_policy[0]:
                from email_agent.application.semantic_fit import contract,scope_contract,scope_hash,usable_scope,scope_audit_current
                node=dict(kind=plan.get("publication_kind","root"),name=plan["name"],purpose=plan["reason"])
                if node["kind"]=="category":node["kind"]="root"
                created={op["id"] for op in plan.get("operations",[]) if op["kind"]=="create"}
                for assignment in plan.get("assignments",[]):
                    if db.execute("SELECT 1 FROM messages m,json_each(m.label_ids) excluded WHERE m.account_id=? AND m.message_id=? AND excluded.value IN ('TRASH','SPAM')",(account,assignment["message_id"])).fetchone():
                        raise ValueError("Message moved outside the active review before publication")
                    checked_node=node
                    if assignment["target"] not in created:
                        existing=db.execute("""SELECT c.name,h.kind,p.definition FROM taxonomy.categories c
                            JOIN taxonomy.category_hierarchy h ON h.category_id=c.id
                            LEFT JOIN semantic_profiles p ON p.account_id=? AND p.category_id=c.id WHERE c.id=?""",(account,assignment["target"])).fetchone()
                        if not existing:raise ValueError("Unknown semantic fit target")
                        profile=json.loads(existing["definition"]) if existing["definition"] else {}
                        checked_node=dict(kind=existing["kind"],name=existing["name"],purpose=profile.get("purpose",""))
                    review=db.execute("SELECT payload FROM semantic_scope_audits WHERE account_id=? AND scope_hash=?",(account,scope_hash(checked_node))).fetchone()
                    audit=json.loads(review[0]) if review else {}
                    if not (scope_audit_current(audit,checked_node) and audit.get("qualified") is True and usable_scope(audit,checked_node)):
                        raise ValueError("Current independent scope coherence is required before publication")
                    r=db.execute("SELECT payload,input_fingerprint FROM semantic_frames WHERE account_id=? AND message_id=?",(account,assignment["message_id"])).fetchone()
                    frame=json.loads(r[0]) if r else {}
                    if checked_node["kind"]=="section":
                        parent_id=plan.get("parent_id")
                        chain=[];chain_audits=[];seen=set()
                        while parent_id:
                            if parent_id in seen or len(chain)>=2:raise ValueError("Invalid or excessive navigation depth")
                            seen.add(parent_id)
                            parent=db.execute("""SELECT c.name,h.parent_id,h.kind,p.definition FROM taxonomy.categories c
                                JOIN taxonomy.category_hierarchy h ON h.category_id=c.id AND h.state='published'
                                LEFT JOIN semantic_profiles p ON p.account_id=? AND p.category_id=c.id WHERE c.id=?""",(account,parent_id)).fetchone()
                            if not parent or not parent["definition"]:raise ValueError("Missing parent scope")
                            parent_node=dict(kind=parent["kind"],name=parent["name"],purpose=json.loads(parent["definition"]).get("purpose",""))
                            chain.append(parent_node)
                            saved_proofs=[frame.get("semantic_fit"),frame.get("section_fit"),*(frame.get("navigation_fits") or {}).values()]
                            root_review=db.execute("SELECT payload FROM semantic_scope_audits WHERE account_id=? AND scope_hash=?",(account,scope_hash(parent_node))).fetchone()
                            root_audit=json.loads(root_review[0]) if root_review else {}
                            supported=any(isinstance(p,dict) and p.get("contract")==contract() and p.get("verdict")=="fit"
                                and p.get("input_fingerprint")==r[1] and p.get("scope_hash")==scope_hash(parent_node) for p in saved_proofs)
                            if not (supported and scope_audit_current(root_audit,parent_node) and root_audit.get("qualified") is True and usable_scope(root_audit,parent_node)):
                                raise ValueError("Verified ancestor scope fit is required before section publication")
                            chain_audits.append(root_audit)
                            parent_id=parent["parent_id"]
                        if not chain or chain[-1]["kind"]!="root":raise ValueError("A section requires a valid root")
                        ancestors=[]
                        for ancestor,ancestor_audit in reversed(list(zip(chain,chain_audits))):
                            if not scope_audit_current(ancestor_audit,ancestor,ancestors):raise ValueError('Ancestor coherence context changed')
                            ancestors.append(ancestor)
                        if not scope_audit_current(audit,checked_node,ancestors):raise ValueError('Section coherence context changed')
                    proof=(plan.get("section_analysis") or {}).get("fit_proofs",{}).get(assignment["message_id"]) if plan.get("source")=="model_sections" else frame.get("semantic_fit")
                    if not (r and isinstance(proof,dict) and proof.get("contract")==contract() and proof.get("verdict")=="fit"
                            and proof.get("input_fingerprint")==r[1] and proof.get("scope_hash")==scope_hash(checked_node)):
                        raise ValueError("Independent semantic fit is required before publication")
            if plan.get('source')=='model_sections':
                current={r[0] for r in db.execute("""SELECT h.category_id FROM taxonomy.category_hierarchy h
                    JOIN taxonomy.local_category_accounts owners ON owners.category_id=h.category_id
                    WHERE owners.account_id=? AND h.parent_id=? AND h.kind='section' AND h.state='published'
                    AND NOT EXISTS(SELECT 1 FROM taxonomy.account_category_archive ar
                        WHERE ar.account_id=? AND ar.category_id=h.category_id)""",(account,plan['parent_id'],account))}
                if fit_policy and fit_policy[0]:
                    eligible=set()
                    for category in current:
                        c=db.execute("SELECT name FROM taxonomy.categories WHERE id=?",(category,)).fetchone()
                        p=db.execute("SELECT definition FROM semantic_profiles WHERE account_id=? AND category_id=?",(account,category)).fetchone()
                        node=dict(kind="section",name=c["name"],purpose=json.loads(p[0]).get("purpose","") if p else "")
                        a=db.execute("SELECT payload FROM semantic_scope_audits WHERE account_id=? AND scope_hash=?",(account,scope_hash(node))).fetchone()
                        audit=json.loads(a[0]) if a else {}
                        if scope_audit_current(audit,node) and audit.get("qualified") is True and usable_scope(audit,node):eligible.add(category)
                    current&=eligible
                if not plan['section_analysis'].get('layout_repair'):
                    policy=db.execute('SELECT result FROM organizer_cache WHERE fingerprint=?',('relationship-layout-policy:'+account,)).fetchone()
                    if policy and policy[0]=='enabled':
                        key='relationship-layout:'+digest([account,active_rebuild(db,account),plan['parent_id']])
                        saved=db.execute('SELECT result FROM organizer_cache WHERE fingerprint=?',(key,)).fetchone()
                        state=json.loads(saved[0]) if saved else {}
                        current-=set(state.get('superseded',[]))
                if current!=set(plan['section_analysis']['compared_ids']):
                    raise ValueError('Sibling taxonomy changed; section requires replanning')
            canonical=bool(db.execute("SELECT 1 FROM taxonomy.sqlite_master WHERE name='canonical_taxonomy_version'").fetchone() and db.execute('SELECT 1 FROM taxonomy.canonical_taxonomy_version').fetchone())
            if canonical:
                from email_agent.domain.canonical_taxonomy import structural_change,automatic_section,valid_creation_scope
                roots=self.root_ids(account,db)
                from email_agent.domain.canonical_taxonomy import PRIMARY_IDS
                if any(op['id'] in PRIMARY_IDS for op in plan['operations']):raise ValueError('Canonical roots are protected; use confirmed Settings changes')
                for op in plan['operations']:
                    if op['kind']=='rename' and op['id'] in roots:
                        owners={r[0] for r in db.execute('SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?',(op['id'],))}
                        if owners!={account}:raise ValueError('A shared category cannot be renamed for only one account')
                if structural_change(plan['operations']):
                    approval=db.execute("SELECT after_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='approved' ORDER BY id DESC LIMIT 1",(id,)).fetchone()
                    authority=json.loads(approval[0]).get('authority') if approval else None
                    automatic=authority=='standing_policy' and policy_revision is not None and automatic_section(plan,self.section_parent_ids(account,db))
                    if not approval or not (authority=='user' or automatic or not authority and not db.execute('SELECT 1 FROM local_tool_attempts WHERE account_id=? AND proposal_id=?',(account,id)).fetchone()):raise ValueError('Explicit user approval is required for permanent sections or top-level categories')
                if not valid_creation_scope(plan,self.section_parent_ids(account,db)):raise ValueError('Choose a canonical parent before approving this section')
            for expected in plan.get('expected_categories',[]):
                row=db.execute('SELECT id,name,source,icon_key FROM taxonomy.categories WHERE id=?',(expected['id'],)).fetchone()
                if not row or dict(row)!=expected:raise ValueError('Category structure changed; request a new proposal')
            # Validate all assignment snapshots before publishing any structure.
            for message_id,expected in plan.get('evidence_fingerprints',{}).items():
                current=db.execute('''SELECT m.*,h.headers,b.body_text,c.status content_status,a.category_id,a.source assignment_source,a.status,a.reason,a.rule_version,NULL semantic_json,NULL input_fingerprint
                    FROM messages m LEFT JOIN message_list_headers h USING(account_id,message_id)
                    LEFT JOIN message_search_content b USING(account_id,message_id)
                LEFT JOIN message_content_state c USING(account_id,message_id)
                    LEFT JOIN message_category_assignments a USING(account_id,message_id)
                    WHERE m.account_id=? AND m.message_id=?''',(account,message_id)).fetchone()
                if not current or input_fingerprint(self.row(current))!=expected:raise ValueError('Message evidence changed; refresh proposal')
            if active_rebuild(db,account) and plan.get('publication_kind')=='category' and plan.get('source')=='local':
                from email_agent.application.taxonomy_fit import novel_scope
                frames=[json.loads(r[0]) for message in plan.get('evidence_fingerprints',{}) if (r:=db.execute('SELECT payload FROM semantic_frames WHERE account_id=? AND message_id=?',(account,message)).fetchone())]
                if not novel_scope(frames,[]):raise ValueError('This proposal needs a verified general category scope; existing messages remain queued')
            original_plan=json.dumps(plan);rebased=False
            for assignment in plan.get('assignments',[]):
                row=db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,assignment['message_id'])).fetchone()
                if not row:raise ValueError('Message classification changed; refresh proposal')
                if dict(row)!=assignment['before']:
                    frame_row=db.execute('SELECT payload FROM semantic_frames WHERE account_id=? AND message_id=?',(account,assignment['message_id'])).fetchone()
                    frame=json.loads(frame_row[0]) if frame_row else {}
                    stable=all(row[k]==assignment['before'][k] for k in ('account_id','message_id','category_id','source'))
                    matching=any(policy['target']==assignment['target'] and all(feature(frame,k)==v for k,v in policy['conditions'].items()) for policy in plan.get('policies',[]))
                    # Direct review deliberately has no broad matching policies.
                    # Refresh operational metadata only, never the approved evidence,
                    # ownership, category, source or classification outcome.
                    metadata_only=all(row[k]==assignment['before'].get(k) for k in row.keys() if k not in ('reason','rule_version'))
                    direct_matching=(plan.get('review_policy')=='direct-review-1' and metadata_only
                        and frame.get('review_decision_version')=='direct-review-1' and frame.get('quality_verified')
                        and not frame.get('review_required') and frame.get('rebuild_id')==active_rebuild(db,account)
                        and (frame.get('attributes') or {}).get('category_name')==plan.get('review_label',plan['name']))
                    matching=matching or direct_matching
                    if not (plan['action']=='create' and stable and row['source']=='automatic' and frame.get('understood') and not frame.get('analysis_reason') and frame.get('confidence',0)>=.85 and matching):raise ValueError('Message classification changed; refresh proposal')
                    assignment['before']=dict(row);rebased=True
                if row['source']=='manual':raise ValueError('User category corrections remain authoritative')
            if rebased:
                db.execute('INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,?,?,?)',(id,'automatic_snapshot_refresh',original_plan,json.dumps(plan)))
                db.execute('UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=? WHERE id=?',(json.dumps(plan),digest(plan),id))
            before_categories=[dict(r) for r in db.execute('SELECT * FROM taxonomy.categories')]
            before_hierarchy=[dict(r) for r in db.execute('SELECT * FROM taxonomy.category_hierarchy')] if canonical else []
            retirement_journal=[]
            for op in plan['operations']:
                if op['kind']!='retire':continue
                alias=db.execute('SELECT * FROM taxonomy.category_aliases WHERE alias=?',(op['id'],)).fetchone()
                policies=[dict(r) for r in db.execute('SELECT * FROM semantic_policies WHERE account_id=? AND target_category=?',(account,op['id']))]
                patterns=[dict(r) for r in db.execute('SELECT * FROM semantic_content_patterns WHERE account_id=? AND target_category=?',(account,op['id']))] if db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_content_patterns'").fetchone() else []
                retirement_journal.append(dict(id=op['id'],target=op['target'],alias=dict(alias) if alias else None,policies=policies,patterns=patterns))
            before_profiles={r['category_id']:dict(r) for r in db.execute('SELECT * FROM semantic_profiles WHERE account_id=?',(account,))}
            for operation in plan['operations']:
                kind=operation['kind'];category=operation['id']
                if kind=='create':
                    existing=db.execute('SELECT id FROM taxonomy.categories WHERE id=?',(category,)).fetchone()
                    if existing:raise ValueError('Target category already exists')
                    if canonical:db.execute("INSERT INTO taxonomy.category_hierarchy VALUES(?,?,?,'published',?)",(category,operation['parent_id'],'root' if plan.get('publication_kind')=='category' else 'section',id))
                    db.execute("INSERT INTO taxonomy.categories(id,name,source,icon_key) VALUES(?,?,'approved',?)",(category,operation['name'],operation.get('icon_key','folder-open')))
                    if plan.get('account_scoped'):db.execute('INSERT INTO taxonomy.local_category_accounts VALUES(?,?)',(category,account))
                elif kind=='rename':db.execute('UPDATE taxonomy.categories SET name=? WHERE id=?',(operation['name'],category))
                elif kind=='retire':
                    moving={a['message_id'] for a in plan.get('assignments',[]) if a['before']['category_id']==category}
                    members=db.execute('SELECT account_id,message_id,source FROM message_category_assignments WHERE category_id=?',(category,)).fetchall()
                    if any(r['source']=='manual' or r['account_id']!=account or r['message_id'] not in moving for r in members):raise ValueError('Retirement would hide mail outside this preview; split or rename instead')
                    db.execute("UPDATE taxonomy.categories SET source='retired' WHERE id=?",(category,))
                    db.execute('INSERT OR REPLACE INTO taxonomy.category_aliases VALUES(?,?)',(category,operation['target']))
                    db.execute('UPDATE semantic_policies SET enabled=0 WHERE account_id=? AND target_category=?',(account,category))
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_content_patterns'").fetchone():db.execute('UPDATE semantic_content_patterns SET enabled=0 WHERE account_id=? AND target_category=?',(account,category))
                elif kind=='profile':db.execute('INSERT INTO semantic_profiles VALUES(?,?,?,1) ON CONFLICT(account_id,category_id) DO UPDATE SET definition=excluded.definition,approved=1',(account,category,json.dumps(operation['definition'])))
                else:raise ValueError('Unsupported structural operation')
            affected=0;transition_ids=[]
            for assignment in plan.get('assignments',[]):
                if not db.execute("SELECT 1 FROM taxonomy.categories WHERE id=? AND source!='retired'",(assignment['target'],)).fetchone():raise ValueError('Target category is not active')
                value=MessageCategoryAssignment(account,assignment['message_id'],assignment['target'],'automatic','classified','approved_semantic_policy','semantic-policy-1')
                changed=SQLiteMessageCategoryRepository._put_in_transaction(db,value,approved_proposal=id)
                if not changed and assignment['before']['category_id']!=assignment['target']:raise ValueError('Message needs current verified analysis before publication; no changes applied')
                affected+=changed
                if active_rebuild(db,account):
                    frame_row=db.execute('SELECT payload FROM semantic_frames WHERE account_id=? AND message_id=?',(account,assignment['message_id'])).fetchone()
                    if frame_row:
                        frame=json.loads(frame_row['payload']);before_frame=json.dumps(frame)
                        frame['suggested_category_id']=assignment['target'];frame['category_approval']=id
                        from email_agent.domain.semantic_family import semantic_family
                        from email_agent.domain.navigation import ancestry
                        hierarchy=[dict(id=h["category_id"],parent_id=h["parent_id"],kind=h["kind"]) for h in db.execute("SELECT * FROM taxonomy.category_hierarchy WHERE state='published'")]
                        path=ancestry(assignment['target'],hierarchy)
                        frame.setdefault('dimensions',{})['primary_category']=path[0]['id'] if path else assignment['target']
                        if plan.get('publication_kind')=='section':
                            section=db.execute('SELECT name FROM taxonomy.categories WHERE id=?',(assignment['target'],)).fetchone()
                            if section:
                                frame.setdefault('attributes',{})['section_name']=section['name']
                                frame['attributes']['section_id']=assignment['target']
                                proof=(plan.get('section_analysis') or {}).get('fit_proofs',{}).get(assignment['message_id'])
                                if proof:
                                    from email_agent.application.semantic_fit import scope_hash
                                    old=frame.get('section_fit')
                                    if old:frame.setdefault('navigation_fits',{})[old['scope_hash']]=old
                                    frame['section_fit']=proof
                                    frame.setdefault('navigation_fits',{})[proof['scope_hash']]=proof
                        db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,assignment['message_id'],before_frame,json.dumps(frame)))
                        db.execute('UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?',(json.dumps(frame),account,assignment['message_id']))
                    db.execute("UPDATE hybrid_tasks SET status='classified',reason='User-approved category published',lease=0,due=0 WHERE account_id=? AND message_id=?",(account,assignment['message_id']))
                if changed and assignment['before']['category_id']=='other' and assignment['target']!='other':transition_ids.append(db.execute('SELECT MAX(id) FROM classification_audit WHERE account_id=? AND message_id=?',(account,assignment['message_id'])).fetchone()[0])
            for policy in ([] if active_rebuild(db,account) else plan.get('policies',[])):
                db.execute('INSERT OR IGNORE INTO semantic_policies VALUES(?,?,?,?,1,?)',(digest([id,policy]),account,policy['target'],json.dumps(policy['conditions']),id))
            if active_rebuild(db,account):
                from email_agent.domain.semantic_family import semantic_family
                for target in {a['target'] for a in plan.get('assignments',[])}:
                    frames=[json.loads(r[0]) for r in db.execute('SELECT f.payload FROM semantic_frames f JOIN message_category_assignments a USING(account_id,message_id) WHERE f.account_id=? AND a.category_id=?',(account,target))]
                    families={semantic_family(f,verified_only=bool(f.get('taxonomy_policy'))) for f in frames};families.discard(None)
                    profile=discover_facets(frames);profile['purpose']=plan['reason']
                    if len(families)==1:profile['semantic_family']=next(iter(families))
                    db.execute('INSERT INTO semantic_profiles VALUES(?,?,?,1) ON CONFLICT(account_id,category_id) DO UPDATE SET definition=excluded.definition,approved=1',(account,target,json.dumps(profile)))
            if not active_rebuild(db,account):self._learn_content_patterns(db,account,id,plan)
            added_aliases=[]
            if canonical and plan.get('parent_id'):
                from email_agent.application.taxonomy_fit import concept
                targets={a['target'] for a in plan.get('assignments',[])}|{op['id'] for op in plan['operations'] if op['kind']=='create'}
                if len(targets)==1:
                    for alias in (plan['name'],plan.get('semantic_concept','')):
                        if alias and db.execute('INSERT OR IGNORE INTO taxonomy.section_aliases VALUES(?,?,?,?)',(account,plan['parent_id'],concept(alias),next(iter(targets)))).rowcount:added_aliases.append([account,plan['parent_id'],concept(alias),next(iter(targets))])
            if policy_revision is not None:db.execute('INSERT OR IGNORE INTO local_autonomous_changes VALUES(?,?)',(id,account))
            ids=sorted({op['id'] for op in plan['operations'] if op['kind'] in ('create','rename','profile')}|{a['target'] for a in plan.get('assignments',[])})
            for category in ids:
                if not db.execute("SELECT 1 FROM taxonomy.categories WHERE id=? AND source!='retired'",(category,)).fetchone():raise ValueError('Category publication verification failed')
            plan['category_ids']=ids
            db.execute('UPDATE semantic_taxonomy_proposals SET payload=? WHERE id=?',(json.dumps(plan),id))
            db.execute("UPDATE semantic_taxonomy_proposals SET status='applied' WHERE id=?",(id,))
            db.execute('INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,?,?,?)',(id,'applied',json.dumps(before_categories),json.dumps({'plan':plan,'transition_ids':transition_ids,'affected':affected,'before_hierarchy':before_hierarchy,'added_aliases':added_aliases,'taxonomy_mode':'canonical' if canonical else 'legacy','actor':'automatic' if policy_revision is not None else 'manual','before_profiles':before_profiles,'retirement_journal':retirement_journal,'after_assignments':[dict(db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,a['message_id'])).fetchone()) for a in plan.get('assignments',[])]})))
            return dict(status='applied',affected=affected,category_ids=ids)

    def seed_content_patterns(self,account,limit=4):
        with self.connect() as db,db:
            if active_rebuild(db,account):return
            plans=db.execute("SELECT p.* FROM semantic_taxonomy_proposals p WHERE account_id=? AND status='applied' AND NOT EXISTS(SELECT 1 FROM semantic_pattern_seeded s WHERE s.proposal_id=p.id) ORDER BY created_at,id LIMIT ?",(account,limit)).fetchall()
            for p in plans:
                self._learn_content_patterns(db,account,p['id'],json.loads(p['payload']))
                db.execute('INSERT OR IGNORE INTO semantic_pattern_seeded VALUES(?)',(p['id'],))

    @staticmethod
    def _learn_content_patterns(db,account,proposal_id,plan):
        from collections import defaultdict
        from email_agent.application.message_text import content_template
        groups=defaultdict(list)
        for assignment in plan.get('assignments',[]):
            row=db.execute('''SELECT b.body_text,m.sender,m.subject,f.payload,f.input_fingerprint,h.headers,a.source,a.category_id FROM message_search_content b JOIN message_content_state c USING(account_id,message_id)
                JOIN semantic_frames f USING(account_id,message_id) JOIN messages m USING(account_id,message_id)
                JOIN message_category_assignments a USING(account_id,message_id) LEFT JOIN message_list_headers h USING(account_id,message_id)
                WHERE b.account_id=? AND b.message_id=? AND c.status='complete' ''',(account,assignment['message_id'])).fetchone()
            if not row or row['source']=='manual' or row['category_id']!=assignment['target']:continue
            current=dict(account_id=account,message_id=assignment['message_id'],subject=row['subject'],sender=row['sender'],body=row['body_text'],headers=json.loads(row['headers'] or '{}'),decision={'source':'automatic'})
            if row['input_fingerprint']!=input_fingerprint(current):continue
            frame=json.loads(row['payload']);signature=content_template(row['body_text'])
            if signature and frame.get('understood') and not frame.get('analysis_reason') and frame.get('confidence',0)>=.85:groups[(signature,assignment['target'])].append((frame,row['sender']))
        for (signature,target),members in groups.items():
            if len(members)<2 or len({f.get('thread_key') or sender for f,sender in members})<2:continue
            intents={f['primary_intent'] for f,_ in members};types={f['message_type'] for f,_ in members}
            if len(intents)!=1 or len(types)!=1:continue
            definition=dict(primary_intent=next(iter(intents)),message_type=next(iter(types)),confidence=min(f['confidence'] for f,_ in members),sensitivities=sorted({s for f,_ in members for s in f.get('sensitivities',[])}),examples=len(members))
            db.execute('INSERT OR IGNORE INTO semantic_content_patterns VALUES(?,?,?,?,?,1)',(account,signature,target,proposal_id,json.dumps(definition)))

    def recurring(self,account,policy=None):
        with self.connect() as db,db:
            if policy is not None:
                db.execute('INSERT INTO organizer_recurring(account_id,enabled,policy,consented_at) VALUES(?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(account_id) DO UPDATE SET enabled=excluded.enabled,policy=excluded.policy,consented_at=CURRENT_TIMESTAMP',(account,int(policy['enabled']),json.dumps(policy)))
            row=db.execute('SELECT * FROM organizer_recurring WHERE account_id=?',(account,)).fetchone()
            return json.loads(row['policy']) if row else dict(enabled=False)

    def recurring_claim(self,account,day):
        with self.connect() as db,db:
            cursor=db.execute('UPDATE organizer_recurring SET last_campaign=? WHERE account_id=? AND enabled=1 AND (last_campaign IS NULL OR last_campaign!=?)',(day,account,day))
            return cursor.rowcount==1

    def timeline(self,account,id):
        with self.connect() as db:
            links=[dict(r) for r in db.execute('SELECT other_id peer,basis,kind FROM semantic_relationships WHERE account_id=? AND message_id=? UNION SELECT message_id peer,basis,kind FROM semantic_relationships WHERE account_id=? AND other_id=?',(account,id,account,id))]
            linked={}
            for link in links:
                old=linked.get(link['peer'])
                if not old or link['basis']=='observed':linked[link['peer']]=link
            ids=[id,*linked][:100];marks=','.join('?' for _ in ids)
            return [dict(r)|{'semantic':json.loads(r['payload']),'relationship_basis':linked.get(r['message_id'],{}).get('basis','current_message'),'relationship_kind':linked.get(r['message_id'],{}).get('kind')} for r in db.execute(f'SELECT m.message_id,m.internal_date_ms,f.payload FROM semantic_frames f JOIN messages m USING(account_id,message_id) WHERE f.account_id=? AND f.message_id IN ({marks}) ORDER BY m.internal_date_ms,m.message_id',(account,*ids))]
