"""AI root-scope reviews and explicitly approved, non-destructive consolidation.

Root checks rotate through changed scopes alongside normal mail classification.
Each review checks at most two roots and proposes at most one candidate merge.
A second bounded semantic review must confirm compatibility before the candidate
is offered to the user. Existing global request and payment controls still apply.

Approval queues source mail for the ordinary AI pipeline; it never assigns mail
by category name or moves it using a hand-written semantic rule.
"""
import json,time
from email_agent.application.semantic_mail import digest
from email_agent.application.tag_analysis import VERSION,_label
from email_agent.application.root_scope import ROOT_SCOPE_CONTRACT,SEPARATION_BASES,independent_scope
from email_agent.infrastructure.database.category_visibility import active_rebuild


def initialize(db):
    from email_agent.infrastructure.database.merge_review_store import initialize as initialize_merge_reviews
    initialize_merge_reviews(db)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS tag_root_scope_policy(account_id TEXT PRIMARY KEY,reference TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS tag_root_scope_checks(account_id TEXT,review_id TEXT,root_id TEXT,definition TEXT,broad INTEGER,reason TEXT,attempt_id INTEGER,PRIMARY KEY(account_id,review_id,root_id));
    CREATE TABLE IF NOT EXISTS tag_root_idle_reviews(account_id TEXT PRIMARY KEY,revision TEXT,attempts INTEGER NOT NULL,due REAL NOT NULL,complete INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS tag_root_merges(account_id TEXT,review_id TEXT,source_root TEXT,target_root TEXT,proposal_id TEXT,state TEXT NOT NULL,PRIMARY KEY(account_id,review_id,source_root));
    """)
    db.execute("CREATE INDEX IF NOT EXISTS root_creation_draft_lookup ON semantic_taxonomy_proposals(account_id,status,json_extract(payload,'$.action'),json_extract(payload,'$.source'),json_extract(payload,'$.review_id'),json_extract(payload,'$.tag_path'))")
    db.execute("CREATE INDEX IF NOT EXISTS root_merge_draft_lookup ON semantic_taxonomy_proposals(account_id,json_extract(payload,'$.review_id'),status) WHERE json_extract(payload,'$.action')='merge_roots'")
    columns={r[1] for r in db.execute('PRAGMA table_info(tag_root_scope_checks)')}
    if 'observed_support' not in columns:db.execute('ALTER TABLE tag_root_scope_checks ADD COLUMN observed_support INTEGER NOT NULL DEFAULT 0')
    for column in ('peer_revision','purpose_revision'):
        if column not in columns:db.execute('ALTER TABLE tag_root_scope_checks ADD COLUMN '+column+' TEXT')
    db.execute('CREATE TABLE IF NOT EXISTS tag_scope_reanalysis(account_id TEXT,message_id TEXT,input_fingerprint TEXT,root_id TEXT,purpose_id TEXT,scope_revision TEXT,attempt_id INTEGER,reason TEXT,PRIMARY KEY(account_id,message_id,input_fingerprint,root_id,purpose_id,scope_revision))')
    with db:
        for policy in db.execute('SELECT account_id FROM tag_root_scope_policy').fetchall():
            account=policy[0];review=active_rebuild(db,account)
            for p in db.execute("SELECT id,payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='suggested' AND json_extract(payload,'$.source')='tag_pipeline' AND json_extract(payload,'$.review_id')=?",(account,review)).fetchall():
                plan=json.loads(p['payload']);path=plan.get('tag_path',[])
                if plan.get('action')!='create' or len(path)!=1:continue
                root=db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND id=? AND state='collecting'",(account,path[0])).fetchone()
                if root and not reviewed(db,account,root):
                    db.execute("UPDATE semantic_taxonomy_proposals SET status='deferred' WHERE id=?",(p['id'],))
                    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'comparative_scope_contract_updated',?)",(p['id'],json.dumps(dict(contract=ROOT_SCOPE_CONTRACT,assignments_changed=0))))


def pending_merges(db,account):
    review=active_rebuild(db,account)
    roots={r['id']:dict(r) for r in db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND kind='root' AND state IN ('published','collecting')",(account,))}
    active=[]
    for row in db.execute("SELECT id,status,payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('validation_pending','suggested','deferred','approved') AND json_extract(payload,'$.action')='merge_roots' AND json_extract(payload,'$.review_id')=?",(account,review)).fetchall():
        try:plan=json.loads(row['payload'])
        except (ValueError,TypeError):continue
        if not isinstance(plan,dict) or not isinstance(plan.get('merge_roots'),list) or not isinstance(plan.get('expected_roots'),list):continue
        if not all(isinstance(id,str) for id in plan['merge_roots']) or any(not isinstance(old,dict) or not isinstance(old.get('id'),str) for old in plan['expected_roots']):continue
        selected=[roots.get(id) for id in plan['merge_roots']]
        expected=plan.get('expected_roots',[])
        current=bool(selected) and all(selected) and len(expected)==len(selected) and all(old['id'] in roots and all(roots[old['id']].get(k)==old.get(k) for k in ('name','scope','state','category_id')) for old in expected)
        published={r['id'] for r in selected if r and r['state']=='published' and r['category_id']}
        stable_target=not published or plan.get('merge_target') in published
        if row['status']!='approved' and (not current or not stable_target):
            db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=? AND status IN ('validation_pending','suggested','deferred')",(row['id'],))
            db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'stale_merge_preview',?)",(row['id'],json.dumps(dict(reason='Merge sources changed or target does not retain an existing category',assignments_changed=0))))
            continue
        active.append(plan['merge_roots'])
    return active



def draft_replacements(db,account):
    """Project one verified structural choice, retaining source drafts/history.

    No names are matched and no mail is reassigned. An invalidated/rejected
    replacement automatically exposes its original drafts again. Human-approved
    creations take precedence over an unapproved combination.
    """
    required={'tag_concepts','tag_merge_validations'}
    if {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('tag_concepts','tag_merge_validations')")}!=required:return {}
    review=active_rebuild(db,account)
    roots={r['id']:dict(r) for r in db.execute(
        "SELECT * FROM tag_concepts WHERE account_id=? AND kind='root'",(account,))}
    approved=set()
    for r in db.execute("SELECT json_extract(payload,'$.tag_path') tag_path FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('approved','applied') AND json_extract(payload,'$.action')='create' AND json_extract(payload,'$.source')='tag_pipeline' AND json_extract(payload,'$.review_id') IS ?",(account,review)):
        path=json.loads(r['tag_path'] or '[]')
        if len(path)==1 and roots.get(path[0],{}).get('state')=='collecting':approved.add(path[0])
    replacements={}
    for row in db.execute("""SELECT p.id,p.status,p.payload FROM semantic_taxonomy_proposals p
        JOIN tag_merge_validations v ON v.proposal_id=p.id AND v.fingerprint=p.fingerprint AND v.accepted=1
        WHERE p.account_id=? AND p.status IN ('suggested','approved')
        AND json_extract(p.payload,'$.action')='merge_roots'
        AND json_extract(p.payload,'$.review_id')=? ORDER BY p.rowid""",(account,review)):
        plan=json.loads(row['payload']);expected=plan.get('expected_roots',[])
        ids=plan.get('merge_roots',[])
        from email_agent.infrastructure.database.merge_review_store import published_peers
        if row['status']!='approved' and plan.get('comparison_catalog')!=published_peers(db,account,ids):continue
        if not isinstance(ids,list) or not ids or any(not isinstance(i,str) for i in ids):continue
        if not isinstance(expected,list) or any(not isinstance(r,dict) or not isinstance(r.get('id'),str) for r in expected):continue
        if len(expected)!=len(ids) or {r['id'] for r in expected}!=set(ids):continue
        if any(r['id'] not in roots or any(roots[r['id']].get(k)!=r.get(k) for k in ('name','scope','state','category_id')) for r in expected):continue
        if approved.intersection(ids):continue
        for r in expected:
            if r['state']=='collecting' and not r['category_id']:
                replacements.setdefault((review,r['id']),row['id'])
    return replacements


def replacement_for_plan(db,account,plan,replacements=None):
    path=plan.get('tag_path',[])
    if plan.get('source')!='tag_pipeline' or plan.get('action')!='create' or len(path)!=1:return None
    if replacements is None:replacements=draft_replacements(db,account)
    # Include review identity in the map instead of issuing one DB read per card.
    return replacements.get((plan.get('review_id'),path[0]))


def scoped(db,account):
    return bool(db.execute('SELECT 1 FROM tag_root_scope_policy WHERE account_id=?',(account,)).fetchone())


def definition(root):return digest([ROOT_SCOPE_CONTRACT,root['name'],root['scope']])


def comparison_context(db,account):
    review=active_rebuild(db,account)
    valid='''SELECT x.root_id,x.purpose_id FROM tag_analyses x
        JOIN messages m USING(account_id,message_id)
        JOIN message_content_state c USING(account_id,message_id)
        JOIN message_category_assignments a USING(account_id,message_id)
        LEFT JOIN message_list_headers h USING(account_id,message_id)
        WHERE x.account_id=? AND x.review_id=? AND x.version=? AND x.uncertain=0
        AND a.source!='manual' AND c.status='complete' AND x.content_digest IS c.digest
        AND x.subject=m.subject AND x.sender=m.sender AND x.headers_json IS COALESCE(h.headers,'{}')
        AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM'))'''
    distribution={}
    for row in db.execute('WITH valid AS ('+valid+''') SELECT v.root_id,v.purpose_id,t.name,COUNT(*) n
        FROM valid v LEFT JOIN tag_concepts t ON t.account_id=? AND t.id=v.purpose_id
        GROUP BY v.root_id,v.purpose_id''',(account,review,VERSION,account)):
        distribution.setdefault(row[0],[]).append(dict(purpose_id=row[1],purpose=row[2],count=row[3]))
    roots=[dict(r) for r in db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND kind='root' AND state IN ('published','collecting')",(account,))]
    for root in roots:
        root['purpose_distribution']=distribution.get(root['id'],[])
        root['support']=sum(p['count'] for p in root['purpose_distribution'])
    return dict(roots=roots)


def reviewed(db,account,root,context=None):
    if not scoped(db,account):return True
    r=db.execute('SELECT broad,definition,peer_revision,purpose_revision FROM tag_root_scope_checks WHERE account_id=? AND review_id=? AND root_id=?',(account,active_rebuild(db,account),root['id'])).fetchone()
    if not r or not r['broad'] or r['definition']!=definition(root):return False
    context=comparison_context(db,account) if context is None else context
    current=next((v for v in context['roots'] if v['id']==root['id']),None)
    return bool(current and r['peer_revision']==peer_revision(context,root['id']) and r['purpose_revision']==purpose_revision(current))


def peer_revision(context,id):
    return digest(sorted((r['id'],r['name'],r['scope']) for r in context['roots'] if r['id']!=id and (r.get('support',0)>=3 or r.get('state')=='published')))


def purpose_revision(root):
    return digest(sorted((p['purpose_id'] or '',p['purpose'] or '') for p in root.get('purpose_distribution',[])))


def enrich(db,account,context):
    if not scoped(db,account):return context
    review=active_rebuild(db,account)
    # Same current-input contract as the ordinary saved-reading selector. Keep
    # only diverse representatives in the prompt, not another full-body export.
    samples={};counts={}
    valid="""WITH valid AS MATERIALIZED (
        SELECT x.*,COUNT(*) OVER(PARTITION BY x.root_id) support,
            ROW_NUMBER() OVER(PARTITION BY x.root_id,x.relationship_id,x.purpose_id ORDER BY x.updated_at DESC) pair_rank
        FROM tag_analyses x JOIN messages m USING(account_id,message_id)
        JOIN message_content_state c USING(account_id,message_id)
        JOIN message_category_assignments a USING(account_id,message_id)
        LEFT JOIN message_list_headers h USING(account_id,message_id)
        WHERE x.account_id=? AND x.review_id=? AND x.version=? AND x.uncertain=0
          AND a.source!='manual' AND c.status='complete' AND x.content_digest IS c.digest
          AND x.subject=m.subject AND x.sender=m.sender AND x.headers_json IS COALESCE(h.headers,'{}')
          AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM')))"""
    query=valid+""",
        diverse AS (SELECT *,ROW_NUMBER() OVER(PARTITION BY root_id ORDER BY updated_at DESC) root_rank FROM valid WHERE pair_rank=1)
        SELECT root_id,message_id,intent,relationship_id,purpose_id,input_fingerprint,support FROM diverse WHERE root_rank<=4"""
    for row in db.execute(query,(account,review,VERSION)):
        counts[row['root_id']]=row['support']
        samples.setdefault(row['root_id'],[]).append({k:row[k] for k in ('message_id','intent','relationship_id','purpose_id','input_fingerprint')})
    # Purpose coverage uses every valid reading, not only the four displayed
    # representatives. Storage fingerprints remain local optimistic-lock guards.
    distributions={}
    for row in db.execute(valid+" SELECT v.root_id,v.purpose_id,t.name,COUNT(*) n FROM valid v LEFT JOIN tag_concepts t ON t.id=v.purpose_id AND t.account_id=v.account_id GROUP BY v.root_id,v.purpose_id ORDER BY v.root_id,v.purpose_id",(account,review,VERSION)):
        distributions.setdefault(row['root_id'],[]).append(dict(purpose_id=row['purpose_id'],purpose=row['name'],count=row['n']))
    for root in context['roots']:
        root['support']=counts.get(root['id'],0)
        root['purpose_distribution']=distributions.get(root['id'],[])
    context['pending_root_merges']=pending_merges(db,account)
    awaiting={id for pair in context['pending_root_merges'] for id in pair}
    pending=[]
    for root in context['roots']:
        check=db.execute('SELECT definition,broad,observed_support,peer_revision,purpose_revision,attempt_id FROM tag_root_scope_checks WHERE account_id=? AND review_id=? AND root_id=?',(account,review,root['id'])).fetchone()
        peers=peer_revision(context,root['id']);purposes=purpose_revision(root)
        checked=bool(check and check['definition']==definition(root) and check['peer_revision']==peers and check['purpose_revision']==purposes)
        if checked and not check['broad'] and counts.get(root['id'],0)>=check['observed_support']+3:checked=False
        needs=counts.get(root['id'],0)>=3 and not checked
        root.update(peer_revision=peers,purpose_revision=purposes,support=counts.get(root['id'],0),members=samples.get(root['id'],[]),review_required=False)
        if needs:pending.append((check['attempt_id'] or 0 if check else 0,root))
    # Oldest unreviewed evidence wins across published and draft roots;
    # recurring published updates must not starve a supported draft indefinitely.
    for _,root in sorted(pending,key=lambda item:(item[0],0 if item[1]['state']=='published' and item[1]['id'] not in awaiting else 1 if item[1]['state']=='published' else 2))[:2]:root['review_required']=True
    context['rejected_root_merges']=[json.loads(r[0]).get('merge_roots',[]) for r in db.execute("SELECT payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='dismissed' AND json_extract(payload,'$.action')='merge_roots' AND json_extract(payload,'$.review_id')=?",(account,review))]
    return context


def record(store,account,raw,context,attempt_id):
    """Optional structural suggestions cannot invalidate accepted mail analyses."""
    obj=json.loads(raw);roots={r['id']:r for r in context['roots']};derived_merges=[]
    with store.semantic.connect() as db,db:
        if not scoped(db,account):return
        review=active_rebuild(db,account)
        checks=obj.get('root_checks')
        for check in (checks[:2] if isinstance(checks,list) else []):
            if not isinstance(check,dict) or not {'root_id','broad','reason','nearest_root_id','relation','boundary'}<=set(check) or not set(check)<={'root_id','broad','reason','nearest_root_id','relation','boundary','broader_name','broader_scope','reanalyse_purpose_ids','reanalyse_message_ids','merge_justified','separation_basis'} or type(check['broad']) is not bool or not isinstance(check['root_id'],str):continue
            if check.get('separation_basis') not in SEPARATION_BASES:continue
            root=roots.get(check['root_id'])
            targets={r['id'] for r in roots.values() if r.get('review_required')}
            if check['root_id'] not in targets:continue
            if not root or root.get('support',0)<3:continue
            relation=check['relation'];nearest=check['nearest_root_id']
            if relation not in ('distinct','equivalent','narrower','overlapping','no_other_root'):continue
            if relation=='no_other_root':
                if nearest is not None or len(roots)!=1:continue
            elif not isinstance(nearest,str) or nearest not in roots or nearest==root['id']:continue
            try:reason=_label(check['reason'],500);boundary=_label(check['boundary'],400)
            except ValueError:continue
            current=db.execute('SELECT * FROM tag_concepts WHERE account_id=? AND id=?',(account,root['id'])).fetchone()
            if not current or definition(current)!=definition(root):continue
            from email_agent.infrastructure.database.tag_store import current_evidence
            members=[current_evidence(db,account,m['message_id']) for m in root.get('members',[])]
            if not members or any(not m or m['root_id']!=root['id'] or m['input_fingerprint']!=old['input_fingerprint'] for m,old in zip(members,root['members'])):continue
            previous=db.execute('SELECT definition,observed_support FROM tag_root_scope_checks WHERE account_id=? AND review_id=? AND root_id=?',(account,review,root['id'])).fetchone()
            awaiting_comparison=bool(previous and previous['definition']!=definition(current) and previous['observed_support']==root.get('support',0))
            assessed=dict(current);broad=independent_scope(check)
            if not broad and not awaiting_comparison and relation in ('distinct','no_other_root') and current['state']=='collecting' and current['category_id'] is None and check.get('broader_name') and check.get('broader_scope'):
                try:name=_label(check['broader_name'],60);scope=_label(check['broader_scope'],240)
                except ValueError:continue
                from email_agent.infrastructure.database.tag_store import name_key
                if name_key(scope)!=name_key(current['scope']) and not db.execute("SELECT 1 FROM tag_concepts WHERE account_id=? AND kind='root' AND id!=? AND state IN ('collecting','published') AND name_key=?",(account,root['id'],name_key(name))).fetchone():
                    db.execute('UPDATE tag_concepts SET name=?,name_key=?,scope=?,updated_at=? WHERE account_id=? AND id=?',(name,name_key(name),scope,time.time(),account,root['id']))
                    assessed.update(name=name,scope=scope)  # Rename is not a successful scope comparison.
                    db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'ai_draft_root_generalized',?)",(account,json.dumps(dict(before=dict(current),name=name,scope=scope,attempt_id=attempt_id,reason=reason))))
            # AI may flag a whole purpose or an individually supplied member.
            # Preserve assignments; no destination is chosen by maintenance code.
            misfits=check.get('reanalyse_purpose_ids',[])
            allowed={p['purpose_id'] for p in root.get('purpose_distribution',[]) if p['purpose_id']}
            selected=check.get('reanalyse_message_ids',[])
            supplied={m['message_id'] for m in root.get('members',[])}
            candidates=set()
            if isinstance(misfits,list) and len(misfits)<=2 and all(isinstance(p,str) and p in allowed for p in misfits):
                for purpose in set(misfits):
                    candidates.update(r[0] for r in db.execute('SELECT message_id FROM tag_analyses WHERE account_id=? AND root_id=? AND purpose_id=? AND version=?',(account,root['id'],purpose,VERSION)))
            if isinstance(selected,list) and len(selected)<=4 and all(isinstance(m,str) and m in supplied for m in selected):
                candidates.update(selected)
            if current['state']=='published':
                queued=[]
                for message in sorted(candidates):
                    proof=current_evidence(db,account,message)
                    if not proof or proof['root_id']!=root['id']:continue
                    # Empty purpose identities must not defeat SQLite's UNIQUE
                    # guard through NULL semantics on otherwise unchanged mail.
                    purpose=proof['purpose_id'] or ''
                    inserted=db.execute('INSERT OR IGNORE INTO tag_scope_reanalysis VALUES(?,?,?,?,?,?,?,?)',(account,message,proof['input_fingerprint'],root['id'],purpose,definition(current),attempt_id,reason)).rowcount
                    if not inserted:continue
                    db.execute('INSERT INTO tag_analysis_history(account_id,message_id,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(account,message,json.dumps(dict(db.execute('SELECT * FROM tag_analyses WHERE account_id=? AND message_id=?',(account,message)).fetchone())),json.dumps(dict(scope_reanalysis=True,reason=reason,attempt_id=attempt_id)),time.time()))
                    db.execute('UPDATE tag_analyses SET version=? WHERE account_id=? AND message_id=?',('scope-pending:'+VERSION,account,message))
                    db.execute("INSERT INTO hybrid_tasks(account_id,message_id,content_key,status,reason) VALUES(?,?,?,'waiting_cloud',?) ON CONFLICT(account_id,message_id) DO UPDATE SET status='waiting_cloud',reason=excluded.reason,due=0,lease=0",(account,message,proof['content_digest'],'Category scope audit: '+reason));queued.append(message)
                if queued:db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'ai_scope_reanalysis',?)",(account,json.dumps(dict(root_id=root['id'],message_ids=queued,attempt_id=attempt_id,assignments_changed=0))))
            root.update(name=assessed['name'],scope=assessed['scope'])
            comparison=reason+' Nearest-root relation: '+relation+'. Separation basis: '+check['separation_basis']+'. Boundary: '+boundary
            db.execute('INSERT OR REPLACE INTO tag_root_scope_checks(account_id,review_id,root_id,definition,broad,reason,attempt_id,observed_support) VALUES(?,?,?,?,?,?,?,?)',(account,review,root['id'],definition(current),int(broad),comparison,attempt_id,root.get('support',0)))
            db.execute('UPDATE tag_root_scope_checks SET peer_revision=?,purpose_revision=? WHERE account_id=? AND review_id=? AND root_id=?',(peer_revision(context,root['id']),purpose_revision(root),account,review,root['id']))
            explicit_overlap=(relation=='overlapping' or check['separation_basis']!='independent_area') and check.get('merge_justified') is True and check.get('broader_name') and check.get('broader_scope')
            if nearest in roots and (relation in ('equivalent','narrower') or explicit_overlap) and root.get('support',0)>=3 and roots[nearest].get('support',0)>=3:
                other=roots[nearest]
                name=check.get('broader_name') if check.get('merge_justified') is True and check.get('broader_name') else other['name']
                scope=check.get('broader_scope') if check.get('merge_justified') is True and check.get('broader_scope') else other['scope']
                if name and scope:
                    proof=[m['message_id'] for r in (root,other) for m in r.get('members',[])]
                    target=other if other.get('state')=='published' or root.get('state')!='published' else root
                    derived_merges.append(dict(root_ids=[root['id'],nearest],target_root_id=target['id'],name=name,scope=scope,reason=boundary,evidence_message_ids=proof))
            # Hide an unapproved narrow draft until AI supports a broad scope.
            for p in db.execute("SELECT id,payload,status FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('suggested','deferred') AND json_extract(payload,'$.source')='tag_pipeline' AND json_extract(payload,'$.review_id')=?",(account,review)).fetchall():
                plan=json.loads(p['payload'])
                if plan.get('action')!='merge_roots' and plan.get('tag_path')==[root['id']]:
                    state='suggested' if broad and definition(assessed)==definition(root) else 'deferred'
                    db.execute('UPDATE semantic_taxonomy_proposals SET status=? WHERE id=?',(state,p['id']))
                    if state!=p['status']:db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'root_scope_review',?)",(p['id'],json.dumps(check)))
    suggestions=obj.get('root_merges')
    candidates=(suggestions if isinstance(suggestions,list) else [])+derived_merges
    with store.semantic.connect() as db,db:awaiting=pending_merges(db,account)
    for suggestion in candidates[:3]:
        try:
            if any(set(suggestion.get('root_ids',[]))&set(pair) for pair in awaiting):continue
            if any(set(suggestion.get('root_ids',[]))==set(pair) for pair in context.get('rejected_root_merges',[])):continue
            propose(store,account,suggestion,roots,attempt_id)
            break  # At most one proposal per existing batch or bounded idle review.
        except (ValueError,TypeError,KeyError):continue


def propose(store,account,suggestion,roots,attempt_id):
    required={'root_ids','target_root_id','name','scope','reason','evidence_message_ids'}
    if not isinstance(suggestion,dict) or set(suggestion)!=required:raise ValueError('Invalid consolidation proposal')
    ids=suggestion['root_ids'];target=suggestion['target_root_id']
    if not isinstance(ids,list) or not 2<=len(ids)<=8 or len(set(ids))!=len(ids) or target not in ids or any(i not in roots for i in ids):raise ValueError('Choose distinct current account roots')
    if any(roots[i].get('support',0)<3 for i in ids):raise ValueError('Every root needs recurring current evidence')
    proof=suggestion['evidence_message_ids']
    allowed={m['message_id']:r['id'] for r in roots.values() for m in r.get('members',[])}
    if not isinstance(proof,list) or not 2<=len(proof)<=16 or any(p not in allowed or allowed[p] not in ids for p in proof) or {allowed[p] for p in proof}!=set(ids):raise ValueError('Grounded evidence from every merged root required')
    name=_label(suggestion['name'],60);scope=_label(suggestion['scope'],1000);reason=_label(suggestion['reason'],500)
    with store.semantic.connect() as db,db:
        review=active_rebuild(db,account)
        expected=[dict(db.execute('SELECT * FROM tag_concepts WHERE account_id=? AND id=?',(account,i)).fetchone()) for i in ids]
        if any(c['state'] not in ('published','collecting') or definition(c)!=definition(roots[c['id']]) for c in expected):raise ValueError('Root changed before review')
        published={c['id'] for c in expected if c['state']=='published' and c['category_id']}
        if published and target not in published:raise ValueError('Retain an existing published category as merge target')
        pending_merges(db,account)
        for rejected in db.execute("SELECT id,payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='dismissed' AND json_extract(payload,'$.action')='merge_roots' AND json_extract(payload,'$.review_id')=?",(account,review)):
            if set(json.loads(rejected['payload']).get('merge_roots',[]))==set(ids):return rejected['id']
        active_key=None
        for existing in db.execute("SELECT id,status,payload,proposal_key FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('validation_pending','suggested','approved') AND json_extract(payload,'$.action')='merge_roots' AND json_extract(payload,'$.review_id')=?",(account,review)):
            old=json.loads(existing['payload'])
            if set(old['merge_roots'])&set(ids):
                if existing['status']=='approved':return existing['id']
                if existing['status']!='approved' and set(old['merge_roots'])<set(ids):continue
                if set(old['merge_roots'])!=set(ids) or (old['name']==name and old['merge_scope']==scope and old['merge_target']==target):return existing['id']
                # A changed combined definition needs a new exact preview/check.
                active_key=existing['proposal_key']

        from email_agent.infrastructure.database.tag_store import current_evidence
        evidence={r[0]:current_evidence(db,account,r[0]) for r in db.execute('SELECT message_id FROM tag_analyses WHERE account_id=? AND review_id=? AND version=? AND root_id IN ('+','.join('?' for _ in ids)+')',(account,review,VERSION,*ids))}
        support={i:sum(1 for v in evidence.values() if v and v['root_id']==i) for i in ids}
        evidence={k:v['input_fingerprint'] for k,v in evidence.items() if v}
        if not set(proof)<=set(evidence) or any(n<3 for n in support.values()):raise ValueError('Current evidence from every root is required')
        target_category=next(c['category_id'] for c in expected if c['id']==target)
    from email_agent.application.merge_review import REVIEW_CONTRACT
    from email_agent.infrastructure.database.merge_review_store import published_peers
    with store.semantic.connect() as db:comparison_catalog=published_peers(db,account,ids)
    plan=dict(action='merge_roots',comparison_catalog=comparison_catalog,merge_review_contract=REVIEW_CONTRACT,name=name,reason=reason,merge_scope=scope,merge_roots=sorted(ids),merge_root_names=[roots[i]['name'] for i in ids],merge_target=target,expected_roots=expected,source='tag_pipeline',analysis_policy=VERSION,review_id=review,publication_kind='category',parent_id=None,requires_approval=True,operations=[dict(kind='merge_roots',id=target)],assignments=[],policies=[],expected_categories=[],evidence_fingerprints=evidence,affected=len(evidence),supporting_count=len(evidence),category_ids=[target_category] if target_category else [],model_attempt_id=attempt_id)
    # An active editable preview keeps its identity; a newly defined candidate
    # must not collide with an old rejected/superseded plan for the same roots.
    key=active_key or digest(['tag-root-merge-4',REVIEW_CONTRACT,review,sorted(ids),target,name,scope,comparison_catalog,[(c['id'],definition(c)) for c in sorted(expected,key=lambda c:c['id'])],sorted(evidence.items())])
    return store.semantic.propose(account,key,plan)


def apply_plan(db,account,id,plan):
    from email_agent.infrastructure.database.tag_store import current_evidence
    if plan['review_id']!=active_rebuild(db,account):raise ValueError('Consolidation belongs to an earlier review')
    approval=db.execute("SELECT after_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='approved' ORDER BY id DESC LIMIT 1",(id,)).fetchone()
    if not approval or json.loads(approval[0]).get('authority')!='user':raise ValueError('Explicit user approval required for consolidation')
    roots=[]
    for before in plan['expected_roots']:
        now=db.execute('SELECT * FROM tag_concepts WHERE account_id=? AND id=?',(account,before['id'])).fetchone()
        if not now or any(now[k]!=before[k] for k in ('id','name','scope','state','category_id')):raise ValueError('Root changed; review a fresh consolidation')
        if now['category_id']:
            owners={r[0] for r in db.execute('SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?',(now['category_id'],))}
            if owners!={account}:raise ValueError('Shared roots require a separate cross-account review')
        roots.append(dict(now))
    from email_agent.infrastructure.database.merge_review_store import structural_review_current
    proposal=dict(db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE id=? AND account_id=?',(id,account)).fetchone())
    structural=structural_review_current(db,proposal)
    for m,fp in ([] if structural else plan['evidence_fingerprints'].items()):
        current=current_evidence(db,account,m)
        if not current or current['input_fingerprint']!=fp:raise ValueError('Consolidation evidence changed')
    for root in roots:
        if structural or root['id']==plan['merge_target'] or not root['category_id']:continue
        manual=db.execute("WITH RECURSIVE tree(id) AS (SELECT ? UNION SELECT h.category_id FROM taxonomy.category_hierarchy h JOIN tree t ON h.parent_id=t.id) SELECT 1 FROM message_category_assignments a JOIN tree t ON a.category_id=t.id WHERE a.account_id=? AND a.source='manual' LIMIT 1",(root['category_id'],account)).fetchone()
        if manual:raise ValueError('Protected manual decisions prevent retiring this root')
    target=next(c for c in roots if c['id']==plan['merge_target']);category=target['category_id']
    if db.execute("SELECT 1 FROM tag_concepts WHERE account_id=? AND kind='root' AND state IN ('collecting','published') AND lower(name)=lower(?) AND id NOT IN ("+','.join('?' for _ in roots)+')',(account,plan['name'],*[c['id'] for c in roots])).fetchone():raise ValueError('Another root already owns this name')
    if not category:
        category='tagcat_'+digest([account,target['id'],plan['review_id']])[:24]
        db.execute("INSERT INTO taxonomy.categories VALUES(?,?,'approved','folder-open')",(category,plan['name']))
        db.execute("INSERT INTO taxonomy.category_hierarchy VALUES(?,NULL,'root','published',?)",(category,id))
        db.execute('INSERT INTO taxonomy.local_category_accounts VALUES(?,?)',(category,account))
    else:db.execute('UPDATE taxonomy.categories SET name=? WHERE id=?',(plan['name'],category))
    previous_profile=db.execute('SELECT definition FROM semantic_profiles WHERE account_id=? AND category_id=?',(account,category)).fetchone()
    profile=json.loads(previous_profile[0]) if previous_profile else {}
    before_profile=dict(profile)
    profile.update(purpose=plan['merge_scope'],source=VERSION)
    db.execute('INSERT INTO semantic_profiles VALUES(?,?,?,1) ON CONFLICT(account_id,category_id) DO UPDATE SET definition=excluded.definition',(account,category,json.dumps(profile)))
    from email_agent.infrastructure.database.tag_store import name_key
    db.execute("UPDATE tag_concepts SET name=?,name_key=?,scope=?,state='published',category_id=?,updated_at=? WHERE account_id=? AND id=?",(plan['name'],name_key(plan['name']),plan['merge_scope'],category,time.time(),account,target['id']))
    from email_agent.infrastructure.database.merge_structure import publish as publish_structure
    for root in roots:
        if root['id']!=target['id']:publish_structure(db,account,id,root['id'],target['id'])
    queued=0
    for root in roots:
        if root['id']==target['id']:
            if root['scope']==plan['merge_scope']:continue
            # Changing the retained scope also requires checking its old mail;
            # source-only reanalysis would preserve incompatible memberships.
        else:
            db.execute("INSERT INTO tag_root_merges VALUES(?,?,?,?,?,'reanalysis')",(account,plan['review_id'],root['id'],target['id'],id))
            db.execute("UPDATE tag_concepts SET state='merging',updated_at=? WHERE id=? AND account_id=?",(time.time(),root['id'],account))
        for a in db.execute('SELECT * FROM tag_analyses WHERE account_id=? AND root_id=? AND version=?',(account,root['id'],VERSION)).fetchall():
            if not current_evidence(db,account,a['message_id']):continue
            db.execute('INSERT INTO tag_analysis_history(account_id,message_id,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(account,a['message_id'],json.dumps(dict(a)),json.dumps(dict(approved_merge=id,reanalyze_under=target['id'])),time.time()))
            db.execute("UPDATE tag_analyses SET version=? WHERE account_id=? AND message_id=?",('merge-pending:'+VERSION,account,a['message_id']))
            db.execute("UPDATE hybrid_tasks SET status='waiting_cloud',reason='Tag pipeline: approved consolidation; reanalyze current message',due=0,lease=0 WHERE account_id=? AND message_id=?",(account,a['message_id']));queued+=1
    # The merge approval replaces any still-pending root-creation previews,
    # including the retained draft, without deleting their evidence or decisions.
    for p in db.execute("SELECT id,payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('suggested','deferred','approved')",(account,)).fetchall():
        if p['id']==id:continue
        old=json.loads(p['payload'])
        if old.get('review_id')==plan['review_id'] and (old.get('tag_path') or [None])[0] in plan['merge_roots']:
            db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=?",(p['id'],))
            db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'approved_root_consolidation',?)",(p['id'],json.dumps(dict(merge_proposal=id))))
    plan['category_ids']=[category]
    db.execute("UPDATE semantic_taxonomy_proposals SET status='applied',payload=? WHERE account_id=? AND id=?",(json.dumps(plan),account,id))
    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'applied',?)",(id,json.dumps(dict(plan=plan,reanalysis_queued=queued,assignments_changed=0,before_roots=roots,before_profile=before_profile))))
    return dict(status='applied',affected=0,reanalysis_queued=queued,category_ids=[category])


def finalize(db,account):
    from email_agent.infrastructure.database.merge_structure import publish as publish_structure,original_branch
    review=active_rebuild(db,account)
    for merge in db.execute("SELECT * FROM tag_root_merges WHERE account_id=? AND review_id=? AND state='reanalysis'",(account,review)).fetchall():
        publish_structure(db,account,merge['proposal_id'],merge['source_root'],merge['target_root'])
        root=db.execute('SELECT category_id FROM tag_concepts WHERE account_id=? AND id=?',(account,merge['source_root'])).fetchone()
        pending=db.execute('SELECT 1 FROM tag_analyses WHERE account_id=? AND root_id=? LIMIT 1',(account,merge['source_root'])).fetchone()
        if pending:continue
        category=root['category_id'] if root else None
        descendants=[] if not category else [r[0] for r in db.execute('WITH RECURSIVE tree(id) AS (SELECT ? UNION SELECT h.category_id FROM taxonomy.category_hierarchy h JOIN tree t ON h.parent_id=t.id) SELECT id FROM tree',(category,))]
        descendants=original_branch(db,merge,descendants)
        if descendants is None:continue
        if descendants and db.execute('SELECT 1 FROM message_category_assignments WHERE account_id=? AND category_id IN ('+','.join('?' for _ in descendants)+') LIMIT 1',(account,*descendants)).fetchone():continue
        if any({r[0] for r in db.execute('SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?',(category,))}!={account} for category in descendants):continue
        for category in descendants:
            db.execute("UPDATE taxonomy.category_hierarchy SET state='retired' WHERE category_id=?",(category,))
            db.execute("UPDATE taxonomy.categories SET source='retired' WHERE id=?",(category,))
        db.execute("UPDATE tag_concepts SET state='superseded' WHERE account_id=? AND id=?",(account,merge['source_root']))
        db.execute("UPDATE tag_root_merges SET state='complete' WHERE account_id=? AND review_id=? AND source_root=?",(account,review,merge['source_root']))
        db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'root_merge_reanalysis_completed',?)",(merge['proposal_id'],json.dumps(dict(retired_categories=descendants,source_root=merge['source_root']))))
