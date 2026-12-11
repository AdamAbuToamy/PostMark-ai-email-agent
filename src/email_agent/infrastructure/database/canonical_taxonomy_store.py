"""Additive hierarchy metadata; historical message assignments never rewritten."""
from contextlib import closing,contextmanager
from pathlib import Path
import json,sqlite3,uuid
from email_agent.domain.canonical_taxonomy import PRIMARY_IDS
from email_agent.application.semantic_mail import digest
from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction

class SQLiteCanonicalTaxonomyStore:
    def __init__(self,path,categories):self.path,self.categories=Path(path),Path(categories)
    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path,timeout=3)) as db:
            db.row_factory=sqlite3.Row;db.execute('ATTACH DATABASE ? AS taxonomy',(str(self.categories),))
            yield db
    def initialize(self):
        with self.connect() as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS taxonomy.category_hierarchy(category_id TEXT PRIMARY KEY,parent_id TEXT,kind TEXT NOT NULL,state TEXT NOT NULL,approval_ref TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS taxonomy.canonical_taxonomy_version(version INTEGER PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS canonical_taxonomy_migrations(id TEXT PRIMARY KEY,plan TEXT NOT NULL,fingerprint TEXT NOT NULL,status TEXT NOT NULL,before_json TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP)')
            db.execute('CREATE TABLE IF NOT EXISTS taxonomy.section_aliases(account_id TEXT,parent_id TEXT,alias TEXT,category_id TEXT,PRIMARY KEY(account_id,parent_id,alias))')
            db.execute('CREATE TABLE IF NOT EXISTS semantic_dimension_reviews(account_id TEXT,message_id TEXT,dimension TEXT,reason TEXT,input_fingerprint TEXT,state TEXT NOT NULL,PRIMARY KEY(account_id,message_id,dimension))')
            columns={r[1] for r in db.execute('PRAGMA table_info(semantic_dimension_reviews)')}
            for column,definition in [('due','REAL NOT NULL DEFAULT 0'),('attempts','INTEGER NOT NULL DEFAULT 0')]:
                if column not in columns:db.execute('ALTER TABLE semantic_dimension_reviews ADD COLUMN '+column+' '+definition)
            db.execute('CREATE INDEX IF NOT EXISTS dimension_review_due ON semantic_dimension_reviews(account_id,state,due,message_id)')
            db.execute('CREATE TABLE IF NOT EXISTS canonical_draft_cursors(account_id TEXT PRIMARY KEY,position TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS canonical_taxonomy_audit(id INTEGER PRIMARY KEY,account_id TEXT,action TEXT NOT NULL,detail TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP)')
    def inventory(self):
        with self.connect() as db:
            counts={r[0]:r[1] for r in db.execute('SELECT category_id,COUNT(*) FROM message_category_assignments GROUP BY 1')}
            rows=[dict(r,assignments=counts.get(r['id'],0),verified_parents=[]) for r in db.execute("SELECT id,name,source,icon_key FROM taxonomy.categories WHERE source!='retired'")]
            for c in rows:
                c['verified_parents']=[r[0] for r in db.execute("SELECT DISTINCT json_extract(f.payload,'$.category_hint') FROM semantic_frames f JOIN message_category_assignments a USING(account_id,message_id) WHERE a.category_id=? AND json_extract(f.payload,'$.quality_verified')=1 AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL AND json_extract(f.payload,'$.category_hint') IS NOT NULL",(c['id'],))]
            return rows
    @staticmethod
    def fingerprint(db):
        return digest([dict(r) for r in db.execute('SELECT id,name,source,icon_key FROM taxonomy.categories ORDER BY id')])
    def save_preview(self,plan):
        id=uuid.uuid4().hex
        with self.connect() as db,db:
            plan['assignments_preserved']=db.execute('SELECT COUNT(*) FROM message_category_assignments').fetchone()[0]
            db.execute("INSERT INTO canonical_taxonomy_migrations(id,plan,fingerprint,status) VALUES(?,?,?,'preview')",(id,json.dumps(plan),self.fingerprint(db)))
        return dict(id=id,status='preview',**plan)
    def migrate(self,id):
        with taxonomy_transaction(self.path,self.categories) as db:
            row=db.execute('SELECT * FROM canonical_taxonomy_migrations WHERE id=?',(id,)).fetchone()
            if not row:raise ValueError('Unknown migration preview')
            if row['status']=='applied':return dict(id=id,status='applied',**json.loads(row['plan']))
            if row['status']!='preview' or row['fingerprint']!=self.fingerprint(db):raise ValueError('Category registry changed; refresh the dry-run')
            if db.execute('SELECT 1 FROM taxonomy.canonical_taxonomy_version').fetchone():raise ValueError('Canonical taxonomy is already active; use confirmed Settings changes')
            plan=json.loads(row['plan']);before=dict(categories=[dict(r) for r in db.execute('SELECT * FROM taxonomy.categories')],hierarchy=[dict(r) for r in db.execute('SELECT * FROM taxonomy.category_hierarchy')],scopes=[dict(r) for r in db.execute('SELECT * FROM taxonomy.local_category_accounts')],versions=[r[0] for r in db.execute('SELECT version FROM taxonomy.canonical_taxonomy_version')])
            before['tasks']=[]
            for root in plan['roots']:
                db.execute("INSERT INTO taxonomy.categories(id,name,source,icon_key) VALUES(?,?,'system',?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,source='system',icon_key=CASE WHEN categories.icon_key='folder-open' THEN excluded.icon_key ELSE categories.icon_key END",(root['id'],root['name'],root['icon_key']))
                db.execute("INSERT OR REPLACE INTO taxonomy.category_hierarchy VALUES(?,NULL,'root','published',?)",(root['id'],id))
                db.execute('DELETE FROM taxonomy.local_category_accounts WHERE category_id=?',(root['id'],))
            for c in plan['mapped']:db.execute("INSERT OR REPLACE INTO taxonomy.category_hierarchy VALUES(?,?,'section','published',?)",(c['id'],c['parent_id'],id))
            for c in plan['review']:db.execute("INSERT OR IGNORE INTO taxonomy.category_hierarchy VALUES(?,NULL,'legacy','unmapped',?)",(c['id'],id))
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='hybrid_tasks'").fetchone():
                before['tasks']=[dict(r) for r in db.execute("SELECT t.* FROM hybrid_tasks t JOIN message_category_assignments a USING(account_id,message_id) WHERE t.status='analyzed_other' AND a.category_id='other' AND a.source!='manual'")]
                for task in before['tasks']:db.execute("UPDATE hybrid_tasks SET status='waiting_cloud',reason='Canonical purposes now available; reassess unresolved primary category',due=0,attempts=0 WHERE account_id=? AND message_id=? AND status='analyzed_other'",(task['account_id'],task['message_id']))
            plan['other_tasks_reopened']=len(before['tasks'])
            db.execute('INSERT OR IGNORE INTO taxonomy.canonical_taxonomy_version VALUES(1)')
            db.execute("UPDATE canonical_taxonomy_migrations SET status='applied',before_json=?,plan=? WHERE id=?",(json.dumps(before),json.dumps(plan),id))
            db.execute("INSERT INTO canonical_taxonomy_audit(action,detail) VALUES('migration_applied',?)",(json.dumps(dict(migration_id=id,assignments_changed=0)),))
        return dict(id=id,status='applied',**plan)
    def rollback(self,id):
        with taxonomy_transaction(self.path,self.categories) as db:
            row=db.execute('SELECT * FROM canonical_taxonomy_migrations WHERE id=?',(id,)).fetchone()
            if not row:raise ValueError('Unknown migration')
            if row['status']=='rolled_back':return dict(status='rolled_back')
            if row['status']!='applied':raise ValueError('Migration is not applied')
            if db.execute("SELECT 1 FROM canonical_taxonomy_audit WHERE action!='migration_applied' AND created_at>=?",(row['created_at'],)).fetchone():raise ValueError('Later structural decisions exist; review before rollback')
            before=json.loads(row['before_json']);original={c['id'] for c in before['categories']}
            for root in PRIMARY_IDS-original:
                if db.execute('SELECT 1 FROM message_category_assignments WHERE category_id=?',(root,)).fetchone():raise ValueError('New root has assigned messages; preserve classifications before rollback')
            db.execute('DELETE FROM taxonomy.category_hierarchy');db.execute('DELETE FROM taxonomy.canonical_taxonomy_version')
            for r in before['categories']:db.execute('INSERT OR REPLACE INTO taxonomy.categories(id,name,source,icon_key) VALUES(?,?,?,?)',tuple(r[k] for k in ('id','name','source','icon_key')))
            for root in PRIMARY_IDS-original:db.execute('DELETE FROM taxonomy.categories WHERE id=?',(root,))
            for r in before['hierarchy']:db.execute('INSERT INTO taxonomy.category_hierarchy VALUES(?,?,?,?,?)',tuple(r.values()))
            for r in before['scopes']:db.execute('INSERT OR REPLACE INTO taxonomy.local_category_accounts VALUES(?,?)',(r['category_id'],r['account_id']))
            for v in before['versions']:db.execute('INSERT INTO taxonomy.canonical_taxonomy_version VALUES(?)',(v,))
            for task in before.get('tasks',[]):
                db.execute("UPDATE hybrid_tasks SET status=?,reason=?,due=?,attempts=? WHERE account_id=? AND message_id=? AND status='waiting_cloud' AND lease=0 AND reason='Canonical purposes now available; reassess unresolved primary category'",(task['status'],task['reason'],task['due'],task['attempts'],task['account_id'],task['message_id']))
            db.execute("UPDATE canonical_taxonomy_migrations SET status='rolled_back' WHERE id=?",(id,))
        return dict(status='rolled_back',assignments_changed=0)
    def snapshot(self,account):
        with self.connect() as db:
            active=bool(db.execute('SELECT 1 FROM taxonomy.canonical_taxonomy_version').fetchone())
            rows=[dict(r) for r in db.execute("SELECT c.id,c.name,c.icon_key,c.source,h.parent_id,h.kind,h.state FROM taxonomy.categories c LEFT JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE c.source!='retired' AND (NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id AND s.account_id=?))",(account,))]
            from email_agent.infrastructure.database.category_visibility import archived_ids
            hidden=archived_ids(db,account)
            rows=[r for r in rows if r['id'] not in hidden]
            counts={r['category_id']:r['n'] for r in db.execute("SELECT a.category_id,COUNT(*) n FROM message_category_assignments a JOIN messages m USING(account_id,message_id) WHERE a.account_id=? AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='TRASH') GROUP BY a.category_id",(account,))}
            for r in rows:r['count']=counts.get(r['id'],0)
            merges=[]
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='tag_root_merges'").fetchone():
                from email_agent.infrastructure.database.category_visibility import active_rebuild
                from email_agent.infrastructure.database.merge_structure import published_record
                for merge in db.execute("SELECT m.proposal_id,m.source_root,s.category_id source_category_id,t.category_id target_category_id FROM tag_root_merges m JOIN tag_concepts s ON s.account_id=m.account_id AND s.id=m.source_root JOIN tag_concepts t ON t.account_id=m.account_id AND t.id=m.target_root WHERE m.account_id=? AND m.review_id=? AND m.state='reanalysis'",(account,active_rebuild(db,account))).fetchall():
                    structure=published_record(db,merge['proposal_id'],merge['source_root'])
                    if structure:
                        branch=[r['category_id'] for r in structure['after_hierarchy']]
                        remaining=db.execute('SELECT COUNT(*) FROM message_category_assignments WHERE account_id=? AND category_id IN ('+','.join('?' for _ in branch)+')',(account,*branch)).fetchone()[0]
                    else:remaining=db.execute('WITH RECURSIVE tree(id) AS (SELECT ? UNION SELECT h.category_id FROM taxonomy.category_hierarchy h JOIN tree t ON h.parent_id=t.id) SELECT COUNT(*) FROM message_category_assignments a JOIN tree t ON t.id=a.category_id WHERE a.account_id=?',(merge['source_category_id'],account)).fetchone()[0]
                    merges.append(dict(merge,state='refining' if structure else 'reanalysis',remaining_messages=remaining))
            audit=[dict(r) for r in db.execute('SELECT id,action,detail,created_at FROM canonical_taxonomy_audit WHERE account_id=? OR account_id IS NULL ORDER BY id DESC LIMIT 20',(account,))]
        return dict(enabled=active,roots=[r for r in rows if r['kind']=='root'],sections=[r for r in rows if r['kind']=='section'],unmapped=[r for r in rows if r['kind']=='legacy'],merges=merges,audit=audit)
    def map_section(self,account,id,parent,confirmed):
        with taxonomy_transaction(self.path,self.categories) as db:
            c=db.execute("SELECT * FROM taxonomy.categories c WHERE id=? AND source!='retired' AND (NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id AND s.account_id=?))",(id,account)).fetchone()
            if not c:raise ValueError('Section not found in this account')
            if db.execute('SELECT 1 FROM message_category_assignments WHERE category_id=? AND account_id!=?',(id,account)).fetchone():raise ValueError('Shared legacy category needs a separate reviewed account scope; assignments retained')
            promoted=parent=='__root__'
            if not promoted and not db.execute("SELECT 1 FROM taxonomy.category_hierarchy h JOIN taxonomy.categories c ON c.id=h.category_id WHERE h.category_id=? AND h.kind='root' AND h.state='published' AND c.source!='retired' AND (NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id AND s.account_id=?))",(parent,account)).fetchone():raise ValueError('Parent category is unavailable in this account')
            from email_agent.domain.canonical_taxonomy import LEGACY_PRIMARY
            if id in LEGACY_PRIMARY and parent!=LEGACY_PRIMARY[id]:raise ValueError('Historical product section has a fixed semantic parent; use per-message corrections')
            old=db.execute('SELECT * FROM taxonomy.category_hierarchy WHERE category_id=?',(id,)).fetchone()
            target=None if promoted else parent;kind='root' if promoted else 'section'
            if old and old['kind']==kind and old['parent_id']==target and old['state']=='published':
                return dict(status='published',id=id,parent_id=target,kind=kind,assignments_changed=0)
            if not promoted and db.execute("SELECT 1 FROM taxonomy.category_hierarchy WHERE parent_id=? AND state='published'",(id,)).fetchone():raise ValueError('Move existing child sections before changing this category parent')
            scopes=[dict(r) for r in db.execute('SELECT * FROM taxonomy.local_category_accounts WHERE category_id=?',(id,))]
            if promoted:db.execute('INSERT OR IGNORE INTO taxonomy.local_category_accounts VALUES(?,?)',(id,account))
            db.execute("INSERT OR REPLACE INTO taxonomy.category_hierarchy VALUES(?,?,?,'published','explicit_user')",(id,target,kind))
            db.execute("INSERT INTO canonical_taxonomy_audit(account_id,action,detail) VALUES(?,?,?)",(account,'legacy_category_promoted' if promoted else 'section_parent_approved',json.dumps(dict(category_id=id,parent_id=target,kind=kind,before=dict(old) if old else None,before_scopes=scopes,after=dict(category_id=id,parent_id=target,kind=kind,state='published',approval_ref='explicit_user')))))
        return dict(status='published',id=id,parent_id=target,kind=kind,assignments_changed=0)
    def customize_root(self,id,name,confirmed):
        with taxonomy_transaction(self.path,self.categories) as db:
            old=db.execute('SELECT name FROM taxonomy.categories WHERE id=?',(id,)).fetchone()
            if not old:raise ValueError('Root missing')
            db.execute('UPDATE taxonomy.categories SET name=? WHERE id=?',(name,id))
            db.execute("INSERT INTO canonical_taxonomy_audit(action,detail) VALUES('root_customized',?)",(json.dumps(dict(category_id=id,before=old[0],after=name)),))
        return dict(id=id,name=name)
