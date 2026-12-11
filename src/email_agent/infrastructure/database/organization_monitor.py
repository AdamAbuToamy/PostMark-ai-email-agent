"""Privacy-safe projections of committed assignment and publication journals."""
import json
import time
from contextlib import closing
import sqlite3


def initialize_monitor(db):
    db.execute('CREATE TABLE IF NOT EXISTS organization_monitor_schema(version INTEGER PRIMARY KEY)')
    db.execute('INSERT OR IGNORE INTO organization_monitor_schema VALUES(1)')
    db.execute('CREATE TABLE IF NOT EXISTS organization_sessions(id TEXT PRIMARY KEY,started_at REAL NOT NULL,ended_at REAL,start_audit_id INTEGER NOT NULL DEFAULT 0)')
    db.execute('CREATE TABLE IF NOT EXISTS organization_attempt_origins(attempt_id INTEGER,message_id TEXT,category_id TEXT,PRIMARY KEY(attempt_id,message_id))')
    db.execute('CREATE TABLE IF NOT EXISTS organization_observations(id INTEGER PRIMARY KEY,account_id TEXT NOT NULL,identity TEXT NOT NULL,stage TEXT NOT NULL,reason TEXT NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(account_id,identity,stage,reason))')
    db.execute('CREATE TABLE IF NOT EXISTS organization_group_state(account_id TEXT,provider TEXT,state TEXT,checked_at REAL,PRIMARY KEY(account_id,provider))')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='classification_audit'").fetchone():db.execute("CREATE INDEX IF NOT EXISTS classification_transition_window ON classification_audit(account_id,created_at) WHERE json_extract(before_json,'$.category_id') IS NOT json_extract(after_json,'$.category_id')")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='classification_audit'").fetchone():db.execute('CREATE INDEX IF NOT EXISTS classification_message_events ON classification_audit(account_id,message_id,id)')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='classification_audit'").fetchone():db.execute("CREATE INDEX IF NOT EXISTS classification_verified_exit_window ON classification_audit(account_id,created_at,message_id) WHERE json_extract(before_json,'$.category_id')='other' AND json_extract(after_json,'$.category_id')!='other' AND json_extract(after_json,'$.source')='automatic'")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='hybrid_events'").fetchone():db.execute("CREATE INDEX IF NOT EXISTS hybrid_verified_message_window ON hybrid_events(account_id,json_extract(detail,'$.message_id'),created_at) WHERE event='organization_verified' AND json_extract(detail,'$.verified')=1")
    db.execute('CREATE INDEX IF NOT EXISTS organization_observation_window ON organization_observations(account_id,id)')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='hybrid_events'").fetchone():db.execute("CREATE INDEX IF NOT EXISTS hybrid_organization_event_window ON hybrid_events(account_id,created_at) WHERE event='organization_verified'")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_taxonomy_audit'").fetchone():db.execute('CREATE INDEX IF NOT EXISTS taxonomy_audit_proposal ON semantic_taxonomy_audit(proposal_id,id)')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_taxonomy_audit'").fetchone():db.execute("CREATE INDEX IF NOT EXISTS taxonomy_publication_summary ON semantic_taxonomy_audit(proposal_id,id,created_at,json_extract(after_json,'$.plan.operations'),json_extract(after_json,'$.taxonomy_mode')) WHERE action='applied'")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='local_autonomous_changes'").fetchone():db.execute('CREATE INDEX IF NOT EXISTS local_autonomous_proposal_lookup ON local_autonomous_changes(proposal_id,account_id)')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_taxonomy_proposals'").fetchone():db.execute('CREATE INDEX IF NOT EXISTS semantic_proposal_monitor_lookup ON semantic_taxonomy_proposals(account_id,id,status)')


