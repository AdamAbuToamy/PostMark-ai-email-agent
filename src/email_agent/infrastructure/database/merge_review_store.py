"""Independent merge review; unchanged certified folder choices survive context refresh."""
import json,time
from email_agent.infrastructure.database.category_visibility import active_rebuild


def published_peers(db,account,source_ids):
    return [dict(id=r['id'],name=r['name'],scope=r['scope'],state=r['state']) for r in db.execute(
        "SELECT id,name,scope,state FROM tag_concepts WHERE account_id=? AND kind='root' AND state='published' ORDER BY id",(account,)) if r['id'] not in source_ids]


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS tag_merge_validation_versions(version INTEGER PRIMARY KEY);
    INSERT OR IGNORE INTO tag_merge_validation_versions VALUES(1);
    CREATE TABLE IF NOT EXISTS tag_merge_validations(proposal_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,accepted INTEGER NOT NULL,reason TEXT NOT NULL,attempt_id INTEGER,updated_at REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS tag_merge_validation_attempts(id INTEGER PRIMARY KEY,proposal_id TEXT NOT NULL,fingerprint TEXT NOT NULL,created_at REAL NOT NULL);
    """)
    if 'outcome' not in {r[1] for r in db.execute('PRAGMA table_info(tag_merge_validation_attempts)')}:
        db.execute("ALTER TABLE tag_merge_validation_attempts ADD COLUMN outcome TEXT NOT NULL DEFAULT 'semantic'")
    # A stricter semantic review invalidates only unapproved previews. Keep old
    # receipts/attempts in history; provider budgets and bounded candidate retries remain.
    if db.execute('SELECT COUNT(*) FROM tag_merge_validation_versions WHERE version IN (2,3,4,5)').fetchone()[0]!=4:
        from email_agent.application.merge_review import REVIEW_CONTRACT
        from email_agent.application.semantic_mail import digest
        for row in db.execute("SELECT id,account_id,payload FROM semantic_taxonomy_proposals WHERE status IN ('validation_pending','suggested','deferred') AND json_extract(payload,'$.action')='merge_roots'").fetchall():
            plan=json.loads(row['payload']);plan['merge_review_contract']=REVIEW_CONTRACT
            plan['comparison_catalog']=published_peers(db,row['account_id'],plan['merge_roots'])
            db.execute("UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=?,status='validation_pending' WHERE id=?",(json.dumps(plan),digest(plan),row['id']))
            db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'merge_scope_contract_updated',?,?)",(row['id'],row['payload'],json.dumps(plan)))
        db.execute('INSERT OR IGNORE INTO tag_merge_validation_versions VALUES(2)')
        db.execute('INSERT OR IGNORE INTO tag_merge_validation_versions VALUES(3)')
        db.execute('INSERT OR IGNORE INTO tag_merge_validation_versions VALUES(4)')
        db.execute('INSERT OR IGNORE INTO tag_merge_validation_versions VALUES(5)')
    # Quarantine only unapproved historical previews. Keep all decisions/history.
    for row in db.execute("SELECT id,fingerprint,status FROM semantic_taxonomy_proposals WHERE status IN ('suggested','deferred') AND json_extract(payload,'$.action')='merge_roots'").fetchall():
        valid=db.execute('SELECT 1 FROM tag_merge_validations WHERE proposal_id=? AND fingerprint=? AND accepted=1',(row['id'],row['fingerprint'])).fetchone()
        if not valid:
            db.execute("UPDATE semantic_taxonomy_proposals SET status='validation_pending' WHERE id=?",(row['id'],))
            db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'merge_validation_required',?)",(row['id'],json.dumps(dict(previous_status=row['status'],assignments_changed=0))))


def same_choice(before,after):
    context={'comparison_catalog','evidence_fingerprints','evidence_owners','source_support','affected','supporting_count'}
    return {k:v for k,v in before.items() if k not in context}=={k:v for k,v in after.items() if k not in context}


def evidence_current(db,account,plan):
    from email_agent.infrastructure.database.tag_store import current_evidence
    support={id:0 for id in plan['merge_roots']}
    for message,fingerprint in plan['evidence_fingerprints'].items():
        proof=current_evidence(db,account,message)
        if not proof or proof['input_fingerprint']!=fingerprint or proof['root_id'] not in support:return False
        if plan.get('evidence_owners') and plan['evidence_owners'].get(message)!=proof['root_id']:return False
        support[proof['root_id']]+=1
    return all(n>=3 for n in support.values())


def refresh_comparison(db,row):
    """Refresh review inputs, never source identities or the user's parent choice."""
    from email_agent.application.semantic_mail import digest
    plan=json.loads(row['payload']);peers=published_peers(db,row['account_id'],plan['merge_roots'])
    before=dict(plan);plan['comparison_catalog']=peers
    if not evidence_current(db,row['account_id'],plan):
        from email_agent.infrastructure.database.tag_store import current_evidence
        from email_agent.application.tag_analysis import VERSION
        evidence={};owners={};support={id:0 for id in plan['merge_roots']}
        for candidate in db.execute('SELECT message_id FROM tag_analyses WHERE account_id=? AND review_id=? AND version=? AND root_id IN ('+','.join('?' for _ in support)+')',(row['account_id'],plan['review_id'],VERSION,*support)).fetchall():
            proof=current_evidence(db,row['account_id'],candidate[0])
            if not proof:continue
            evidence[candidate[0]]=proof['input_fingerprint'];owners[candidate[0]]=proof['root_id'];support[proof['root_id']]+=1
        plan.update(evidence_fingerprints=evidence,evidence_owners=owners,source_support=support,affected=len(evidence),supporting_count=len(evidence))
    if before==plan:return dict(row)
    fingerprint=digest(plan)
    status='approved' if row['status']=='approved' else 'validation_pending'
    db.execute('UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=?,status=? WHERE id=?',(json.dumps(plan),fingerprint,status,row['id']))
    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'merge_comparison_refreshed',?,?)",(row['id'],json.dumps(before),json.dumps(dict(fingerprint=fingerprint,assignments_changed=0))))
    return dict(row,payload=json.dumps(plan),fingerprint=fingerprint,status=status)


