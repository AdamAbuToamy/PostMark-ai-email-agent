"""Private structured records, immutable revisions and explicit manual fields."""
from contextlib import closing
import sqlite3,json
from email_agent.application.message_records import records,masked_fields
from email_agent.application.semantic_mail import digest

class SQLiteDomainRecords:
    def __init__(self,path,organizer):self.path,self.organizer=path,organizer
    def initialize(self):
        with closing(sqlite3.connect(self.path)) as db,db:
            db.executescript('''CREATE TABLE IF NOT EXISTS domain_records(account_id TEXT,record_key TEXT,kind TEXT,payload TEXT,updated_at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(account_id,record_key));
             CREATE TABLE IF NOT EXISTS domain_record_history(id INTEGER PRIMARY KEY,account_id TEXT,record_key TEXT,payload TEXT,revision TEXT UNIQUE,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
             CREATE TABLE IF NOT EXISTS domain_record_overrides(account_id TEXT,record_key TEXT,field TEXT,value TEXT,PRIMARY KEY(account_id,record_key,field));
             CREATE TABLE IF NOT EXISTS domain_record_processed(account_id TEXT,message_id TEXT,revision TEXT,PRIMARY KEY(account_id,message_id));
             CREATE TABLE IF NOT EXISTS semantic_frame_revisions(account_id TEXT,message_id TEXT,revision INTEGER NOT NULL,PRIMARY KEY(account_id,message_id));
             CREATE TRIGGER IF NOT EXISTS semantic_record_insert AFTER INSERT ON semantic_frames BEGIN INSERT INTO semantic_frame_revisions VALUES(NEW.account_id,NEW.message_id,1) ON CONFLICT(account_id,message_id) DO UPDATE SET revision=revision+1; END;
             CREATE TRIGGER IF NOT EXISTS semantic_record_update AFTER UPDATE OF payload ON semantic_frames WHEN NEW.payload!=OLD.payload BEGIN INSERT INTO semantic_frame_revisions VALUES(NEW.account_id,NEW.message_id,1) ON CONFLICT(account_id,message_id) DO UPDATE SET revision=revision+1; END;
             CREATE TABLE IF NOT EXISTS verified_course_aliases(account_id TEXT,alias TEXT,course_id TEXT,course_name TEXT,PRIMARY KEY(account_id,alias));
             CREATE TABLE IF NOT EXISTS message_workflow(account_id TEXT,message_id TEXT,state TEXT,source TEXT NOT NULL DEFAULT 'manual',PRIMARY KEY(account_id,message_id));
             CREATE TABLE IF NOT EXISTS important_contacts(account_id TEXT,address TEXT,display_name TEXT,PRIMARY KEY(account_id,address));''')
    def reconcile(self,account,limit=16):
        with closing(sqlite3.connect(self.path)) as db:
            ids=[r[0] for r in db.execute("SELECT f.message_id FROM semantic_frames f LEFT JOIN domain_record_processed p USING(account_id,message_id) LEFT JOIN semantic_frame_revisions v USING(account_id,message_id) WHERE f.account_id=? AND COALESCE(p.revision,'')!=f.input_fingerprint||':'||COALESCE(v.revision,0) AND json_extract(f.payload,'$.understood')=1 AND json_extract(f.payload,'$.analysis_reason') IS NULL ORDER BY f.updated_at DESC,f.message_id LIMIT ?",(account,min(16,max(1,limit))))]
        count=0
        for id in ids:
            row=self.organizer.message_row(account,id)
            if not row:continue
            from email_agent.application.semantic_organizer import row_fingerprint
            if row.get('input_fingerprint')!=row_fingerprint(row):continue
            frame=row.get('semantic') or {};items=records(row,frame)
            with closing(sqlite3.connect(self.path)) as db,db:
                current=db.execute('SELECT f.input_fingerprint,COALESCE(v.revision,0) FROM semantic_frames f LEFT JOIN semantic_frame_revisions v USING(account_id,message_id) WHERE f.account_id=? AND f.message_id=?',(account,id)).fetchone()
                if not current or current[0]!=row['input_fingerprint']:continue
                for item in items:
                    old=db.execute('SELECT payload FROM domain_records WHERE account_id=? AND record_key=?',(account,item['key'])).fetchone();value=json.loads(old[0]) if old else dict(kind=item['kind'],fields={},field_dates={},sources=[])
                    dates=value.setdefault('field_dates',{});message_at=row.get('internal_date_ms',0)
                    for field,content in item['fields'].items():
                        if content is None:
                            value['fields'].setdefault(field,None);continue
                        if message_at>dates.get(field,-1) or value['fields'].get(field)==content:
                            value['fields'][field]=content;dates[field]=message_at
                        elif message_at==dates.get(field) and value['fields'].get(field)!=content and field in ('status','payment_status'):value['fields'][field]='unknown'
                    if item['kind'] in ('academic','academic_task'):
                        alias=db.execute('SELECT course_id,course_name FROM verified_course_aliases WHERE account_id=? AND alias=?',(account,str(item['fields'].get('course_id','')).casefold())).fetchone()
                        if alias:value['fields'].update(course_id=alias[0],course_name=alias[1],association='user_verified_alias')
                    if item['source'] not in value['sources']:value['sources'].append(item['source'])
                    value['sources']=value['sources'][-100:]
                    payload=json.dumps(value,sort_keys=True);revision=digest([account,item['key'],payload])
                    db.execute('INSERT INTO domain_records(account_id,record_key,kind,payload) VALUES(?,?,?,?) ON CONFLICT(account_id,record_key) DO UPDATE SET payload=excluded.payload,updated_at=CURRENT_TIMESTAMP WHERE domain_records.payload!=excluded.payload',(account,item['key'],item['kind'],payload))
                    count+=db.execute('INSERT OR IGNORE INTO domain_record_history(account_id,record_key,payload,revision) VALUES(?,?,?,?)',(account,item['key'],payload,revision)).rowcount
                db.execute('INSERT OR REPLACE INTO domain_record_processed VALUES(?,?,?)',(account,id,current[0]+':'+str(current[1])))
        return count
    def list(self,account,kind=None):
        with closing(sqlite3.connect(self.path)) as db:
            rows=db.execute('SELECT record_key,kind,payload,updated_at FROM domain_records WHERE account_id=? AND (? IS NULL OR kind=?) ORDER BY updated_at DESC LIMIT 100',(account,kind,kind)).fetchall();result=[]
            for key,type,payload,at in rows:
                value=json.loads(payload);fields=value['fields'];manual={r[0]:json.loads(r[1]) for r in db.execute('SELECT field,value FROM domain_record_overrides WHERE account_id=? AND record_key=?',(account,key))};fields.update(manual)
                result.append(dict(id=key,kind=type,fields=masked_fields(fields),manual_fields=list(manual),updated_at=at,sources=[{k:v for k,v in s.items() if k!='input_fingerprint'} for s in value['sources']]))
        return result
    def record_kind(self,account,key):
        with closing(sqlite3.connect(self.path)) as db:
            row=db.execute('SELECT kind FROM domain_records WHERE account_id=? AND record_key=?',(account,key)).fetchone()
            return row[0] if row else None
    def override(self,account,key,field,value):
        with closing(sqlite3.connect(self.path)) as db,db:
            if not db.execute('SELECT 1 FROM domain_records WHERE account_id=? AND record_key=?',(account,key)).fetchone():raise ValueError('Record not found in this account')
            previous=db.execute('SELECT value FROM domain_record_overrides WHERE account_id=? AND record_key=? AND field=?',(account,key,field)).fetchone()
            if previous and json.loads(previous[0])==value:return dict(status='unchanged',source='manual')
            db.execute('INSERT OR REPLACE INTO domain_record_overrides VALUES(?,?,?,?)',(account,key,field,json.dumps(value)))
            db.execute("INSERT OR IGNORE INTO domain_record_history(account_id,record_key,payload,revision) VALUES(?,?,?,?)",(account,key,json.dumps(dict(manual_field=field,value=value)),__import__('uuid').uuid4().hex))
        return dict(status='saved',source='manual')

    def course_alias(self,account,alias,course_id,name):
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('INSERT OR REPLACE INTO verified_course_aliases VALUES(?,?,?,?)',(account,alias,course_id,name))
            db.execute("DELETE FROM domain_record_processed WHERE account_id=? AND message_id IN (SELECT json_extract(s.value,'$.message_id') FROM domain_records r,json_each(r.payload,'$.sources') s WHERE r.account_id=? AND r.kind='academic' AND lower(json_extract(r.payload,'$.fields.course_id'))=?)",(account,account,alias))
        return dict(status='saved',source='manual')
    def contact(self,account,address,name):
        with closing(sqlite3.connect(self.path)) as db,db:db.execute('INSERT OR REPLACE INTO important_contacts VALUES(?,?,?)',(account,address,name))
        return dict(status='saved',source='manual',classification_changed=False)

    def workflow(self,account,id):
        with closing(sqlite3.connect(self.path)) as db:
            if not db.execute('SELECT 1 FROM messages WHERE account_id=? AND message_id=?',(account,id)).fetchone():raise ValueError('Message not found in this account')
            row=db.execute('SELECT state FROM message_workflow WHERE account_id=? AND message_id=?',(account,id)).fetchone()
            local=db.execute('SELECT state FROM local_message_state WHERE account_id=? AND message_id=?',(account,id)).fetchone()
        return dict(state=row[0] if row else 'done' if local and local[0]=='done' else 'new')
    def set_workflow(self,account,id,state):
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM messages WHERE account_id=? AND message_id=?',(account,id)).fetchone():raise ValueError('Message not found in this account')
            old=db.execute('SELECT state FROM message_workflow WHERE account_id=? AND message_id=?',(account,id)).fetchone()
            if old and old[0]==state:return dict(state=state,source='manual',changed=False)
            db.execute("INSERT INTO message_workflow VALUES(?,?,?,'manual') ON CONFLICT(account_id,message_id) DO UPDATE SET state=excluded.state,source='manual'",(account,id,state))
            if state in ('new','done'):db.execute('INSERT INTO local_message_state(account_id,message_id,state) VALUES(?,?,?) ON CONFLICT(account_id,message_id) DO UPDATE SET state=excluded.state',(account,id,state))
            db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'manual_message_workflow',?)",(account,json.dumps(dict(message_id=id,before=old[0] if old else None,after=state))))
        return dict(state=state,source='manual',changed=True)