class OrganizationMonitor:
    def __init__(self,path,categories):self.path,self.categories=path,categories

    def snapshot(self,account,now=None):
        now=time.time() if now is None else now
        with closing(sqlite3.connect(self.path,timeout=3)) as db:
            db.row_factory=sqlite3.Row
            db.execute('ATTACH DATABASE ? AS taxonomy',(str(self.categories),));db.execute('BEGIN')
            total=db.execute("SELECT COUNT(*) FROM message_category_assignments WHERE account_id=? AND category_id='other'",(account,)).fetchone()[0]
            session=db.execute('SELECT * FROM organization_sessions ORDER BY started_at DESC LIMIT 1').fetchone()
            start=session['started_at'] if session else None
            rows=db.execute("""SELECT id,created_at,CAST(strftime('%s',created_at) AS REAL) at,
              json_extract(before_json,'$.category_id') before_category,json_extract(after_json,'$.category_id') after_category,
              json_extract(after_json,'$.source') source FROM classification_audit WHERE account_id=? AND created_at>=datetime(?,'unixepoch')
              AND json_extract(before_json,'$.category_id') IS NOT json_extract(after_json,'$.category_id') ORDER BY id""",(account,now-86400)).fetchall()
            exits=[r for r in rows if r['before_category']=='other' and r['after_category']!='other']
            entries=[r for r in rows if r['after_category']=='other']
            windows={name:dict(exits=sum(r['at']>=now-seconds for r in exits),entries=sum(r['at']>=now-seconds for r in entries)) for name,seconds in [('5m',300),('1h',3600),('24h',86400)]}
            verified_ids={r[0] for r in db.execute("""SELECT a.id FROM classification_audit a WHERE a.account_id=? AND a.created_at>=datetime(?,'unixepoch')
                AND json_extract(a.before_json,'$.category_id')='other' AND json_extract(a.after_json,'$.category_id')!='other'
                AND json_extract(a.after_json,'$.source')='automatic' AND EXISTS(SELECT 1 FROM hybrid_events e JOIN hybrid_attempts h ON h.id=json_extract(e.detail,'$.attempt_id')
                WHERE e.account_id=a.account_id AND e.event='organization_verified' AND json_extract(e.detail,'$.verified')=1
                AND json_extract(e.detail,'$.message_id')=a.message_id AND json_extract(e.detail,'$.category_changes')>0
                AND e.created_at>=a.created_at AND a.created_at>=datetime(h.created_at,'unixepoch') AND e.created_at<=datetime(a.created_at,'+30 seconds'))""",(account,now-86400))}
            actors={}
            for r in db.execute("SELECT detail FROM hybrid_events WHERE account_id=? AND event='organization_verified' AND json_extract(detail,'$.verified')=1 AND created_at>=datetime(?,'unixepoch')",(account,now-86400)):
                saved=json.loads(r[0]);verified_ids.update(saved.get('transition_ids',[]))
                if saved.get('actor'):actors.update({id:saved['actor'] for id in saved.get('transition_ids',[])})
            # Exact transition IDs from atomic publication journals.
            for r in db.execute("SELECT a.after_json FROM semantic_taxonomy_audit a JOIN semantic_taxonomy_proposals p ON p.id=a.proposal_id WHERE p.account_id=? AND a.action='applied' AND a.created_at>=datetime(?,'unixepoch')",(account,now-86400)):
                saved=json.loads(r[0]);verified_ids.update(saved.get('transition_ids',[]))
                if saved.get('actor'):actors.update({id:saved['actor'] for id in saved.get('transition_ids',[])})
            sources={name:dict(verified=sum(r['at']>=now-seconds and r['id'] in verified_ids for r in exits),automatic=sum(r['at']>=now-seconds and actors.get(r['id'],r['source'])=='automatic' for r in exits),manual=sum(r['at']>=now-seconds and actors.get(r['id'],r['source'])=='manual' for r in exits)) for name,seconds in [('5m',300),('1h',3600),('24h',86400)]}
            session_exits=db.execute("SELECT COUNT(*) FROM classification_audit WHERE account_id=? AND id>? AND json_extract(before_json,'$.category_id')='other' AND json_extract(after_json,'$.category_id')!='other'",(account,session['start_audit_id'])).fetchone()[0] if session else 0
            catalog={r['id']:dict(r) for r in db.execute('SELECT id,name,icon_key,source FROM taxonomy.categories')}
            destinations={}
            for r in exits:
                if r['at']>=now-3600:destinations[r['after_category']]=destinations.get(r['after_category'],0)+1
            trend=[]
            for minutes in (60,45,30,15,5,0):
                at=now-minutes*60
                trend.append(dict(at=at,total=total+sum(r['at']>at for r in exits)-sum(r['at']>at for r in entries)))
            # Publication is an applied journal operation, not an approved proposal.
            canonical=bool(db.execute("SELECT 1 FROM taxonomy.sqlite_master WHERE name='canonical_taxonomy_version'").fetchone() and db.execute('SELECT 1 FROM taxonomy.canonical_taxonomy_version').fetchone())
            publications=[];published_24h=0;rolled_back_24h=0;legacy_published_24h=0
            audit_hint=' INDEXED BY taxonomy_publication_summary' if db.execute("SELECT 1 FROM sqlite_master WHERE name='taxonomy_publication_summary'").fetchone() else ''
            proposal_hint=' INDEXED BY semantic_proposal_monitor_lookup' if db.execute("SELECT 1 FROM sqlite_master WHERE name='semantic_proposal_monitor_lookup'").fetchone() else ''
            journals=db.execute(f"""SELECT a.id,a.created_at,strftime('%s',a.created_at) publication_at,
                json_extract(a.after_json,'$.plan.operations') operations_json,
                json_extract(a.after_json,'$.taxonomy_mode') taxonomy_mode,p.id proposal_id,p.status,
                EXISTS(SELECT 1 FROM local_autonomous_changes c WHERE c.proposal_id=p.id AND c.account_id=p.account_id) automatic
                FROM semantic_taxonomy_audit a{audit_hint} JOIN semantic_taxonomy_proposals p{proposal_hint} ON p.id=a.proposal_id
                WHERE p.account_id=? AND a.action='applied' ORDER BY a.id DESC""",(account,)).fetchall()
            for r in journals:
                operations=json.loads(r['operations_json'] or '[]');seen=set();assignments=None
                for op in operations:
                    if op['kind']!='create' or op['id'] in seen:continue
                    seen.add(op['id']);cat=catalog.get(op['id']);rolled=r['status']=='undone'
                    at=r['publication_at']
                    section=r['taxonomy_mode']=='canonical'
                    if float(at)>=now-86400:
                        if not canonical or section:published_24h+=1;rolled_back_24h+=int(rolled)
                        else:legacy_published_24h+=1
                    if len(publications)>=30:continue
                    if assignments is None:
                        assignments=json.loads(db.execute("SELECT json_extract(after_json,'$.plan.assignments') FROM semantic_taxonomy_audit WHERE id=?",(r['id'],)).fetchone()[0] or '[]')
                    count=db.execute('SELECT COUNT(*) FROM message_category_assignments WHERE account_id=? AND category_id=?',(account,op['id'])).fetchone()[0]
                    publications.append(dict(kind='section' if section else 'legacy_category',event_id=r['id'],proposal_id=r['proposal_id'],category_id=op['id'],name=(cat or op).get('name',op['id']),icon_key=(cat or op).get('icon_key','folder-open'),account=account,created_at=r['created_at'],automatic=bool(r['automatic']),status='rolled_back' if rolled else 'retired' if not cat or cat['source']=='retired' else 'published',assigned_at_commit=sum(a['target']==op['id'] for a in assignments),assigned_now=count,evidence='Committed category scope and validated assignment evidence'))
            observations=[dict(r) for r in db.execute('SELECT id,stage,reason,created_at FROM organization_observations WHERE account_id=? ORDER BY id DESC LIMIT 25',(account,))]
            proposal_events=[dict(id=r['id'],stage=r['action'],created_at=r['created_at'],reason='Recorded proposal decision; not a new publication') for r in db.execute("SELECT a.id,a.action,a.created_at FROM semantic_taxonomy_audit a JOIN semantic_taxonomy_proposals p ON p.id=a.proposal_id WHERE p.account_id=? AND a.action!='applied' ORDER BY a.id DESC LIMIT 15",(account,))]
            groups=[dict(r) for r in db.execute('SELECT provider,state,checked_at FROM organization_group_state WHERE account_id=?',(account,))]
            section_counts={r[0]:r[1] for r in db.execute('SELECT status,COUNT(*) FROM semantic_taxonomy_proposals WHERE account_id=? GROUP BY status',(account,))}
            from email_agent.infrastructure.database.activity_store import read_runtime
            runtime=read_runtime(db,account,now);active=runtime['active']
            reasons=[dict(reason=code,count=n) for code,n in runtime['waiting_reasons'].items()]
            # Count only explicit verified outcomes with a message identity and an
            # already-existing non-Other assignment at the actual inference start.
            verified_non_other=db.execute("""SELECT COUNT(DISTINCT o.attempt_id || ':' || o.message_id)
                FROM hybrid_events e JOIN organization_attempt_origins o ON o.attempt_id=json_extract(e.detail,'$.attempt_id')
                WHERE e.account_id=? AND e.event='organization_verified' AND json_extract(e.detail,'$.verified')=1
                AND e.created_at>=datetime(?,'unixepoch') AND o.category_id!='other'
                AND (json_extract(e.detail,'$.message_id')=o.message_id OR json_extract(e.detail,'$.message_id') IS NULL)""",(account,now-3600)).fetchone()[0]
            events=[dict(id=r['id'],at=r['created_at'],kind='exit' if r['before_category']=='other' else 'entry',source=actors.get(r['id'],r['source']),verified=r['id'] in verified_ids,destination_id=r['after_category'],destination=catalog.get(r['after_category'],{}).get('name',r['after_category'])) for r in reversed(rows) if r['before_category']=='other' or r['after_category']=='other'][:30]
        return dict(account=account,observed_at=now,taxonomy_mode='canonical' if canonical else 'legacy',section_counts=section_counts,backlog=total,transition_sources=sources,verified_rate_per_minute=sources['5m']['verified']/5,state={'Processing':'active','Paused':'paused','Queued':'queued','Waiting for provider':'queued','Rate limited':'rate_limited','Idle':'idle'}.get(runtime['state'],'blocked'),runtime_state=runtime['state'],wait_detail=runtime['wait_detail'],provider_waits=runtime['provider_waits'],windows=windows,rate_per_minute=windows['5m']['exits']/5,rate_window_minutes=5,session=dict(id=session['id'],started_at=start,ended_at=session['ended_at'],exits=session_exits) if session else None,destinations=[dict(id=id,name=catalog.get(id,{}).get('name',id),count=n) for id,n in sorted(destinations.items(),key=lambda x:-x[1])],trend=trend,events=events,published_24h=published_24h,legacy_published_24h=legacy_published_24h,rolled_back_24h=rolled_back_24h,publications=publications,lifecycle=sorted(observations+proposal_events,key=lambda e:(e['created_at'],e['id']),reverse=True)[:30],group_state=groups,active=active,waiting=reasons,verified_non_other_1h=verified_non_other,non_other_coverage='Origins captured atomically at request reservation since monitor deployment; older records unknown')