def reviewed_choice(db,row):
    """A context refresh is not a different source/scope/evidence choice."""
    from email_agent.application.semantic_mail import digest
    plan=json.loads(row['payload'])
    valid=db.execute('SELECT 1 FROM tag_merge_validations WHERE proposal_id=? AND fingerprint=? AND accepted=1',(row['id'],row['fingerprint'])).fetchone()
    if not valid:
        for saved in db.execute("SELECT before_json FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='merge_comparison_refreshed'",(row['id'],)):
            before=json.loads(saved[0])
            if same_choice(before,plan) and db.execute('SELECT 1 FROM tag_merge_validations WHERE proposal_id=? AND fingerprint=? AND accepted=1',(row['id'],digest(before))).fetchone():valid=True;break
    return bool(valid)


def structural_review_current(db,row):
    """A reviewed union of existing scopes certifies a folder move, not mail.

    Membership/peer refreshes must not revoke that unchanged structural choice.
    Draft publication still needs fresh recurring evidence. Source definitions,
    ownership and hierarchy are checked again by the publication transaction.
    """
    from email_agent.application.merge_review import REVIEW_CONTRACT
    plan=json.loads(row['payload'])
    if plan.get('merge_review_contract')!=REVIEW_CONTRACT:return False
    if not plan.get('expected_roots') or not all(r.get('state')=='published' and r.get('category_id') for r in plan['expected_roots']):return False
    for before in plan['expected_roots']:
        current=db.execute('SELECT * FROM tag_concepts WHERE account_id=? AND id=?',(row['account_id'],before['id'])).fetchone()
        if not current or any(current[k]!=before[k] for k in ('name','scope','state','category_id')):return False
    return reviewed_choice(db,row)


def require_approval_ready(db,row):
    """Validate consent without conflating a folder choice with new mail classification."""
    plan=json.loads(row['payload'])
    if not reviewed_choice(db,row):raise ValueError('Merge compatibility review is pending; no categories were changed')
    for before in plan['expected_roots']:
        current=db.execute('SELECT * FROM tag_concepts WHERE account_id=? AND id=?',(row['account_id'],before['id'])).fetchone()
        if not current or any(current[k]!=before[k] for k in ('name','scope','state','category_id')):raise ValueError('Merge sources changed; review a fresh proposal')
        if not structural_review_current(db,row) and before['id']!=plan['merge_target'] and before.get('category_id'):
            manual=db.execute("WITH RECURSIVE tree(id) AS (SELECT ? UNION SELECT h.category_id FROM taxonomy.category_hierarchy h JOIN tree t ON h.parent_id=t.id) SELECT 1 FROM message_category_assignments a JOIN tree t ON a.category_id=t.id WHERE a.account_id=? AND a.source='manual' LIMIT 1",(before['category_id'],row['account_id'])).fetchone()
            if manual:raise ValueError('Protected manual decisions prevent retiring this root')
    collecting={r['id'] for r in plan['expected_roots'] if r['state']=='collecting'}
    for source in db.execute("SELECT payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='approved' AND json_extract(payload,'$.action')='create' AND json_extract(payload,'$.source')='tag_pipeline'",(row['account_id'],)):
        candidate=json.loads(source[0])
        if candidate.get('review_id')==plan['review_id'] and len(candidate.get('tag_path',[]))==1 and candidate['tag_path'][0] in collecting:raise ValueError('A source category already has saved approval; refresh the merge proposal')
    published={r['id'] for r in plan['expected_roots'] if r['state']=='published' and r.get('category_id')}
    if published and plan['merge_target'] not in published:raise ValueError('Merge target must retain an existing published category')


