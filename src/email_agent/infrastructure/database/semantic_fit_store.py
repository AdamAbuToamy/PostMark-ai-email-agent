"""Durable semantic scope audits; no label rules or inference."""
import json
from email_agent.application.semantic_fit import contract,scope_contract,scope_hash,usable_scope,scope_audit_current
from email_agent.application.semantic_organizer import row_fingerprint

class SemanticFitStore:
    def initialize_semantic_fit(self):
        with self.connect() as db,db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS semantic_verifier_rejections(account_id TEXT,request_key TEXT,provider TEXT,model TEXT,reason TEXT,PRIMARY KEY(account_id,request_key,provider,model));
              CREATE TABLE IF NOT EXISTS semantic_fit_policy(account_id TEXT PRIMARY KEY,enabled INTEGER NOT NULL,contract TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS semantic_scope_audits(account_id TEXT,scope_hash TEXT,payload TEXT NOT NULL,PRIMARY KEY(account_id,scope_hash));
              CREATE TABLE IF NOT EXISTS semantic_scope_audit_history(id INTEGER PRIMARY KEY,account_id TEXT,scope_hash TEXT,payload TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            """)
    def fit_required(self,account):
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_fit_policy'").fetchone():return False
            row=db.execute("SELECT enabled FROM semantic_fit_policy WHERE account_id=?",(account,)).fetchone()
            return bool(row and row[0])
    def enable_semantic_fit(self,account):
        self.initialize_semantic_fit()
        with self.connect() as db,db:
            db.execute("INSERT INTO semantic_fit_policy VALUES(?,1,?) ON CONFLICT(account_id) DO UPDATE SET enabled=1,contract=excluded.contract",(account,contract()))
    def scope_audit(self,account,key):
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_scope_audits'").fetchone():return None
            row=db.execute("SELECT payload FROM semantic_scope_audits WHERE account_id=? AND scope_hash=?",(account,key)).fetchone()
            try:
                value=json.loads(row[0]) if row else None
                return value if isinstance(value,dict) else None
            except (ValueError,TypeError):return None
    def save_scope_audit(self,account,node,result):
        self.initialize_semantic_fit()
        with self.connect() as db,db:
            data=json.dumps(result)
            db.execute("INSERT INTO semantic_scope_audits VALUES(?,?,?) ON CONFLICT(account_id,scope_hash) DO UPDATE SET payload=excluded.payload",(account,scope_hash(node),data))
            db.execute("INSERT INTO semantic_scope_audit_history(account_id,scope_hash,payload) VALUES(?,?,?)",(account,scope_hash(node),data))
    def eligible_scopes(self,account,catalog):
        if not self.fit_required(account):return catalog
        keys={c["id"]:scope_hash(c) for c in catalog if c["id"]!="other"}
        nodes={c["id"]:c for c in catalog}
        with self.connect() as db:
            saved={}
            for key,payload in db.execute("SELECT scope_hash,payload FROM semantic_scope_audits WHERE account_id=?",(account,)):
                try:
                    value=json.loads(payload)
                    if isinstance(value,dict):saved[key]=value
                except (ValueError,TypeError):pass
        from email_agent.domain.navigation import ancestry
        valid={id for id,key in keys.items() if scope_audit_current(saved.get(key,{}),nodes[id],ancestry(id,catalog)[:-1]) and usable_scope(saved[key],nodes[id]) and saved[key].get("qualified") is True}
        from email_agent.domain.navigation import ancestry
        return [c for c in catalog if c["id"]=="other" or
                (path:=ancestry(c["id"],catalog)) and all(n["id"] in valid for n in path)]
    def rejected_scope_context(self,account):
        raw=self.model_catalog(account,include_observed=False,include_ineligible=True)
        valid={c["id"] for c in self.eligible_scopes(account,raw)}
        result=[]
        for node in raw:
            if node["id"] in valid:continue
            audit=self.scope_audit(account,scope_hash(node)) or {}
            reviewed=scope_audit_current(audit,node) and audit.get("qualified") is True
            result.append(dict(id=node["id"],name=node["name"],purpose=node.get("purpose",""),
                reason=audit.get("reason") if reviewed else "Scope has not passed the current independently qualified coherence review"))
        return result
    def frame_fit_verified(self,row,frame):
        if not self.fit_required(row["account_id"]):return True
        catalog=self.model_catalog(row["account_id"],include_observed=False)
        node=next((c for c in catalog if c["id"]==frame.get("suggested_category_id")),None)
        from email_agent.domain.navigation import ancestry
        attrs=frame.get("attributes") or {}
        selected=attrs.get("section_id") or (node["id"] if node else None)
        path=ancestry(selected,catalog) if selected else []
        if selected and not path:return False
        if not path:
            if frame.get("suggested_category_id") not in (None,"other"):return False
            path=[dict(kind="root",name=attrs.get("category_name",""),purpose=attrs.get("category_scope",""))]
        proofs=[frame.get("semantic_fit"),frame.get("section_fit"),*(frame.get("navigation_fits") or {}).values()]
        for index,node in enumerate(path):
            audit=self.scope_audit(row["account_id"],scope_hash(node)) or {}
            if not (scope_audit_current(audit,node,path[:index]) and audit.get("qualified") is True and usable_scope(audit,node)
                    and any(self.fit_proof_valid(proof,row,node) for proof in proofs)):
                return False
        return True
    @staticmethod
    def fit_proof_valid(proof,row,node):
        return bool(isinstance(proof,dict) and proof.get("contract")==contract() and proof.get("verdict")=="fit"
            and proof.get("scope_hash")==scope_hash(node) and proof.get("input_fingerprint")==row_fingerprint(row))

    def revalidate_semantic_fit(self,account):
        """One reversible policy migration, never a taxonomy assignment rule."""
        from email_agent.domain.message_category import MessageCategoryAssignment
        from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
        import time
        self.initialize_semantic_fit()
        with self.connect() as db,db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS semantic_fit_migrations(account_id TEXT,contract TEXT,changed INTEGER NOT NULL,PRIMARY KEY(account_id,contract))")
            if db.execute("SELECT 1 FROM semantic_fit_migrations WHERE account_id=? AND contract=?",(account,contract())).fetchone():
                return dict(changed=0,already_applied=True)
            if db.execute("SELECT 1 FROM hybrid_attempts WHERE account_id=? AND status='running' AND lease_until>?",(account,time.time())).fetchone():
                raise ValueError("Finish active inference before semantic revalidation")
            rows=db.execute("""SELECT f.*,a.source assignment_source FROM semantic_frames f
                JOIN message_category_assignments a USING(account_id,message_id)
                JOIN messages m USING(account_id,message_id)
                WHERE NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value IN ('TRASH','SPAM')) AND f.account_id=? AND a.source!='manual'
                AND json_extract(f.payload,'$.understood')=1
                AND COALESCE(json_extract(f.payload,'$.semantic_fit.contract'),'')!=?""",(account,contract())).fetchall()
            db.execute("""CREATE TABLE IF NOT EXISTS semantic_fit_revalidation_before(
                account_id TEXT,contract TEXT,message_id TEXT,assignment TEXT NOT NULL,frame TEXT NOT NULL,task TEXT,
                PRIMARY KEY(account_id,contract,message_id))""")
            changed=[]
            for row in rows:
                old=row["payload"];frame=json.loads(old);message=row["message_id"]
                before=db.execute("SELECT * FROM message_category_assignments WHERE account_id=? AND message_id=?",(account,message)).fetchone()
                task=db.execute("SELECT * FROM hybrid_tasks WHERE account_id=? AND message_id=?",(account,message)).fetchone()
                db.execute("INSERT INTO semantic_fit_revalidation_before VALUES(?,?,?,?,?,?)",(account,contract(),message,json.dumps(dict(before)),old,json.dumps(dict(task)) if task else None))
                frame.update(understood=False,suggested_category_id=None,analysis_reason="semantic_fit_revalidation_required",
                    quality_feedback="Previous placement has no current independent semantic-fit proof. Read the complete message and compare coherent account-local scopes again; no old target is presumed correct.")
                frame.pop("semantic_fit",None);frame.pop("section_fit",None);frame.pop("proposed_primary_missing",None)
                frame["attributes"]={k:v for k,v in (frame.get("attributes") or {}).items() if k not in ("category_name","category_scope","section_id","section_name","category_domain","category_kind")}
                new=json.dumps(frame)
                db.execute("INSERT INTO semantic_frame_history(account_id,message_id,before_json,after_json) VALUES(?,?,?,?)",(account,message,old,new))
                db.execute("UPDATE semantic_frames SET payload=? WHERE account_id=? AND message_id=?",(new,account,message))
                SQLiteMessageCategoryRepository._put_in_transaction(db,MessageCategoryAssignment(account,message,"other","automatic","needs_review","Independent semantic-fit revalidation required","semantic-fit:"+contract()))
                db.execute("UPDATE hybrid_tasks SET status='waiting_cloud',reason='Independent semantic revalidation',due=0,lease=0,attempts=0 WHERE account_id=? AND message_id=?",(account,message))
                changed.append(message)
            for proposal in db.execute("SELECT id,payload FROM semantic_taxonomy_proposals WHERE account_id=? AND status IN ('suggested','approved','deferred','needs_review')",(account,)).fetchall():
                if any(a["message_id"] in changed for a in json.loads(proposal["payload"]).get("assignments",[])):
                    db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=?",(proposal["id"],))
                    db.execute("INSERT INTO semantic_taxonomy_audit(proposal_id,action,before_json,after_json) VALUES(?,'semantic_fit_revalidation',?,?)",(proposal["id"],proposal["payload"],json.dumps(dict(contract=contract()))))
            db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'semantic_fit_revalidation',?)",(account,json.dumps(dict(contract=contract(),messages=changed,gmail_changes=0))))
            db.execute("INSERT INTO semantic_fit_migrations VALUES(?,?,?)",(account,contract(),len(changed)))
            return dict(changed=len(changed),already_applied=False)

    def verification_rejections(self,account,key):
        with self.connect() as db:
            return [(r[0],r[1]) for r in db.execute("SELECT provider,model FROM semantic_verifier_rejections WHERE account_id=? AND request_key=?",(account,key))]
    def reject_verifier(self,account,key,model,reason):
        with self.connect() as db,db:
            db.execute("INSERT OR REPLACE INTO semantic_verifier_rejections VALUES(?,?,?,?,?)",(account,key,model.provider,model.model,reason[:240]))



    def scope_context(self,account,limit=12):
        """Raw inbox headers across its timeline, never past AI interpretations."""
        import time
        if account not in ("personal","university"):raise ValueError("Unknown account")
        cache=getattr(self,"_scope_context_cache",{})
        saved=cache.get(account)
        if saved and time.monotonic()-saved[0]<30:return saved[1][:limit]
        with self.connect() as db:
            rows=db.execute("""WITH ordered AS (
                SELECT message_id,subject,ROW_NUMBER() OVER(ORDER BY internal_date_ms DESC,message_id) position,
                    COUNT(*) OVER() total FROM messages WHERE account_id=?
                AND NOT EXISTS(SELECT 1 FROM json_each(label_ids) WHERE value IN ('TRASH','SPAM')))
                SELECT message_id,subject FROM ordered
                WHERE (position-1)%MAX(1,CAST(total/12 AS INTEGER))=0 ORDER BY position LIMIT 12""",(account,)).fetchall()
        result=[dict(r) for r in rows]
        cache[account]=(time.monotonic(),result);self._scope_context_cache=cache
        return result[:limit]
