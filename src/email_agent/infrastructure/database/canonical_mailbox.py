"""Paginated category projection: permanent sections and evidence facets are distinct."""
import json,sqlite3
from contextlib import closing
from collections import OrderedDict
from email.utils import parseaddr
from threading import Lock
from hashlib import sha256
from datetime import date
from email_agent.application.job_evidence import employment_evidence,job_status
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application.mail_dimensions import dimensions,label
from email_agent.domain.canonical_taxonomy import primary_id

_projections=OrderedDict()
_projection_lock=Lock()

def _projection_key(values):
    hashed=sha256()
    for value in values:
        data=str(value or '').encode();hashed.update(len(data).to_bytes(8,'big'));hashed.update(data)
    return hashed.hexdigest()


def canonical_mailbox(path,account,category,ids,state,search,sort,offset,limit,section='all',workflow='all',outcome='all',document='all',topic='all'):
    with closing(sqlite3.connect(path,timeout=3)) as db:
        db.row_factory=sqlite3.Row;db.execute('BEGIN')
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        cache_prefix='view:v8:'
        pending_cache={}
        from email_agent.infrastructure.database.category_visibility import active_rebuild
        review=active_rebuild(db,account) if category=='other' else None
        contacts={r[0].casefold() for r in db.execute('SELECT address FROM important_contacts WHERE account_id=?',(account,))} if 'important_contacts' in tables else set()
        overrides={}
        if {'domain_records','domain_record_overrides'}<=tables:
            for row in db.execute("SELECT json_extract(s.value,'$.message_id') message_id,o.field,o.value FROM domain_record_overrides o JOIN domain_records r USING(account_id,record_key),json_each(r.payload,'$.sources') s WHERE o.account_id=? AND o.field IN ('status','payment_status')",(account,)):
                overrides.setdefault((row['message_id'],row['field']),set()).add(json.loads(row['value']))
        def project(payload,complete,headers,sender,message_id,subject,source,assigned,fingerprint,body_digest):
            if review and json.loads(payload or '{}').get('rebuild_id')!=review:
                return '{"document_type":"unknown","outcome":"unknown","topic":"unknown"}'
            trusted=bool(contacts) and parseaddr(sender)[1].casefold() in contacts
            manual={field:next(iter(values)) if len(values)==1 else 'unknown' for field in ('status','payment_status') if (values:=overrides.get((message_id,field)))}
            temporal=date.today().isoformat() if (primary_id(category) or category)=='finance' and '"due_date"' in (payload or '') else ''
            token=_projection_key((cache_prefix,account,category,message_id,source,assigned,fingerprint,body_digest,headers,sender,subject,payload,complete,trusted,temporal,json.dumps(manual,sort_keys=True)))
            cache_key=cache_prefix+_projection_key((account,category,message_id))
            cacheable=bool(body_digest) or not payload or not complete
            with _projection_lock:
                if cacheable and token in _projections:
                    _projections.move_to_end(token)
                    return _projections[token]
            if cacheable and 'organizer_cache' in tables:
                saved=db.execute('SELECT result FROM organizer_cache WHERE fingerprint=?',(cache_key,)).fetchone()
                if saved:
                    try:cached=json.loads(saved[0])
                    except (ValueError,TypeError):cached={}
                    if isinstance(cached,dict) and cached.get('token')==token:return json.dumps(cached['facets'])
            body=''
            if payload and complete:
                saved_body=db.execute('SELECT body_text FROM message_search_content WHERE account_id=? AND message_id=?',(account,message_id)).fetchone()
                body=saved_body[0] if saved_body else ''
            metadata=json.loads(headers or '{}');frame=json.loads(payload or '{}')
            current=dict(account_id=account,message_id=message_id,subject=subject,sender=sender,body=body or '',headers=metadata,decision=dict(source=source,category_id=assigned))
            if not complete or fingerprint!=row_fingerprint(current):frame={}
            projected=dimensions(frame,category,bool(complete),subscribed=bool(metadata.get('list-id') or metadata.get('list-unsubscribe')),trusted=trusted,body=body or '',subject=subject)
            attributes=frame.get('attributes') or {}
            if frame.get('taxonomy_policy')=='organic-taxonomy-3':
                projected['organic_taxonomy']=True
                section_id=attributes.get('section_id')
                if section_id in ids and section_id!=category:
                    projected['published_section_id']=section_id
                group=None
            else:
                group=attributes.get('section_name') if isinstance(attributes,dict) else None
            if isinstance(group,str) and 0<len(group.strip())<=60 and frame.get('understood') and frame.get('quality_verified') and not frame.get('analysis_reason'):
                projected['section_label']=group.strip()
            if 'payment_status' in manual:
                projected['payment_status']=manual['payment_status']
                if (primary_id(category) or category)=='finance':projected['outcome']=manual['payment_status']
            if 'status' in manual and (primary_id(category) or category)=='career':projected['outcome']=manual['status']
            value=json.dumps(projected)
            if cacheable:pending_cache[cache_key]=json.dumps(dict(token=token,facets=projected))
            # Retain only a hash and four short dimension IDs, never input text.
            if cacheable:
                with _projection_lock:
                    _projections[token]=value
                    if len(_projections)>8192:_projections.popitem(last=False)
            return value
        db.create_function('postmark_dimensions',10,project,deterministic=True)
        workflow_join=' LEFT JOIN message_workflow wf USING(account_id,message_id)' if 'message_workflow' in tables else ''
        workflow_expr="COALESCE(wf.state,CASE WHEN s.state='done' THEN 'done' ELSE 'new' END)" if workflow_join else "CASE WHEN s.state='done' THEN 'done' ELSE 'new' END"
        scope_sql='''CREATE TEMP TABLE scoped AS SELECT a.*,m.subject,m.sender,m.internal_date_ms,m.label_ids,m.labels_known,
            COALESCE(s.state,'new') local_state,f.payload semantic_json,f.input_fingerprint,h.headers,c.status content_status,
            '''+workflow_expr+''' workflow,
            CASE WHEN a.category_id=? THEN 'unresolved' ELSE a.category_id END section_id,
            postmark_dimensions(f.payload,c.status='complete',h.headers,m.sender,m.message_id,m.subject,a.source,a.category_id,f.input_fingerprint,c.digest) facets_json
            FROM message_category_assignments a JOIN messages m USING(account_id,message_id)
            LEFT JOIN local_message_state s USING(account_id,message_id) LEFT JOIN semantic_frames f USING(account_id,message_id)
            LEFT JOIN message_list_headers h USING(account_id,message_id) LEFT JOIN message_content_state c USING(account_id,message_id)'''+workflow_join+'''
            WHERE a.account_id=? AND a.category_id IN (SELECT value FROM json_each(?))
            AND NOT EXISTS(SELECT 1 FROM json_each(m.label_ids) WHERE value='TRASH')'''
        db.execute(scope_sql,(category,account,json.dumps(ids)))
        from email_agent.application.section_matching import match_sections
        db.execute("UPDATE scoped SET section_id=json_extract(facets_json,'$.published_section_id') WHERE section_id='unresolved' AND json_extract(facets_json,'$.published_section_id') IS NOT NULL")
        memberships,inferred=match_sections((r['message_id'],json.loads(r['facets_json'])) for r in db.execute("SELECT message_id,facets_json FROM scoped WHERE section_id='unresolved'"))
        db.executemany("UPDATE scoped SET section_id=? WHERE message_id=? AND section_id='unresolved'",[(key,message_id) for message_id,key in memberships.items()])
        stats=db.execute("""SELECT 'state' kind,local_state id,COUNT(*) n FROM scoped GROUP BY 2
            UNION ALL SELECT 'section',section_id,COUNT(*) FROM scoped GROUP BY 2
            UNION ALL SELECT 'workflow',workflow,COUNT(*) FROM scoped GROUP BY 2
            UNION ALL SELECT 'outcome',json_extract(facets_json,'$.outcome'),COUNT(*) FROM scoped GROUP BY 2
            UNION ALL SELECT 'document',json_extract(facets_json,'$.document_type'),COUNT(*) FROM scoped GROUP BY 2
            UNION ALL SELECT 'topic',json_extract(facets_json,'$.topic'),COUNT(*) FROM scoped GROUP BY 2""").fetchall()
        grouped={kind:[] for kind in ('state','section','workflow','outcome','document','topic')}
        for r in stats:grouped[r['kind']].append(dict(id=r['id'],name=label(r['id']),count=r['n']))
        state_counts={r['id']:r['count'] for r in grouped['state']}
        where=""" WHERE (?='all' OR local_state=?) AND (?='' OR instr(lower(sender),lower(?))>0 OR instr(lower(subject),lower(?))>0)
            AND (?='all' OR section_id=?) AND (?='all' OR workflow=?)
            AND (?='all' OR json_extract(facets_json,'$.outcome')=?)
            AND (?='all' OR json_extract(facets_json,'$.document_type')=?) AND (?='all' OR json_extract(facets_json,'$.topic')=?)"""
        filters=(state,state,search,search,search,section,section,workflow,workflow,outcome,outcome,document,document,topic,topic)
        total=db.execute('SELECT COUNT(*) FROM scoped'+where,filters).fetchone()[0]
        direction='DESC' if sort=='newest' else 'ASC'
        cursor=db.execute(" SELECT scoped.*,(SELECT body_text FROM message_search_content b WHERE b.account_id=scoped.account_id AND b.message_id=scoped.message_id) body FROM scoped"+where+f' ORDER BY internal_date_ms {direction},message_id {direction} LIMIT ? OFFSET ?',(*filters,limit,offset))
        items=[]
        for row in cursor:
            frame=json.loads(row['semantic_json']) if row['semantic_json'] else None
            current=dict(account_id=account,message_id=row['message_id'],subject=row['subject'],sender=row['sender'],body=row['body'] or '',headers=json.loads(row['headers'] or '{}'),decision={'source':row['source'],'category_id':row['category_id']})
            if row['input_fingerprint']!=row_fingerprint(current) or review and (frame or {}).get('rebuild_id')!=review:frame=None
            facets=json.loads(row['facets_json'])
            facets.pop('organic_taxonomy',None);facets.pop('published_section_id',None)
            job=job_status(row['subject'],row['sender'],row['body'] or '') if (primary_id(category) or category)=='career' and employment_evidence(row['subject'],row['sender'],row['body'] or '') else None
            items.append(dict(account_id=account,message_id=row['message_id'],category_id=row['category_id'],primary_category_id=primary_id(category) or category,section_category_id=row['category_id'] if row['category_id']!=category else None,classification_status=row['status'],sender=row['sender'],subject=row['subject'],internal_date_ms=row['internal_date_ms'],local_state=row['local_state'],attention_state='organized' if row['status']=='classified' else 'review',_labels=tuple(json.loads(row['label_ids'])) if row['labels_known'] else None,job_status=job,facets=facets,facet_labels={k:label(v) for k,v in facets.items() if isinstance(v,str)},semantic={k:frame.get(k) for k in ('status','entity','source','provider','model','message_type','primary_intent','sensitivities','input_coverage','status_source','status_note','understood','analysis_reason','dimensions','workflow_quality_score')} if frame else None,section_id=row['section_id']))
        # Release the read snapshot before optional derived-cache writes. Busy
        # classification/publication writers always win; cached facts are expendable.
        db.commit()
        if pending_cache and 'organizer_cache' in tables:
            try:
                db.execute('PRAGMA busy_timeout=100')
                with db:
                    db.executemany('INSERT INTO organizer_cache VALUES(?,?) ON CONFLICT(fingerprint) DO UPDATE SET result=excluded.result',pending_cache.items())
                    db.execute("DELETE FROM organizer_cache WHERE fingerprint IN (SELECT fingerprint FROM organizer_cache WHERE fingerprint LIKE 'view:v1:%' OR fingerprint LIKE 'view:v2:%' LIMIT 256)")
            except sqlite3.OperationalError as exc:
                if 'locked' not in str(exc).lower():raise
        sections=[dict(id=r['id'],name='Unsectioned' if r['id']=='unresolved' else inferred.get(r['id'],r['name']),count=r['count']) for r in grouped['section']]
        return dict(items=items,counts=dict(new=state_counts.get('new',0),done=state_counts.get('done',0),all=sum(state_counts.values())),total=total,next_offset=offset+len(items) if offset+len(items)<total else None,sections=sections,workflow_counts=grouped['workflow'],status_counts=grouped['outcome'],document_counts=grouped['document'],topic_counts=grouped['topic'],discovery=dict(source='saved_semantic_dimensions',truncated=False,analyzed=0))
