"""User-requested, journaled internal-section restart; no model/Gmail calls."""
import json
import time
from copy import deepcopy
from email_agent.domain.navigation import ancestry,descendant_ids
from email_agent.domain.message_category import MessageCategoryAssignment
from email_agent.application.semantic_mail import digest
from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction
from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository


class SectionRestartStore:
    def __init__(self,store):self.store=store

    def start(self,account: str,request_id: str) -> dict:
        if account not in ('personal','university') or not isinstance(request_id,str) or not request_id.strip():raise ValueError('Explicit account and restart identity required')
        store=self.store
        with store.connect() as db:
            done=db.execute("SELECT payload FROM local_organization_audit WHERE account_id=? AND kind='sections_restarted' AND json_extract(payload,'$.request_id')=?",(account,request_id)).fetchone()
            if done:return dict(json.loads(done[0]),already_started=True)
        review=store.rebuild(account)
        catalog=store.model_catalog(account,include_observed=False)
        automatic=store.automatic_section_ids(account)
        # Never remove a branch containing user-owned structure or assignments.
        with store.connect() as db:
            protected={r[0] for r in db.execute("SELECT category_id FROM message_category_assignments WHERE source='manual' OR account_id!=?",(account,))}
        sections={n['id'] for n in catalog if n.get('kind')=='section' and n['id'] in automatic
                  and set(descendant_ids(n['id'],catalog))<=automatic and not set(descendant_ids(n['id'],catalog))&protected}
        roots={n['id']:n for n in catalog if n.get('kind')=='root'}
        with store.connect() as db:
            ids=[r[0] for r in db.execute("SELECT message_id FROM message_category_assignments WHERE account_id=? AND category_id IN (SELECT value FROM json_each(?))",(account,json.dumps(sorted(sections))))]
        rows=[]
        for offset in range(0,len(ids),16):rows.extend(store.message_rows(account,ids[offset:offset+16]).values())
        prepared=[]
        for row in rows:
            path=ancestry(row['decision']['category_id'],catalog)
            if not path or path[0]['id'] not in roots:raise ValueError('Section has no approved root')
            root=path[0]['id'];frame=deepcopy(row['semantic'])
            frame['suggested_category_id']=root
            frame['attributes']={k:v for k,v in frame.get('attributes',{}).items() if k not in ('section_id','section_name')}
            frame.pop('section_fit',None);frame.pop('section_proposal_quality_verified',None)
            frame['navigation_fits']={}
            frame['section_unresolved']=True
            frame.pop('proposed_section_name',None)
            if not store.frame_fit_verified(row,frame):raise ValueError('Existing root evidence is not current; preserve the section')
            prepared.append((row,root,frame))
        with taxonomy_transaction(store.path,store.categories) as db:
            now=time.time()
            if db.execute("SELECT 1 FROM hybrid_attempts WHERE account_id=? AND status='running' AND lease_until>?",(account,now)).fetchone() or db.execute('SELECT 1 FROM hybrid_tasks WHERE account_id=? AND lease>?',(account,now)).fetchone():raise ValueError('Active work; retry at a natural boundary')
            if db.execute("SELECT 1 FROM local_organization_audit WHERE account_id=? AND kind='sections_restarted' AND json_extract(payload,'$.request_id')=?",(account,request_id)).fetchone():raise ValueError('Restart already committed; reread result')
            for root in roots.values():
                current=db.execute("SELECT c.name,h.kind,h.parent_id,h.state FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE c.id=?",(root['id'],)).fetchone()
                if not current or tuple(current)!=(root['name'],'root',None,'published'):raise ValueError('Approved root changed; retry with current evidence')
            def journal(kind,value):db.execute('INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,?,?)',(account,kind,json.dumps(dict(value,request_id=request_id))))
            for node in catalog:
                if node['id'] not in sections:continue
                current=db.execute('SELECT c.*,h.parent_id,h.kind,h.state FROM taxonomy.categories c JOIN taxonomy.category_hierarchy h ON h.category_id=c.id WHERE c.id=?',(node['id'],)).fetchone()
                owners={r[0] for r in db.execute('SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?',(node['id'],))}
                if not current or current['state']!='published' or (current['name'],current['parent_id'])!=(node['name'],node['parent_id']) or owners!={account}:raise ValueError('Section ownership changed')
                journal('section_restart_structure_before',dict(category=dict(current)))
            for row,root,frame in prepared:
                id=row['message_id'];current=db.execute('SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?',(account,id)).fetchone()
                saved=db.execute('SELECT payload FROM semantic_frames WHERE account_id=? AND message_id=?',(account,id)).fetchone()
                if not current or any(current[k]!=v for k,v in row['decision'].items()) or not saved or json.loads(saved[0])!=row['semantic']:raise ValueError('Message changed during restart')
                journal('section_restart_message_before',dict(message_id=id,assignment=dict(current),frame=row['semantic']))
                after=json.dumps(frame)
                db.execute('INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)',(account,id,saved[0],after))
                db.execute('UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?',(after,account,id))
                a=MessageCategoryAssignment(account,id,root,current['source'],current['status'],'Internal sections restarted by user; approved root preserved','section-restart:'+request_id)
                if not SQLiteMessageCategoryRepository._put_in_transaction(db,a):raise ValueError('Root restoration refused; restart rolled back')
            for table in ('semantic_policies','semantic_content_patterns'):
                for r in db.execute('SELECT * FROM '+table+' WHERE account_id=? AND target_category IN (SELECT value FROM json_each(?))',(account,json.dumps(sorted(sections)))).fetchall():journal('section_restart_policy_before',dict(table=table,row=dict(r)))
                db.execute('UPDATE '+table+' SET enabled=0 WHERE account_id=? AND target_category IN (SELECT value FROM json_each(?))',(account,json.dumps(sorted(sections))))
            for r in db.execute("SELECT * FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('suggested','approved','deferred','needs_review') AND json_extract(payload,'$.source')='model_sections'",(account,)).fetchall():
                journal('section_restart_proposal_before',dict(row=dict(r)))
                db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=?",(r['id'],))
            for id in sections:
                if db.execute('SELECT 1 FROM message_category_assignments WHERE category_id=?',(id,)).fetchone():raise ValueError('Nonempty section cannot be retired')
                db.execute("UPDATE taxonomy.categories SET source='retired' WHERE id=?",(id,))
                db.execute("UPDATE taxonomy.category_hierarchy SET state='archived' WHERE category_id=?",(id,))
            checks=[dict(r) for r in db.execute('SELECT * FROM section_plan_checks WHERE account_id=?',(account,))]
            journal('section_restart_checks_before',dict(checks=checks))
            db.execute('DELETE FROM section_plan_checks WHERE account_id=?',(account,))
            for root in roots:
                key='relationship-layout:'+digest([account,review,root])
                r=db.execute('SELECT result FROM organizer_cache WHERE fingerprint=?',(key,)).fetchone()
                if r:journal('section_restart_layout_before',dict(key=key,result=r[0]));db.execute('DELETE FROM organizer_cache WHERE fingerprint=?',(key,))
            epoch_key='section-restart-epoch:'+account
            old_epoch=db.execute('SELECT result FROM organizer_cache WHERE fingerprint=?',(epoch_key,)).fetchone()
            journal('section_restart_epoch_before',dict(key=epoch_key,result=old_epoch[0] if old_epoch else None))
            db.execute('INSERT OR REPLACE INTO organizer_cache VALUES(?,?)',(epoch_key,request_id))
            result=dict(request_id=request_id,messages=len(prepared),archived_sections=sorted(sections),roots_preserved=sorted(roots))
            journal('sections_restarted',result)
        return result
