"""Compatibility boundary for saved proposals; core policy owns new roots."""
from email_agent.domain.mail_understanding import Fact, Understanding, CategoryCandidate, propose_category, key


def concept(value):
    return key(value).replace('_', ' ')


def grounded_reuse(frames):
    return bool(frames) and all(f.get('understood') and not f.get('analysis_reason')
        and f.get('quality_verified') is not False
        and (f.get('source')=='local' or f.get('input_coverage',{}).get('body_complete'))
        and any(e.get('field')=='excerpt' for e in f.get('evidence',[])) for f in frames)


def novel_scope(frames,catalog):
    if not grounded_reuse(frames):return None
    from email_agent.domain.document_types import DOCUMENTS,document_type
    from email_agent.application.direct_review import VERSION
    direct=all(f.get('review_decision_version')==VERSION and f.get('quality_verified') and not f.get('review_required') for f in frames)
    attrs=[f.get('attributes') or {} for f in frames]
    if any(f.get('rebuild_id') for f in frames) and any(a.get('category_kind')!='domain' for a in attrs):return None
    names={concept(a.get('category_name')) for a in attrs};scopes={concept(a.get('category_scope')) for a in attrs}
    if len(names)!=1 or '' in names or '' in scopes:return None
    name=attrs[0]['category_name'].strip()
    # A model's snake_case message-intent code is not a human category name.
    if any(f.get('rebuild_id') for f in frames) and '_' in name:return None
    from email_agent.domain.canonical_taxonomy import PRIMARY_CATEGORIES
    root_names={concept(c.name) for c in PRIMARY_CATEGORIES}
    if not direct and concept(name) not in root_names and document_type(name) in DOCUMENTS:return None
    if any(concept(c['name'])==concept(name) for c in catalog):return None
    missing=all(f.get('proposed_primary_missing') for f in frames)
    from email_agent.application.direct_review import VERSION
    direct=all(f.get('review_decision_version')==VERSION and f.get('quality_verified') and not f.get('review_required') for f in frames)
    qualified=direct or all(f.get('section_proposal_quality_verified') or f.get('taxonomy_quality_verified') for f in frames)
    scope=attrs[0]['category_scope'].strip()
    candidate=CategoryCandidate(name,scope,'domain' if missing else 'unknown',None,qualified)
    messages=tuple(Understanding(f.get('account_id','personal'),f.get('message_id',str(i)),f.get('input_fingerprint',''),
        primary=Fact(None if missing else f.get('suggested_category_id') or f.get('category_hint'),'model',True),
        document=Fact(f.get('message_type'),'model',True),entity=Fact(f.get('entity'),'model',True),complete=True)
        for i,f in enumerate(frames))
    result=propose_category(candidate,messages,minimum_messages=1 if direct else 3)
    return dict(name=result['name'],target=None,scope=result['scope']) if result else None


def fit(frames,catalog):
    """Read old catalog links without upgrading a subsection to a new root."""
    if not frames:return None
    names={concept(c['name']):c for c in catalog if c['id']!='other'}
    ids={c['id']:c for c in names.values()}
    targets={f.get('suggested_category_id') for f in frames}
    if len(targets)==1 and next(iter(targets)) in ids:
        c=ids[next(iter(targets))];return dict(name=c['name'],target=c['id'],scope='existing')
    labels={concept((f.get('attributes') or {}).get('category_name')) for f in frames}
    if len(labels)==1 and next(iter(labels)) in names:
        c=names[next(iter(labels))];return dict(name=c['name'],target=c['id'],scope='existing')
    matches=[{names[v]['id'] for v in (concept(f.get('primary_intent')),concept(f.get('message_type'))) if v in names} for f in frames]
    if all(len(v)==1 for v in matches) and len(set.union(*matches))==1:
        c=ids[next(iter(matches[0]))];return dict(name=c['name'],target=c['id'],scope='existing')
    if len(labels)!=1 or '' in labels:return None
    attrs=[f.get('attributes') or {} for f in frames]
    if any(not a.get('category_scope') for a in attrs):return None
    name=attrs[0]['category_name'].strip()
    if any(concept(name) in {concept(f.get(k)) for k in ('message_type','status','entity')} for f in frames):return None
    return dict(name=name,target=None,scope=attrs[0]['category_scope'].strip())


def equivalent_source(source, target, catalog, rows):
    """Narrow reversible consolidation, anchored by an existing named meaning.

    All source types must already occur in the target; generic shared labels
    alone cannot justify a merge. Account and manual protections are additional.
    """
    names={c['id']:concept(c['name']) for c in catalog}
    own=[r for r in rows if r['decision']['category_id']==source]
    other=[r for r in rows if r['decision']['category_id']==target]
    if not own or not other or source==target or not source.startswith('sem_'):return False
    from email_agent.application.semantic_mail import supported_cluster_size
    from email_agent.application.semantic_organizer import row_fingerprint
    if not supported_cluster_size([r.get('semantic') or {} for r in own]):return False
    if any(r.get('input_fingerprint')!=row_fingerprint(r) for r in own):return False
    if any(r['decision']['source']=='manual' or not r.get('content_complete') for r in own):return False
    types={concept((r.get('semantic') or {}).get('message_type')) for r in own}
    observed={concept((r.get('semantic') or {}).get('message_type')) for r in other}
    return bool(types and '' not in types and 'unknown' not in types and types<=observed and names.get(target) in types)