def require_validated(db,row):
    from email_agent.application.organization_contract import ScopeReviewPending
    valid=db.execute('SELECT 1 FROM tag_merge_validations WHERE proposal_id=? AND fingerprint=? AND accepted=1',(row['id'],row['fingerprint'])).fetchone()
    if structural_review_current(db,row):return
    if row['status']=='validation_pending' or not valid:raise ScopeReviewPending('Merge compatibility review is pending; saved approval will resume automatically')
    plan=json.loads(row['payload'])
    if plan.get('comparison_catalog')!=published_peers(db,row['account_id'],plan['merge_roots']):
        raise ScopeReviewPending('Category comparison is being refreshed; saved approval will resume automatically')
    if not evidence_current(db,row['account_id'],plan):raise ScopeReviewPending('Merge evidence is being refreshed; saved approval will resume automatically')
    collecting={r['id'] for r in plan.get('expected_roots',[]) if r.get('state')=='collecting' and not r.get('category_id')}
    if row['status']!='approved' and collecting:
        for source in db.execute("SELECT payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='approved' AND json_extract(payload,'$.action')='create' AND json_extract(payload,'$.source')='tag_pipeline'",(row['account_id'],)):
            candidate=json.loads(source['payload'])
            if candidate.get('review_id')==plan.get('review_id') and len(candidate.get('tag_path',[]))==1 and candidate['tag_path'][0] in collecting:
                raise ValueError('A source category already has saved approval; refresh the merge proposal')
    published={r['id'] for r in plan.get('expected_roots',[]) if r.get('state')=='published' and r.get('category_id')}
    if row['status']!='approved' and published and plan.get('merge_target') not in published:raise ValueError('Merge target must retain an existing published category; refresh the proposal')


