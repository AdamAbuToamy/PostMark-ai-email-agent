"""Read-only, account-bound quality inventory and bounded decision traces."""
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import closing


class SQLiteDecisionObservatory:
    def __init__(self, path):
        self.path = path

    @staticmethod
    def account(account):
        if account not in ("personal","university"): raise ValueError("Unknown account")

    def connect(self):
        return sqlite3.connect(f"file:{self.path}?mode=ro",uri=True,timeout=10)

    def audit(self, account):
        self.account(account)
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            total=db.execute("SELECT COUNT(*) FROM messages WHERE account_id=?",(account,)).fetchone()[0]
            assigned=db.execute("SELECT category_id,status,COUNT(*) FROM message_category_assignments WHERE account_id=? GROUP BY category_id,status",(account,)).fetchall()
            frames=db.execute("""SELECT source,json_extract(payload,'$.model'),
                COUNT(*),SUM(COALESCE(json_extract(payload,'$.quality_verified'),0)=1),
                SUM(json_extract(payload,'$.analysis_reason') IS NOT NULL),
                SUM(json_extract(payload,'$.review_required')=1),
                SUM(json_extract(payload,'$.quality_feedback') IS NOT NULL)
                FROM semantic_frames WHERE account_id=? GROUP BY source,json_extract(payload,'$.model')""",(account,)).fetchall()
            labels=db.execute("""SELECT a.category_id,json_extract(f.payload,'$.attributes.section_name'),COUNT(*)
                FROM semantic_frames f JOIN message_category_assignments a USING(account_id,message_id)
                WHERE f.account_id=? AND json_extract(f.payload,'$.attributes.section_name') IS NOT NULL
                GROUP BY a.category_id,json_extract(f.payload,'$.attributes.section_name')""",(account,)).fetchall()
            coverage=db.execute("SELECT status,COUNT(*) FROM message_content_state WHERE account_id=? GROUP BY status",(account,)).fetchall()
        equivalent=defaultdict(list)
        for category,label,count in labels:
            if not isinstance(label,str):continue
            normalized=" ".join(unicodedata.normalize("NFKC",label).casefold().split())
            equivalent[(category,normalized)].append(dict(name=label,count=count))
        duplicates=[dict(category_id=category,variants=rows) for (category,_),rows in equivalent.items() if len(rows)>1]
        return dict(account=account,total_messages=total,assignment_population=sum(r[2] for r in assigned),
            classified_records=sum(n for c,s,n in assigned if c!="other" and s=="classified"),
            assignments=[dict(category_id=c,status=s,count=n) for c,s,n in assigned],
            content_coverage=dict(coverage),
            models=[dict(provider=r[0],model=r[1],frames=r[2],quality_verified=r[3],unresolved=r[4],needs_review=r[5],contradiction_feedback=r[6]) for r in frames],
            internal_labels=len(labels),equivalent_label_indicators=duplicates,
            interpretation="Full saved population, not ground truth. Indicators do not classify or merge messages.",
            production_accuracy="not measured without independently reviewed labels")

    def trace(self, account, message_id):
        self.account(account)
        with closing(self.connect()) as db:
            db.row_factory=sqlite3.Row
            if not db.execute("SELECT 1 FROM messages WHERE account_id=? AND message_id=?",(account,message_id)).fetchone():raise LookupError("Message not found in this account")
            assignment=db.execute("SELECT category_id,status,source,reason FROM message_category_assignments WHERE account_id=? AND message_id=?",(account,message_id)).fetchone()
            frame=db.execute("SELECT payload,input_fingerprint FROM semantic_frames WHERE account_id=? AND message_id=?",(account,message_id)).fetchone()
            attempts=db.execute("""SELECT a.id,a.provider,a.model,a.status,a.error,a.seconds,a.usage,a.input_bound,a.output_bound,a.created_at
                FROM hybrid_attempts a JOIN hybrid_attempt_messages m ON m.attempt_id=a.id
                WHERE m.account_id=? AND m.message_id=? AND a.account_id=?
                ORDER BY a.id DESC LIMIT 20""",(account,message_id,account)).fetchall()
            # Bounded history: old records may lack route/verification detail.
            events=db.execute("""SELECT event,detail FROM hybrid_events WHERE account_id=?
                AND event IN ('routing_selected','organization_verified','inference_finished')
                ORDER BY id DESC LIMIT 5000""",(account,)).fetchall()
        routes={};verified={};costs={}
        for event in events:
            try:detail=json.loads(event["detail"])
            except (ValueError,TypeError):continue
            if not isinstance(detail,dict):continue
            if event["event"]=="inference_finished":
                cost=detail.get("cost_usd")
                if cost is None or type(cost) in (int,float):costs.setdefault(detail.get("attempt_id"),cost)
                continue
            if event["event"]=="organization_verified" and detail.get("message_id") not in (None,message_id):continue
            target=routes if event["event"]=="routing_selected" else verified
            target.setdefault(detail.get("attempt_id"),detail)
        history=[]
        for row in attempts:
            try:usage=json.loads(row["usage"] or "{}")
            except (ValueError,TypeError):usage={}
            if not isinstance(usage,dict):usage={}
            route=routes.get(row["id"],{});validation=verified.get(row["id"],{})
            # Only explicit static fields; never return raw model response or prompt/body.
            safe_route={k:route.get(k) for k in ("task_role","quality_basis","latency_basis","prompt_digest","context_digest","schema_digest","languages","input_bound","reason")}
            safe_route["candidates"]=[{k:r.get(k) for k in ("provider","model","reason")} for r in (route.get("candidates") if isinstance(route.get("candidates"),list) else [])[:30] if isinstance(r,dict)]
            safe_usage={k:usage[k] for k in ("prompt_tokens","output_tokens","input_tokens","cached_tokens") if type(usage.get(k)) is int and usage[k]>=0}
            for key in ("prompt_digest","context_digest","schema_digest"):
                if isinstance(usage.get(key),str) and re.fullmatch(r"[a-f0-9]{64}",usage[key]):safe_usage[key]=usage[key]
            if usage.get("task_role") in ("primary","review","document","workflow","taxonomy","section_proposal"):safe_usage["task_role"]=usage["task_role"]
            components=usage.get("input_components_bytes")
            if isinstance(components,dict):safe_usage["input_components_bytes"]={k:v for k,v in components.items() if k in ("system","current_body","quoted_history","metadata","catalog","schema","tool_planning","decision_context","internal_groups","rejections") and type(v) is int and v>=0}
            candidate=usage.get("trace_id") or route.get("trace_id")
            trace_id=candidate if isinstance(candidate,str) and re.fullmatch(r"decision-[a-f0-9]{24}",candidate) else "legacy-"+hashlib.sha256((account+":"+str(row["id"])).encode()).hexdigest()[:24]
            history.append(dict(trace_id=trace_id,attempt_id=row["id"],provider=row["provider"],model=row["model"],status=row["status"],cost_usd=costs.get(row["id"]),error_code=row["error"],seconds=row["seconds"],input_bound=row["input_bound"],output_bound=row["output_bound"],route=safe_route,usage=safe_usage,validation={**{k:validation.get(k) for k in ("verified","validation_issues","timings","category_changes")},"scope":"message" if validation.get("message_id")==message_id else "group" if validation else "unknown"},historical_detail_complete=bool(route and validation)))
        semantic={}
        if frame:
            try:semantic=json.loads(frame["payload"])
            except (ValueError,TypeError):pass
        if not isinstance(semantic,dict):semantic={}
        return dict(account=account,message_id=message_id,current_assignment=dict(assignment) if assignment else None,
            current_reasoning={k:semantic.get(k) for k in ("primary_intent","confidence","analysis_reason","review_required","source","model","review_decision_version","quality_verified","section_review_required","section_decision_basis")},input_fingerprint=frame["input_fingerprint"] if frame else None,
            attempts=history,history_limit=20,event_scan_limit=5000,
            coverage_note="Historical records may be incomplete; missing trace detail is not reconstructed as fact.")
