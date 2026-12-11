"""Input-scoped guards for unreadable content and semantic model retries."""
import time
from email_agent.application.semantic_mail import digest
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application.message_text import CURRENT_BODY_VERSION

INPUT_POLICY=CURRENT_BODY_VERSION


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS tag_input_holds(account_id TEXT,message_id TEXT,input_fingerprint TEXT,content_digest TEXT,subject TEXT,sender TEXT,headers_json TEXT,review_id TEXT,policy TEXT,reason TEXT,created_at REAL,PRIMARY KEY(account_id,message_id));
    CREATE TABLE IF NOT EXISTS tag_model_rejections(account_id TEXT,message_id TEXT,input_fingerprint TEXT,policy TEXT,provider TEXT,model TEXT,model_fingerprint TEXT,credential_revision INTEGER,failures INTEGER NOT NULL,reason TEXT,until REAL NOT NULL,PRIMARY KEY(account_id,message_id,input_fingerprint,policy,provider,model,model_fingerprint,credential_revision));
    """)
    db.execute("INSERT OR IGNORE INTO tag_pipeline_versions VALUES(5)")
    db.commit()


def policy_key():
    from email_agent.application.tag_analysis import VERSION,SYSTEM,SCHEMA,WIRE_CONTRACT_VERSION
    return digest([VERSION,SYSTEM,SCHEMA,INPUT_POLICY,WIRE_CONTRACT_VERSION])


def hold(store,account,row):
    with store.semantic.connect() as db,db:
        db.execute("BEGIN IMMEDIATE")
        current=store.semantic.message_row(account,row['message_id'])
        if not current or current['decision']['source']=='manual' or row_fingerprint(current)!=row_fingerprint(row) or current.get('rebuild_id')!=row.get('rebuild_id'):return False
        headers=db.execute('SELECT headers FROM message_list_headers WHERE account_id=? AND message_id=?',(account,row['message_id'])).fetchone()
        values=(account,row['message_id'],row_fingerprint(row),row.get('content_digest'),row['subject'],row['sender'],headers[0] if headers and headers[0] else '{}',row.get('rebuild_id'),INPUT_POLICY,'no_current_body_evidence',time.time())
        db.execute('INSERT OR REPLACE INTO tag_input_holds VALUES(?,?,?,?,?,?,?,?,?,?,?)',values)
        db.execute("UPDATE hybrid_tasks SET status='blocked',reason='Tag pipeline: no readable current-body evidence; needs review',due=0,lease=0 WHERE account_id=? AND message_id=?",(account,row['message_id']))
    return True


def state(store,account,rows):
    policy=policy_key();result={}
    with store.semantic.connect() as db:
        for row in rows:
            saved=[dict(r) for r in db.execute("""SELECT r.* FROM tag_model_rejections r JOIN hybrid_models m USING(provider,model)
                LEFT JOIN hybrid_credential_revisions c USING(provider)
                WHERE r.account_id=? AND r.message_id=? AND r.input_fingerprint=? AND r.policy=?
                AND r.model_fingerprint=COALESCE(json_extract(m.payload,'$.fingerprint'),'') AND r.credential_revision=COALESCE(c.revision,0)
                ORDER BY r.until DESC""",(account,row['message_id'],row_fingerprint(row),policy))]
            result[row['message_id']]=dict(excluded=[(r['provider'],r['model']) for r in saved if r['until']>time.time()],reason=saved[0]['reason'] if saved else None,failures=max((r['failures'] for r in saved),default=0),retry_at=min((r['until'] for r in saved if r['until']>time.time()),default=0))
    return result


def reject(store,account,row,model,reason):
    policy=policy_key();revision=store.work.credential_revision(model.provider)
    key=(account,row['message_id'],row_fingerprint(row),policy,model.provider,model.model,model.fingerprint,revision)
    with store.semantic.connect() as db,db:
        old=db.execute('SELECT failures FROM tag_model_rejections WHERE account_id=? AND message_id=? AND input_fingerprint=? AND policy=? AND provider=? AND model=? AND model_fingerprint=? AND credential_revision=?',key).fetchone()
        failures=(old[0] if old else 0)+1
        until=time.time()+min(900,60*2**min(4,failures-1))
        db.execute('INSERT OR REPLACE INTO tag_model_rejections VALUES(?,?,?,?,?,?,?,?,?,?,?)',(*key,failures,reason,until))
    return until


def current_hold_sql(db):
    """Correlated predicate against messages m; expired input holds have no effect."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='tag_input_holds'").fetchone():return '0'
    review="(SELECT id FROM organization_rebuilds WHERE account_id=m.account_id AND status='active')" if db.execute("SELECT 1 FROM sqlite_master WHERE name='organization_rebuilds'").fetchone() else 'NULL'
    policy=INPUT_POLICY.replace("'", "''")
    return f"""EXISTS(SELECT 1 FROM tag_input_holds ih
        JOIN message_content_state hc ON hc.account_id=ih.account_id AND hc.message_id=ih.message_id
        JOIN message_category_assignments ha ON ha.account_id=ih.account_id AND ha.message_id=ih.message_id AND ha.source!='manual'
        LEFT JOIN message_list_headers hh ON hh.account_id=ih.account_id AND hh.message_id=ih.message_id
        WHERE ih.account_id=m.account_id AND ih.message_id=m.message_id
        AND ih.policy='{policy}' AND hc.status='complete' AND ih.content_digest IS hc.digest
        AND ih.subject IS m.subject AND ih.sender IS m.sender AND ih.headers_json IS COALESCE(hh.headers,'{{}}')
        AND ih.review_id IS {review})"""