class MergeReviewStore:
    def __init__(self,evidence):self.evidence=evidence;self.semantic=evidence.semantic
    def pending(self,account):
        from email_agent.infrastructure.database.root_consolidation_store import definition
        from email_agent.infrastructure.database.tag_store import current_evidence
        with self.semantic.connect() as db,db:
            for candidate in db.execute("SELECT * FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('suggested','deferred','approved','validation_pending') AND json_extract(payload,'$.action')='merge_roots' AND json_extract(payload,'$.review_id')=?",(account,active_rebuild(db,account))).fetchall():refresh_comparison(db,candidate)
            rows=db.execute("""SELECT p.* FROM semantic_taxonomy_proposals p
                WHERE p.account_id=? AND (p.status='validation_pending' OR p.status='approved' AND NOT EXISTS(SELECT 1 FROM tag_merge_validations v WHERE v.proposal_id=p.id AND v.fingerprint=p.fingerprint AND v.accepted=1))
                AND json_extract(p.payload,'$.action')='merge_roots'
                AND json_extract(p.payload,'$.review_id')=?
                AND NOT EXISTS(SELECT 1 FROM tag_merge_validation_attempts a WHERE a.proposal_id=p.id AND a.created_at>?-CASE WHEN a.outcome='admission' THEN 3 ELSE 60 END)
                ORDER BY (p.status='approved') DESC,(SELECT COUNT(*) FROM json_each(p.payload,'$.expected_roots') r WHERE json_extract(r.value,'$.state')='published') DESC,p.rowid LIMIT 16""",(account,active_rebuild(db,account),time.time())).fetchall()
        if not rows:return None
        roots={r['id']:r for r in self.evidence.context(account)['roots']}
        for value in rows:
            row=dict(value);row['plan']=json.loads(row['payload'])
            selected=[roots[i] for i in row['plan']['merge_roots'] if i in roots]
            if any(r.get('support',0)<3 for r in selected):continue
            valid=len(selected)==len(row['plan']['merge_roots']) and all(old['id'] in roots and definition(old)==definition(roots[old['id']]) for old in row['plan']['expected_roots'])
            with self.semantic.connect() as db,db:
                if valid and row['plan'].get('comparison_catalog')!=published_peers(db,account,row['plan']['merge_roots']):valid=False
                if valid:
                    for message,fingerprint in row['plan']['evidence_fingerprints'].items():
                        proof=current_evidence(db,account,message)
                        if not proof or proof['input_fingerprint']!=fingerprint:
                            valid=False;break
                if not valid:
                    changed=db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=? AND fingerprint=? AND status IN ('validation_pending','approved')",(row['id'],row['fingerprint'])).rowcount
                    if changed:db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'stale_merge_evidence',?)",(row['id'],json.dumps(dict(assignments_changed=0))))
                    continue
            # The second reader sees evidence/scopes, not the proposer's argument.
            row['roots']=selected
            row['existing_roots']=row['plan'].get('comparison_catalog',[])
            # Replay only an exact saved request. This recovers interrupted or
            # display-only validation failures without consuming wire capacity.
            from email_agent.application.merge_review import SYSTEM,request,validate
            from email_agent.application.semantic_mail import digest
            data,schema,ids=request(row)
            key='merge-check:'+digest([SYSTEM,row['id'],row['fingerprint'],data,schema])
            with self.semantic.connect() as db:
                cache=db.execute("SELECT a.id,r.response FROM hybrid_attempts a JOIN hybrid_responses r ON r.attempt_id=a.id WHERE a.account_id=? AND a.task_key LIKE ? AND a.status='done' AND json_extract(a.usage,'$.purpose')='merge_compatibility_review' ORDER BY a.id DESC LIMIT 1",(account,key+':model:%')).fetchone()
                count=db.execute("SELECT COUNT(*) FROM tag_merge_validation_attempts WHERE proposal_id=? AND fingerprint=? AND outcome NOT IN ('transport','admission')",(row['id'],row['fingerprint'])).fetchone()[0]
            if cache:
                try:row.update(cached_verdict=validate(cache['response'],row),cached_attempt_id=cache['id'])
                except (ValueError,TypeError,KeyError):pass
            if count>=2 and 'cached_verdict' not in row:
                # Exhausted/unbound results are inconclusive, never approval-ready.
                # Keep their history, but do not leave a permanent waiting card.
                with self.semantic.connect() as db,db:
                    changed=db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=? AND fingerprint=? AND status IN ('validation_pending','approved')",(row['id'],row['fingerprint'])).rowcount
                    if changed:db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'merge_validation_inconclusive',?)",(row['id'],json.dumps(dict(reason='No verified compatibility decision for the exact current review input within bounded attempts; preserve all categories and assignments',assignments_changed=0))))
                continue
            return row
        return None
    def reserve(self,row):
        with self.semantic.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            current=db.execute('SELECT fingerprint,status FROM semantic_taxonomy_proposals WHERE id=? AND account_id=?',(row['id'],row['account_id'])).fetchone()
            if not current or current['status'] not in ('validation_pending','approved') or current['fingerprint']!=row['fingerprint']:return False
            if db.execute('SELECT 1 FROM tag_merge_validations WHERE proposal_id=? AND fingerprint=? AND accepted=1',(row['id'],row['fingerprint'])).fetchone():return False
            if db.execute("SELECT COUNT(*) FROM tag_merge_validation_attempts WHERE proposal_id=? AND fingerprint=? AND outcome NOT IN ('transport','admission')",(row['id'],row['fingerprint'])).fetchone()[0]>=2:return False
            db.execute("INSERT INTO tag_merge_validation_attempts(proposal_id,fingerprint,created_at,outcome) VALUES(?,?,?,'reserved')",(row['id'],row['fingerprint'],time.time()));return True
    def defer_attempt(self,row,outcome):
        if outcome not in ('transport','admission'):raise ValueError('Invalid deferred merge attempt')
        with self.semantic.connect() as db,db:
            db.execute("UPDATE tag_merge_validation_attempts SET outcome=? WHERE id=(SELECT MAX(id) FROM tag_merge_validation_attempts WHERE proposal_id=? AND fingerprint=? AND outcome='reserved')",(outcome,row['id'],row['fingerprint']))
    def failure_states(self,account,since):
        with self.semantic.connect() as db:return tuple(r[0] for r in db.execute("SELECT error FROM hybrid_attempts WHERE account_id=? AND id>? AND status='failed'",(account,since)))
    def deferred(self,account):
        with self.semantic.connect() as db:
            return bool(db.execute("SELECT 1 FROM semantic_taxonomy_proposals p WHERE p.account_id=? AND json_extract(p.payload,'$.action')='merge_roots' AND json_extract(p.payload,'$.review_id')=? AND (p.status='validation_pending' OR p.status='approved' AND NOT EXISTS(SELECT 1 FROM tag_merge_validations v WHERE v.proposal_id=p.id AND v.fingerprint=p.fingerprint AND v.accepted=1)) LIMIT 1",(account,active_rebuild(db,account))).fetchone())
    def save(self,row,verdict,attempt_id):
        from email_agent.application.merge_review import REVIEW_CONTRACT
        if row['plan'].get('merge_review_contract')!=REVIEW_CONTRACT:return False
        with self.semantic.connect() as db,db:
            db.execute('BEGIN IMMEDIATE')
            current=db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE id=? AND account_id=?',(row['id'],row['account_id'])).fetchone()
            if not current or current['fingerprint']!=row['fingerprint'] or current['status'] not in ('validation_pending','approved') or active_rebuild(db,row['account_id'])!=row['plan']['review_id']:return False
            if row['plan'].get('comparison_catalog')!=published_peers(db,row['account_id'],row['plan']['merge_roots']):return False
            if not evidence_current(db,row['account_id'],row['plan']):return False
            for before in row['roots']:
                now=db.execute('SELECT * FROM tag_concepts WHERE account_id=? AND id=?',(row['account_id'],before['id'])).fetchone()
                if not now or any(now[k]!=before.get(k) for k in ('name','scope','state','category_id')):return False
            # An approval may be saved before publication obtains its DB locks.
            # Never replace that independently authorized creation.
            for source in db.execute("SELECT payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status='approved' AND json_extract(payload,'$.action')='create' AND json_extract(payload,'$.source')='tag_pipeline'",(row['account_id'],)):
                plan=json.loads(source['payload'])
                if plan.get('review_id')==row['plan']['review_id'] and len(plan.get('tag_path',[]))==1 and any(r['id']==plan['tag_path'][0] and r['state']=='collecting' for r in row['roots']):return False
            # Validate every fingerprint captured by the preview, not just cited examples.
            from email_agent.infrastructure.database.tag_store import current_evidence
            for message,fingerprint in row['plan']['evidence_fingerprints'].items():
                proof=current_evidence(db,row['account_id'],message)
                if not proof or proof['input_fingerprint']!=fingerprint:return False
            db.execute('INSERT OR REPLACE INTO tag_merge_validations VALUES(?,?,?,?,?,?)',(row['id'],row['fingerprint'],int(verdict['compatible']),verdict['reason'],attempt_id,time.time()))
            status=('approved' if current['status']=='approved' else 'suggested') if verdict['compatible'] else 'superseded'
            replaced=[]
            if verdict['compatible']:
                for other in db.execute("SELECT id,status,payload FROM semantic_taxonomy_proposals WHERE account_id=? AND id!=? AND status IN ('validation_pending','suggested','approved') AND json_extract(payload,'$.action')='merge_roots'",(row['account_id'],row['id'])):
                    plan=json.loads(other['payload'])
                    if plan.get('review_id')==row['plan']['review_id'] and set(plan['merge_roots'])&set(row['plan']['merge_roots']):
                        if other['status']!='approved' and set(plan['merge_roots'])<set(row['plan']['merge_roots']):
                            replaced.append(other['id']);continue
                        status='superseded'
                        break  # One structural choice per root may await the user.
            if status in ('suggested','approved'):
                for old_id in replaced:
                    db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=? AND status IN ('suggested','validation_pending')",(old_id,))
                    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'merge_proposal_refined',?)",(old_id,json.dumps(dict(replaced_by=row['id'],assignments_changed=0))))
            db.execute('UPDATE semantic_taxonomy_proposals SET status=? WHERE id=?',(status,row['id']))
            db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,after_json) VALUES(?,'ai_merge_compatibility',?)",(row['id'],json.dumps(dict(verdict,attempt_id=attempt_id,review_contract=REVIEW_CONTRACT,assignments_changed=0))))
            return True
