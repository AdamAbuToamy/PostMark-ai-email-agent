"""Publish an approved parent immediately, retaining every mail/category identity."""
import json
from email_agent.domain.navigation import ancestry


def published_record(db,proposal,source):
    for row in db.execute("SELECT after_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='root_merge_structure_published' ORDER BY id DESC",(proposal,)):
        record=json.loads(row[0])
        if record['source_root']==source:return record
    return None


def publish(db,account,proposal,source_root,target_root):
    if published_record(db,proposal,source_root):return True
    approved=db.execute("SELECT 1 FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='approved' AND json_extract(after_json,'$.authority')='user'",(proposal,)).fetchone()
    plan_row=db.execute("SELECT payload FROM semantic_taxonomy_proposals WHERE id=? AND account_id=? AND status IN ('approved','applied')",(proposal,account)).fetchone()
    if not approved or not plan_row:return False
    plan=json.loads(plan_row[0])
    if plan.get('action')!='merge_roots' or source_root not in plan['merge_roots'] or target_root!=plan['merge_target']:return False
    roots={r['id']:r['category_id'] for r in db.execute('SELECT id,category_id FROM tag_concepts WHERE account_id=? AND id IN (?,?)',(account,source_root,target_root))}
    source=roots.get(source_root);target=roots.get(target_root)
    if not source or not target:return False
    parent=db.execute("SELECT 1 FROM taxonomy.category_hierarchy WHERE category_id=? AND parent_id IS NULL AND kind='root' AND state='published'",(target,)).fetchone()
    if not parent:return False
    branch=[dict(r) for r in db.execute('WITH RECURSIVE tree(id) AS (SELECT ? UNION SELECT h.category_id FROM taxonomy.category_hierarchy h JOIN tree t ON h.parent_id=t.id) SELECT h.* FROM taxonomy.category_hierarchy h JOIN tree t ON t.id=h.category_id',(source,))]
    if not branch or target in {r['category_id'] for r in branch}:raise ValueError('Invalid approved merge hierarchy')
    for node in branch:
        owners={r[0] for r in db.execute('SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?',(node['category_id'],))}
        if owners!={account}:raise ValueError('Shared branches require a separate account review')
    after=[]
    for node in branch:
        changed=dict(node)
        if node['category_id']==source:changed.update(parent_id=target,kind='section',approval_ref=proposal)
        elif node['parent_id']==source:changed.update(parent_id=target,approval_ref=proposal)
        after.append(changed)
    catalog={r['category_id']:dict(id=r['category_id'],parent_id=r['parent_id'],kind=r['kind']) for r in db.execute("SELECT * FROM taxonomy.category_hierarchy WHERE state='published'")}
    for node in after:catalog[node['category_id']]=dict(id=node['category_id'],parent_id=node['parent_id'],kind=node['kind'])
    if any(not ancestry(node['category_id'],list(catalog.values())) for node in after if node['state']=='published'):raise ValueError('Merge would exceed the navigation depth or introduce an invalid parent')
    bindings=[dict(r) for r in db.execute('SELECT * FROM tag_navigation_nodes WHERE account_id=? AND root_id=?',(account,source_root))]
    for node in after:
        db.execute('UPDATE taxonomy.category_hierarchy SET parent_id=?,kind=?,approval_ref=? WHERE category_id=?',(node['parent_id'],node['kind'],node['approval_ref'],node['category_id']))
        db.execute('UPDATE tag_navigation_nodes SET parent_id=? WHERE account_id=? AND category_id=?',(node['parent_id'],account,node['category_id']))
    record=dict(source_root=source_root,target_root=target_root,before_hierarchy=branch,after_hierarchy=after,before_bindings=bindings,assignments_changed=0)
    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'root_merge_structure_published',?)",(proposal,json.dumps(record)))
    return True


def original_branch(db,merge,fallback):
    """Retire moved legacy children only when empty and still owned by this merge."""
    record=published_record(db,merge['proposal_id'],merge['source_root'])
    if not record:return fallback
    for expected in record['after_hierarchy']:
        current=db.execute('SELECT * FROM taxonomy.category_hierarchy WHERE category_id=?',(expected['category_id'],)).fetchone()
        if not current or any(current[k]!=expected[k] for k in ('parent_id','kind','state','approval_ref')):return None
    return [node['category_id'] for node in record['after_hierarchy']]
