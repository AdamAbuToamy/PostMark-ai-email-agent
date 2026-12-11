"""Atomic user category changes with frozen scope, durable journals and safe undo."""
from contextlib import closing
import json,sqlite3,time,uuid
from pathlib import Path
from email_agent.application.semantic_mail import digest
from email_agent.domain.canonical_taxonomy import PRIMARY_IDS
from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction


class SQLiteManualCategories:
    def __init__(self,path,categories):self.path,self.categories=Path(path),Path(categories)

    def connect(self):
        db=sqlite3.connect(self.path,timeout=3);db.row_factory=sqlite3.Row
        db.execute('ATTACH DATABASE ? AS taxonomy',(str(self.categories),));return db

    @staticmethod
    def category(db,account,id):
        c=db.execute("SELECT c.*,h.parent_id,h.kind,h.state FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE c.id=? AND c.source!='retired' AND (NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id AND s.account_id=?))",(id,account)).fetchone()
        from email_agent.infrastructure.database.category_visibility import archived_ids
        if not c or id in archived_ids(db,account):raise ValueError('Category is unavailable in this account')
        return dict(c)

    @staticmethod
    def existing(db,account,action,request,input):
        row=db.execute("SELECT id,detail FROM canonical_taxonomy_audit WHERE account_id=? AND action=? AND json_extract(detail,'$.request_id')=? ORDER BY id DESC LIMIT 1",(account,action,request)).fetchone()
        if row:
            d=json.loads(row['detail'])
            if d['input']!=input:raise ValueError('Operation identifier was reused for a different change')
            result=dict(operation_id=row['id'],**d['result'])
            if db.execute("SELECT 1 FROM canonical_taxonomy_audit WHERE account_id=? AND action='category_change_undone' AND json_extract(detail,'$.original')=?",(account,row['id'])).fetchone():result['status']='undone'
            return result
        return None

    @staticmethod
    def record(db,account,action,data):
        id=db.execute('INSERT INTO canonical_taxonomy_audit(account_id,action,detail) VALUES(?,?,?)',(account,action,json.dumps(data))).lastrowid
        return dict(operation_id=id,**data['result'])

    def create(self,account,name,icon,parent,request_id):
        input=dict(name=name,icon=icon,parent=parent)
        with taxonomy_transaction(self.path,self.categories) as db:
            prior=self.existing(db,account,'category_created',request_id,input)
            if prior:return prior
            if parent:
                p=self.category(db,account,parent)
                if p['kind']!='root' or p['state']!='published':raise ValueError('Choose a published parent category')
            names=db.execute("SELECT c.id,c.name FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE h.parent_id IS ? AND c.source!='retired' AND (NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id AND s.account_id=?))",(parent,account))
            from email_agent.infrastructure.database.category_visibility import archived_ids
            hidden=archived_ids(db,account)
            if any(r['id'] not in hidden and r['name'].strip().casefold()==name.casefold() for r in names):raise ValueError('A category with this name already exists; reuse it')
            id='manual_'+uuid.uuid4().hex[:20];kind='section' if parent else 'root'
            db.execute("INSERT INTO taxonomy.categories VALUES(?,?,'approved',?)",(id,name,icon))
            db.execute('INSERT INTO taxonomy.local_category_accounts VALUES(?,?)',(id,account))
            db.execute("INSERT INTO taxonomy.category_hierarchy VALUES(?,?,?,'published',?)",(id,parent,kind,'manual:'+request_id))
            result=dict(id=id,name=name,kind=kind,parent_id=parent,status='published',messages_changed=0)
            return self.record(db,account,'category_created',dict(request_id=request_id,input=input,name=name,category_ids=[id],result=result))

    def plan(self,db,account,id):
        c=self.category(db,account,id)
        if id in PRIMARY_IDS or id=='other':raise ValueError('Built-in categories cannot be removed')
        nodes=[c]+[dict(r) for r in db.execute("SELECT c.*,h.parent_id,h.kind,h.state FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE h.parent_id=? AND c.source!='retired'",(id,))]
        ids=[n['id'] for n in nodes]
        if any(n['id'] in PRIMARY_IDS or n['id']=='other' for n in nodes):raise ValueError('This operation would include a built-in category')
        if db.execute('SELECT 1 FROM taxonomy.local_category_accounts WHERE category_id IN (SELECT value FROM json_each(?)) AND account_id!=? LIMIT 1',(json.dumps(ids),account)).fetchone():raise ValueError('A section belongs to another account; keep its account boundary')
        if db.execute('SELECT 1 FROM message_category_assignments WHERE category_id IN (SELECT value FROM json_each(?)) AND account_id!=? LIMIT 1',(json.dumps(ids),account)).fetchone():raise ValueError('This category has messages in another account; split its account scope first')
        members=[dict(r) for r in db.execute("SELECT a.*,EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='TRASH') in_trash,c.digest body_digest,c.status body_status FROM message_category_assignments a JOIN messages m USING(account_id,message_id) LEFT JOIN message_content_state c USING(account_id,message_id) WHERE a.account_id=? AND a.category_id IN (SELECT value FROM json_each(?)) ORDER BY a.message_id",(account,json.dumps(ids)))]
        replacement=c['parent_id'] if c['kind']=='section' and c['parent_id'] not in ids else 'other'
        if replacement!='other':self.category(db,account,replacement)
        return dict(category=c,nodes=nodes,members=members,replacement=replacement,fingerprint=digest([nodes,members,replacement]))

    def preview_removal(self,account,category):
        with closing(self.connect()) as db:
            db.execute('BEGIN');p=self.plan(db,account,category)
        return dict(id=category,name=p['category']['name'],fingerprint=p['fingerprint'],messages=len(p['members']),manual=sum(m['source']=='manual' for m in p['members']),in_trash=sum(m['in_trash'] for m in p['members']),sections=len(p['nodes'])-1,replacement=p['replacement'],reanalysis=p['replacement']=='other')

    @staticmethod
    def queue_snapshot(db,account,id):
        result={}
        for table,extra in [('hybrid_tasks',''),('hybrid_routing',''),('mail_work'," AND stage='semantic'"),('message_attention','')]:
            if db.execute('SELECT 1 FROM sqlite_master WHERE name=?',(table,)).fetchone():result[table]=[dict(r) for r in db.execute(f'SELECT * FROM {table} WHERE account_id=? AND message_id=?'+extra,(account,id))]
        return result

    @staticmethod
    def active(db,account,id):
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='hybrid_attempts'").fetchone() and db.execute("SELECT 1 FROM hybrid_attempt_messages m JOIN hybrid_attempts a ON a.id=m.attempt_id WHERE m.account_id=? AND m.message_id=? AND a.status='running' AND COALESCE(NULLIF(a.lease_until,0),a.created_at+120)>?",(account,id,time.time())).fetchone():return True
        return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='hybrid_tasks'").fetchone() and db.execute("SELECT 1 FROM hybrid_tasks WHERE account_id=? AND message_id=? AND lease>? AND status IN ('local_processing','cloud_processing')",(account,id,time.time())).fetchone())

    @staticmethod
    def assignment(db,account,id,values):
        before=dict(db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,id)).fetchone())
        db.execute('UPDATE message_category_assignments SET category_id=?,source=?,status=?,reason=?,rule_version=? WHERE account_id=? AND message_id=?',tuple(values[k] for k in ('category_id','source','status','reason','rule_version'))+(account,id))
        after=dict(db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,id)).fetchone())
        db.execute('INSERT INTO classification_audit(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,id,json.dumps(before),json.dumps({**after,'actor':'manual'})))
        return after

    def remove(self,account,category,fingerprint,request_id):
        input=dict(category=category,fingerprint=fingerprint)
        with taxonomy_transaction(self.path,self.categories) as db:
            prior=self.existing(db,account,'category_removed',request_id,input)
            if prior:return prior
            p=self.plan(db,account,category)
            if p['fingerprint']!=fingerprint:raise ValueError('Category membership changed; refresh the removal preview')
            if any(self.active(db,account,m['message_id']) for m in p['members']):raise ValueError('A message is currently being analyzed; retry this saved category choice shortly')
            ids=[n['id'] for n in p['nodes']];queues={};after=[]
            policies={}
            for table in ('semantic_policies','semantic_content_patterns'):
                if db.execute('SELECT 1 FROM sqlite_master WHERE name=?',(table,)).fetchone():
                    policies[table]=[dict(r) for r in db.execute(f'SELECT * FROM {table} WHERE account_id=? AND target_category IN (SELECT value FROM json_each(?))',(account,json.dumps(ids)))]
                    db.execute(f'UPDATE {table} SET enabled=0 WHERE account_id=? AND target_category IN (SELECT value FROM json_each(?))',(account,json.dumps(ids)))
            aliases=[dict(r) for r in db.execute('SELECT * FROM taxonomy.category_aliases WHERE alias IN (SELECT value FROM json_each(?))',(json.dumps(ids),))]
            for node in p['nodes']:
                db.execute("UPDATE taxonomy.categories SET source='retired' WHERE id=?",(node['id'],))
                db.execute("UPDATE taxonomy.category_hierarchy SET state='retired' WHERE category_id=?",(node['id'],))
                db.execute('INSERT OR REPLACE INTO taxonomy.category_aliases VALUES(?,?)',(node['id'],p['replacement']))
            queued=0
            for m in p['members']:
                id=m['message_id'];queues[id]=self.queue_snapshot(db,account,id)
                values=dict(category_id=p['replacement'],source=m['source'] if p['replacement']!='other' else 'automatic',status='classified' if p['replacement']!='other' else 'needs_review',reason='category_removed:'+request_id,rule_version=m['rule_version'])
                after.append(self.assignment(db,account,id,values))
                reanalyze=p['replacement']=='other' and not m['in_trash'];queued+=reanalyze
                if 'message_attention' in queues[id]:db.execute("INSERT OR REPLACE INTO message_attention VALUES(?,?,?)",(account,id,'review' if reanalyze else 'protected' if values['source']=='manual' else 'organized'))
                if reanalyze:
                    if 'hybrid_tasks' in queues[id]:db.execute("INSERT INTO hybrid_tasks(account_id,message_id,content_key,status,reason) VALUES(?,?,? ,?,?) ON CONFLICT(account_id,message_id) DO UPDATE SET content_key=excluded.content_key,status=excluded.status,reason=excluded.reason,provider=NULL,model=NULL,due=0,lease=0,attempts=0,updated_at=CURRENT_TIMESTAMP",(account,id,m['body_digest'],'waiting_cloud' if m['body_status']=='complete' else 'waiting_body','Category removed; awaiting current taxonomy analysis'))
                    if 'hybrid_routing' in queues[id]:db.execute('DELETE FROM hybrid_routing WHERE account_id=? AND message_id=?',(account,id))
                    if 'mail_work' in queues[id]:db.execute("INSERT INTO mail_work(account_id,message_id,stage,fingerprint,status) VALUES(?,?,'semantic',?,'pending') ON CONFLICT(account_id,message_id,stage) DO UPDATE SET status='pending',fingerprint=excluded.fingerprint,attempts=0,due=0,lease=0,error_kind=NULL",(account,id,'category_removed:'+request_id))
            result=dict(id=category,name=p['category']['name'],status='removed',messages_changed=len(after),queued=queued,in_trash=sum(m['in_trash'] for m in p['members']),reused_parent=p['replacement']!='other')
            return self.record(db,account,'category_removed',dict(request_id=request_id,input=input,name=p['category']['name'],category_ids=ids,nodes=p['nodes'],members=p['members'],after=after,queues=queues,aliases=aliases,policies=policies,replacement=p['replacement'],result=result))

    def undo(self,account,operation):
        with taxonomy_transaction(self.path,self.categories) as db:
            prior=db.execute("SELECT id,detail FROM canonical_taxonomy_audit WHERE account_id=? AND action='category_change_undone' AND json_extract(detail,'$.original')=?",(account,operation)).fetchone()
            if prior:return dict(operation_id=prior['id'],**json.loads(prior['detail'])['result'])
            row=db.execute("SELECT * FROM canonical_taxonomy_audit WHERE id=? AND account_id=? AND action IN ('category_created','category_removed')",(operation,account)).fetchone()
            if not row:raise ValueError('Category change is unavailable in this account')
            saved=json.loads(row['detail']);restored=0;skipped=0
            if row['action']=='category_created':
                id=saved['result']['id'];current=self.category(db,account,id)
                if any(current[k]!=saved['input'][field] for k,field in [('name','name'),('icon_key','icon'),('parent_id','parent')]):raise ValueError('Category metadata changed; preserve the newer decision')
                if db.execute('SELECT 1 FROM message_category_assignments WHERE category_id=? LIMIT 1',(id,)).fetchone() or db.execute("SELECT 1 FROM taxonomy.category_hierarchy WHERE parent_id=? AND state='published'",(id,)).fetchone():raise ValueError('This category now contains messages or sections; use its removal preview instead')
                db.execute("UPDATE taxonomy.categories SET source='retired' WHERE id=?",(id,));db.execute("UPDATE taxonomy.category_hierarchy SET state='retired' WHERE category_id=?",(id,))
            else:
                for node in saved['nodes']:
                    duplicate=db.execute("SELECT c.name FROM taxonomy.categories c WHERE c.source!='retired' AND (NOT EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id) OR EXISTS(SELECT 1 FROM taxonomy.local_category_accounts s WHERE s.category_id=c.id AND s.account_id=?))",(account,))
                    if any(r['name'].strip().casefold()==node['name'].strip().casefold() for r in duplicate):raise ValueError('An active category now uses this name; preserve it before restoring the removed category')
                    current=db.execute('SELECT source FROM taxonomy.categories WHERE id=?',(node['id'],)).fetchone()
                    if not current or current['source']!='retired':raise ValueError('Category metadata changed since removal; preserve the newer decision')
                    db.execute('UPDATE taxonomy.categories SET source=? WHERE id=?',(node['source'],node['id']))
                    db.execute('UPDATE taxonomy.category_hierarchy SET parent_id=?,kind=?,state=? WHERE category_id=?',(node['parent_id'],node['kind'],node['state'],node['id']))
                    alias=db.execute('SELECT target FROM taxonomy.category_aliases WHERE alias=?',(node['id'],)).fetchone()
                    if not alias or alias['target']!=saved['replacement']:raise ValueError('Category alias changed; preserve the newer decision')
                    db.execute('DELETE FROM taxonomy.category_aliases WHERE alias=?',(node['id'],))
                for a in saved['aliases']:db.execute('INSERT INTO taxonomy.category_aliases VALUES(?,?)',(a['alias'],a['target']))
                for before,after in zip(saved['members'],saved['after']):
                    id=before['message_id'];current=db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,id)).fetchone();body=db.execute('SELECT digest FROM message_content_state WHERE account_id=? AND message_id=?',(account,id)).fetchone()
                    if not current or dict(current)!=after or (body['digest'] if body else None)!=before['body_digest'] or self.active(db,account,id):skipped+=1;continue
                    self.assignment(db,account,id,before);restored+=1
                    for table,rows in saved['queues'][id].items():
                        extra=" AND stage='semantic'" if table=='mail_work' else ''
                        db.execute(f'DELETE FROM {table} WHERE account_id=? AND message_id=?'+extra,(account,id))
                        for original in rows:
                            columns=list(original);db.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",tuple(original.values()))
                for table,rows in saved['policies'].items():
                    for original in rows:
                        fields=[k for k in original if k!='enabled'];db.execute(f"UPDATE {table} SET enabled=? WHERE "+' AND '.join(f'{k} IS ?' for k in fields)+' AND enabled=0',(original['enabled'],*[original[k] for k in fields]))
            result=dict(status='undone',restored=restored,preserved_newer_decisions=skipped)
            return self.record(db,account,'category_change_undone',dict(original=operation,name=saved['name'],result=result))

    def history(self,account):
        with closing(self.connect()) as db:
            undone={r[0] for r in db.execute("SELECT json_extract(detail,'$.original') FROM canonical_taxonomy_audit WHERE account_id=? AND action='category_change_undone'",(account,))}
            return [dict(id=r['id'],action=r['action'],name=r['name'],created_at=r['created_at'],undone=r['id'] in undone) for r in db.execute("SELECT id,action,created_at,json_extract(detail,'$.name') name FROM canonical_taxonomy_audit WHERE account_id=? AND action IN ('category_created','category_removed') ORDER BY id DESC LIMIT 10",(account,))]
