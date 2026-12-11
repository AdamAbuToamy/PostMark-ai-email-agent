"""Read-only coverage of historical mail identity and immutable audit records.

Current-value projections are superseded by an independently verified recovery
baseline. Missing historical audit rows block retirement unless explicitly
preserved in a verified supplemental ledger. No production writes occur here.
"""
import json,gzip,hashlib,base64,os
from pathlib import Path
from contextlib import closing
import sqlite3
def quoted(s):return '"'+s.replace('"','""')+'"'
def compare_snapshot(path,baseline):
    path=Path(path).resolve();baseline=Path(baseline).resolve()
    result=dict(path=str(path),verified=False,checks=[],blockers=[])
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("PRAGMA temp_store=FILE")
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if not tables:result["blockers"].append("Empty/unknown database");return result
        # Table identity determines the authoritative baseline, not the filename.
        if "messages" in tables:base="email_agent.db"
        elif "categories" in tables:base="categories.db"
        elif "daily_usage" in tables:base="ai_usage.db"
        elif path.name in {"worker_state.db","historical_sync.db","analysis_cache.db","ai_usage.db"}:base=path.name
        else:result["blockers"].append("Unknown database purpose");return result
        db.execute("ATTACH DATABASE ? AS baseline",((baseline/base).as_uri()+"?mode=ro",))
        current={r[0] for r in db.execute("SELECT name FROM baseline.sqlite_master WHERE type='table'")}
        # Immutable identity coverage for stored mail, and exact historical audit
        # coverage. Older current-value projections are superseded by baseline.
        for table in sorted(tables):
            protected=any(word in table.lower() for word in ("audit","history","feedback","decision")) or table in {"messages","categories","organization_rebuild_before"}
            if not protected:continue
            if table not in current:
                count=db.execute("SELECT COUNT(*) FROM "+quoted(table)).fetchone()[0]
                if count:result["blockers"].append(table+": missing baseline table")
                continue
            old_fields=db.execute("PRAGMA main.table_info("+quoted(table)+")").fetchall()
            new_fields=db.execute("PRAGMA baseline.table_info("+quoted(table)+")").fetchall()
            old_names=[r[1] for r in old_fields];new_names={r[1] for r in new_fields}
            if table=="messages":cols=["account_id","message_id"]
            elif table=="categories":cols=["id"]
            elif table in {"history_progress","history_observations","organization_rebuild_before"}:
                cols=[r[1] for r in old_fields if r[5]]
            else:cols=old_names
            if not cols or not set(cols)<=new_names:
                result["blockers"].append(table+": incompatible protected schema");continue
            fields=",".join(map(quoted,cols))
            keys=[r[1] for r in old_fields if r[5] and r[1] in cols]
            if keys:
                join=" AND ".join("old."+quoted(k)+"=current."+quoted(k) for k in keys)
                differs=" OR ".join("old."+quoted(k)+" IS NOT current."+quoted(k) for k in cols)
                missing=db.execute("SELECT COUNT(*) FROM main."+quoted(table)+" old LEFT JOIN baseline."+quoted(table)+" current ON "+join+" WHERE current."+quoted(keys[0])+" IS NULL OR "+differs).fetchone()[0]
            else:
                missing=db.execute("SELECT COUNT(*) FROM (SELECT "+fields+" FROM main."+quoted(table)+" EXCEPT SELECT "+fields+" FROM baseline."+quoted(table)+")").fetchone()[0]
            result["checks"].append(dict(table=table,missing=missing,columns=cols))
            if missing:result["blockers"].append(table+": "+str(missing)+" historical rows not in baseline")
        result["verified"]=not result["blockers"] and bool(result["checks"])
        result["authoritative_baseline"]=base
    return result

def preserve_historical_delta(path,baseline,result,destination):
    """Preserve exact uncovered audit rows; unknown schemas/mail never qualify."""
    bad=[c for c in result.get("checks",[]) if c["missing"]]
    if not bad or any(c["table"] in {"messages","categories"} for c in bad):return None
    if len(bad)!=len(result.get("blockers",[])):return None
    destination=Path(destination)
    destination.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
    partial=Path(str(destination)+".partial")
    digest=hashlib.sha256();count=0
    with closing(sqlite3.connect(Path(path).as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("PRAGMA temp_store=FILE")
        db.execute("ATTACH DATABASE ? AS baseline",((Path(baseline)/result["authoritative_baseline"]).as_uri()+"?mode=ro",))
        with partial.open("xb") as raw:
            os.chmod(partial,0o600)
            with gzip.GzipFile(fileobj=raw,mode="wb",mtime=0) as f:
                for check in bad:
                    table=check["table"];columns=check["columns"]
                    fields=",".join(map(quoted,columns))
                    schema=db.execute("SELECT sql FROM sqlite_master WHERE name=?",(table,)).fetchone()[0]
                    query="SELECT "+fields+" FROM main."+quoted(table)+" EXCEPT SELECT "+fields+" FROM baseline."+quoted(table)
                    for row in db.execute(query):
                        values=[{"blob_base64":base64.b64encode(v).decode()} if isinstance(v,bytes) else v for v in row]
                        line=(json.dumps(dict(table=table,schema=schema,columns=columns,values=values),ensure_ascii=False,separators=(",",":"))+"\n").encode()
                        f.write(line);digest.update(line);count+=1
            raw.flush();os.fsync(raw.fileno())
    if count!=sum(c["missing"] for c in bad):raise ValueError("History changed during preservation")
    verified=hashlib.sha256()
    with gzip.open(partial,"rb") as f:
        for line in f:
            json.loads(line);verified.update(line)
    if verified.digest()!=digest.digest():raise ValueError("Supplement verification failed")
    os.link(partial,destination);partial.unlink()
    return dict(path=str(destination),rows=count,sha256=digest.hexdigest(),verified=True)
