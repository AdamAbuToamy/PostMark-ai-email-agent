"""Account-local AI layout checkpoints; existing assignments remain authoritative."""
import json
import time
import math
from email_agent.application.semantic_mail import digest
from email_agent.domain.navigation import descendant_ids,ancestry

class SectionLayoutStore:
    def enable_relationship_layout(self,account):
        if account not in ("personal","university"):raise ValueError("Unknown account")
        self.cache("relationship-layout-policy:"+account,"enabled")

    def relationship_layout_enabled(self,account):
        return self.cache("relationship-layout-policy:"+account)=="enabled"

    def layout_state(self,account,root,value=None):
        key="relationship-layout:"+digest([account,self.rebuild(account),root])
        if value is not None:self.cache(key,json.dumps(value));return value
        try:saved=json.loads(self.cache(key) or "{}")
        except (ValueError,TypeError):return {}
        if not isinstance(saved,dict):return {}
        if not isinstance(saved.get('superseded',[]),list) or any(not isinstance(v,str) for v in saved.get('superseded',[])):return {}
        if not isinstance(saved.get('relationships',[]),list) or any(not isinstance(v,str) for v in saved.get('relationships',[])):return {}
        due=saved.get('due',0)
        if type(due) not in (int,float) or not math.isfinite(due):return {}
        return saved

    def automatic_section_ids(self,account):
        with self.connect() as db:
            return {r[0] for r in db.execute("""SELECT h.category_id FROM taxonomy.category_hierarchy h
                JOIN taxonomy.categories c ON c.id=h.category_id
                JOIN semantic_taxonomy_proposals p ON p.id=h.approval_ref AND p.account_id=? AND p.status='applied'
                WHERE h.kind='section' AND h.state='published' AND json_extract(p.payload,'$.source')='model_sections'
                AND EXISTS(SELECT 1 FROM json_each(p.payload,'$.operations') op
                    WHERE json_extract(op.value,'$.kind')='create' AND json_extract(op.value,'$.id')=h.category_id
                    AND json_extract(op.value,'$.name')=c.name AND json_extract(op.value,'$.parent_id')=h.parent_id)
                AND NOT EXISTS(SELECT 1 FROM semantic_profiles f WHERE f.account_id=p.account_id AND f.category_id=h.category_id
                    AND json_extract(f.definition,'$.source')='user_approved')""",(account,))}

    def section_planning_catalog(self,account):
        catalog=self.model_catalog(account,include_observed=False)
        if not self.relationship_layout_enabled(account):return catalog
        from email_agent.application.section_structure import contract as structure_contract
        catalog=[dict(n,structure_contract=structure_contract()) if n.get('kind')=='root' else n for n in catalog]
        epoch=self.cache('section-restart-epoch:'+account)
        if epoch:catalog=[dict(n,planning_epoch=epoch) if n.get('kind')=='root' else n for n in catalog]
        excluded=set();relationships=set();automatic=self.automatic_section_ids(account)
        for root in (n for n in catalog if n.get('kind')=='root'):
            state=self.layout_state(account,root['id'])
            if isinstance(state.get('pending'),dict):
                # Freeze only this root's section planning while its verified
                # layout checkpoint resumes. Primary classification uses the
                # full model catalog and keeps processing new messages.
                excluded.update(descendant_ids(root['id'],catalog));continue
            relationships.update(state.get('relationships',[]))
            for old in state.get('superseded',[]):
                if old in automatic:excluded.update(descendant_ids(old,catalog))
        return [dict(n,grouping_role='relationship') if n['id'] in relationships else n for n in catalog if n['id'] not in excluded]

    def layout_batches(self,account):
        if not self.relationship_layout_enabled(account):return []
        catalog=self.model_catalog(account,include_observed=False);automatic=self.automatic_section_ids(account)
        batches=[]
        for root in (c for c in catalog if c.get('kind')=='root'):
            branch=descendant_ids(root['id'],catalog)
            if not any(c.get('parent_id')==root['id'] and c['id'] in automatic for c in catalog):continue
            state=self.layout_state(account,root['id'])
            if not any(c.get('parent_id')==root['id'] and c['id'] in automatic-set(state.get('relationships',[])) for c in catalog):continue
            if state.get('due',0)>time.time():continue
            pending=state.get('pending')
            tree=[c for c in catalog if c['id'] in branch]
            if isinstance(pending,dict) and pending.get('context')==digest(tree):
                ids=pending.get('ids',[]);current={}
                if isinstance(ids,list) and 3<=len(ids)<=24 and all(isinstance(id,str) for id in ids):
                    for start in range(0,len(ids),16):current.update(self.message_rows(account,ids[start:start+16]))
                    from email_agent.application.semantic_organizer import row_fingerprint
                    if all((row:=current.get(id)) and row['decision']['source']!='manual' and row['decision']['category_id'] in branch
                           and not set(row.get('labels') or [])&{'TRASH','SPAM'} and row.get('content_complete')
                           and row_fingerprint(row)==pending.get('evidence',{}).get(id) and self.frame_fit_verified(row,row.get('semantic') or {}) for id in ids):
                        batches.append((root,tree,[current[id] for id in ids],automatic,state));continue
            if pending:
                state=dict(state,pending=None,due=0);self.layout_state(account,root['id'],state)
            old={id for node in state.get('superseded',[]) for id in descendant_ids(node,catalog)}
            with self.connect() as db:
                ids=[r[0] for r in db.execute("""WITH eligible AS (
                    SELECT a.message_id,m.sender,m.internal_date_ms,
                        CASE WHEN a.category_id IN (SELECT value FROM json_each(?)) THEN 0 WHEN a.category_id=? THEN 1 ELSE 2 END priority
                    FROM message_category_assignments a
                    JOIN semantic_frames f USING(account_id,message_id) JOIN messages m USING(account_id,message_id)
                    JOIN message_content_state c USING(account_id,message_id)
                    WHERE a.account_id=? AND a.category_id IN (SELECT value FROM json_each(?))
                    AND a.source!='manual' AND a.status='classified' AND c.status='complete'
                    AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL
                    AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))
                ),sender_balanced AS (
                    SELECT *,ROW_NUMBER() OVER(PARTITION BY priority,sender ORDER BY internal_date_ms DESC,message_id) sender_position FROM eligible
                ),balanced AS (
                    SELECT *,ROW_NUMBER() OVER(PARTITION BY priority ORDER BY sender_position,internal_date_ms DESC,message_id) position FROM sender_balanced)
                SELECT message_id FROM balanced ORDER BY position,priority LIMIT 48
                    """,(json.dumps(sorted(old)),root['id'],account,json.dumps(branch)))]
            rows=[];size=0
            for start in range(0,len(ids),16):
                for row in self.message_rows(account,ids[start:start+16]).values():
                    n=len(row['body'].encode())
                    if len(rows)>=24 or size+n>95000 or not self.frame_fit_verified(row,row.get('semantic') or {}):continue
                    rows.append(row);size+=n
            if len(rows)>=3:batches.append((root,[c for c in catalog if c['id'] in branch],rows,automatic,state))
        return batches

    def retire_empty_layout_sections(self,account,root_id):
        """Retire only AI-superseded empty automatic sections; journal every row."""
        from email_agent.infrastructure.database.taxonomy_transaction import taxonomy_transaction
        catalog=self.model_catalog(account,include_observed=False)
        automatic=self.automatic_section_ids(account)
        wanted={id for old in self.layout_state(account,root_id).get('superseded',[]) for id in descendant_ids(old,catalog)}
        with taxonomy_transaction(self.path,self.categories) as db:
            for node in sorted([n for n in catalog if n['id'] in wanted and n['id'] in automatic],key=lambda n:len(ancestry(n['id'],catalog)),reverse=True):
                id=node['id']
                if db.execute("SELECT 1 FROM message_category_assignments WHERE category_id=?",(id,)).fetchone():continue
                if db.execute("SELECT 1 FROM taxonomy.category_hierarchy WHERE parent_id=? AND state='published'",(id,)).fetchone():continue
                if db.execute("SELECT 1 FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('suggested','approved') AND instr(payload,?)>0",(account,id)).fetchone():continue
                before=db.execute("SELECT * FROM taxonomy.categories WHERE id=?",(id,)).fetchone()
                hierarchy=db.execute("SELECT * FROM taxonomy.category_hierarchy WHERE category_id=? AND kind='section' AND state='published'",(id,)).fetchone()
                owners={r[0] for r in db.execute('SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?',(id,))}
                if not before or not hierarchy or owners!={account}:continue
                # Recheck ownership against the live row under the write lock:
                # a concurrent user rename/reparent must not be archived.
                origin=db.execute("SELECT payload FROM semantic_taxonomy_proposals WHERE id=? AND account_id=? AND status='applied'",(hierarchy['approval_ref'],account)).fetchone()
                original=json.loads(origin[0]) if origin else {}
                if original.get('source')!='model_sections' or not any(op.get('kind')=='create' and op.get('id')==id and op.get('name')==before['name'] and op.get('parent_id')==hierarchy['parent_id'] for op in original.get('operations',[])):continue
                if db.execute("SELECT 1 FROM semantic_profiles WHERE account_id=? AND category_id=? AND json_extract(definition,'$.source')='user_approved'",(account,id)).fetchone():continue
                db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'empty_layout_section_retired',?)",(account,json.dumps(dict(category=dict(before),hierarchy=dict(hierarchy),root=root_id))))
                policies=[dict(p) for p in db.execute('SELECT * FROM semantic_policies WHERE account_id=? AND target_category=?',(account,id))]
                db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'empty_layout_section_policies',?)",(account,json.dumps(dict(category_id=id,policies=policies))))
                db.execute('UPDATE semantic_policies SET enabled=0 WHERE account_id=? AND target_category=?',(account,id))
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_content_patterns'").fetchone():
                    patterns=[dict(p) for p in db.execute('SELECT * FROM semantic_content_patterns WHERE account_id=? AND target_category=?',(account,id))]
                    db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'empty_layout_section_patterns',?)",(account,json.dumps(dict(category_id=id,patterns=patterns))))
                    db.execute('UPDATE semantic_content_patterns SET enabled=0 WHERE account_id=? AND target_category=?',(account,id))
                db.execute("UPDATE taxonomy.categories SET source='retired' WHERE id=?",(id,))
                db.execute("UPDATE taxonomy.category_hierarchy SET state='archived' WHERE category_id=?",(id,))
