"""Validated model-selected glyphs; never assigns or changes mail taxonomy."""
import json
from email_agent.application.semantic_mail import digest
from email_agent.domain.category_icons import validate_category_icon


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS tag_icon_choices(account_id TEXT,concept_id TEXT,icon_key TEXT NOT NULL,definition TEXT NOT NULL,attempt_id INTEGER,PRIMARY KEY(account_id,concept_id))")
    db.execute('INSERT OR IGNORE INTO tag_pipeline_versions VALUES(6)')
    db.execute('CREATE TABLE IF NOT EXISTS tag_icon_review_schedule(account_id TEXT PRIMARY KEY,revision TEXT,attempts INTEGER NOT NULL,due REAL NOT NULL)')
    db.execute('INSERT OR IGNORE INTO tag_pipeline_versions VALUES(7)')
    db.commit()


def definition(concept):return digest([concept['name'],concept['scope']])


def enrich(db,account,context):
    saved={r['id']:r for r in db.execute("""SELECT t.id,i.icon_key,i.definition,c.icon_key visible_icon
        FROM tag_concepts t LEFT JOIN tag_icon_choices i ON i.account_id=t.account_id AND i.concept_id=t.id
        LEFT JOIN taxonomy.categories c ON c.id=t.category_id WHERE t.account_id=?""",(account,))}
    for concept in context['roots']+context['tags']:
        row=saved.get(concept['id'])
        visible=row['visible_icon'] if row else None
        concept['icon_key']=visible if visible and visible!='folder-open' else row['icon_key'] if row and row['definition']==definition(concept) else None
    return context


def icon(db,account,concept):
    row=db.execute('SELECT icon_key,definition FROM tag_icon_choices WHERE account_id=? AND concept_id=?',(account,concept['id'])).fetchone()
    return row['icon_key'] if row and row['definition']==definition(concept) else 'folder-open'


def record(store,account,raw,context,attempt_id):
    try:choices=json.loads(raw).get('icon_choices',[])
    except (ValueError,TypeError,AttributeError):return
    if not isinstance(choices,list) or not choices or len(choices)>4:return
    targets={c['id']:c for c in context['roots']+context['tags'] if not c.get('icon_key')}
    targets={id:targets[id] for id in list(targets)[:4]}
    # Cosmetic updates follow the existing generated-icon repair convention;
    # never switch production WAL modes for an icon selection.
    with store.semantic.connect() as db,db:
        db.execute('BEGIN IMMEDIATE')
        seen=set();changes=[]
        for choice in choices:
            if not isinstance(choice,dict) or set(choice)!={'concept_id','icon_key'}:continue
            id=choice['concept_id'];key=choice['icon_key']
            if not isinstance(id,str) or id not in targets or id in seen:continue
            seen.add(id)
            try:validate_category_icon(key)
            except (ValueError,TypeError):continue
            current=db.execute("SELECT * FROM tag_concepts WHERE account_id=? AND id=? AND state IN ('collecting','published')",(account,id)).fetchone()
            if not current or definition(current)!=definition(targets[id]):continue
            previous=db.execute('SELECT icon_key FROM tag_icon_choices WHERE account_id=? AND concept_id=?',(account,id)).fetchone()
            old=previous[0] if previous else 'folder-open'
            db.execute('INSERT OR REPLACE INTO tag_icon_choices VALUES(?,?,?,?,?)',(account,id,key,definition(current),attempt_id))
            categories={current['category_id']} if current['category_id'] else set()
            categories.update(r[0] for r in db.execute("SELECT category_id FROM tag_navigation_nodes WHERE account_id=? AND (relationship_id=? OR purpose_id=?)",(account,id,id)))
            for category in categories:
                owners={r[0] for r in db.execute('SELECT account_id FROM taxonomy.local_category_accounts WHERE category_id=?',(category,))}
                if owners!={account}:continue
                saved=db.execute('SELECT icon_key FROM taxonomy.categories WHERE id=?',(category,)).fetchone()
                if not saved or saved[0] not in ('folder-open',old) or saved[0]==key:continue
                db.execute('UPDATE taxonomy.categories SET icon_key=? WHERE id=?',(key,category))
                changes.append(dict(category_id=category,before=saved[0],icon_key=key))
        if changes:db.execute("INSERT INTO local_organization_audit(account_id,kind,payload) VALUES(?,'ai_navigation_icons',?)",(account,json.dumps(dict(attempt_id=attempt_id,changes=changes))))


def due(store,account,revision):
    import time
    with store.semantic.connect() as db:
        row=db.execute('SELECT * FROM tag_icon_review_schedule WHERE account_id=?',(account,)).fetchone()
        return not row or row['revision']!=revision or (row['attempts']<2 and row['due']<=time.time())


def finish(store,account,revision):
    import time
    with store.semantic.connect() as db,db:
        row=db.execute('SELECT attempts,revision FROM tag_icon_review_schedule WHERE account_id=?',(account,)).fetchone()
        attempts=row['attempts']+1 if row and row['revision']==revision else 1
        db.execute('INSERT OR REPLACE INTO tag_icon_review_schedule VALUES(?,?,?,?)',(account,revision,attempts,time.time()+300))
    return attempts
