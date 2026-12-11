"""Resolve a validated provider decision to an existing physical category.

The domain owns decisions; this adapter preserves legacy IDs and manual choices.
"""
from email_agent.domain.mail_understanding import Fact, Understanding, organize
from email_agent.domain.canonical_taxonomy import primary_id
from email_agent.application.job_evidence import ADVERTISEMENT
import re


def primary_target(category, catalog):
    nodes={node['id']:node for node in catalog}
    node=nodes.get(category)
    if not node:return None
    if any(n.get('kind')=='root' for n in catalog):
        from email_agent.domain.navigation import ancestry
        path=ancestry(category,catalog)
        return path[0]['id'] if path else None
    return category


def category_family(category, catalog):
    """Use declared scope or an exact product name; never infer from its members."""
    from email_agent.domain.canonical_taxonomy import PRIMARY_CATEGORIES
    nodes={n['id']:n for n in catalog};node=nodes.get(category,{})
    from email_agent.domain.navigation import ancestry
    path=ancestry(category,catalog)
    if path:node=path[0]
    explicit=node.get('semantic_family') or primary_id(node.get('id'))
    if explicit:return explicit
    return next((c.id for c in PRIMARY_CATEGORIES if c.name.casefold()==node.get('name','').strip().casefold()),None)


def scope_conflict(frame, category, catalog):
    """Reject a known scope conflict; absence of evidence never proves a fit."""
    from email_agent.domain.semantic_family import semantic_family
    target=category_family(category,catalog)
    if target!='promotions':return False
    known=semantic_family(frame,verified_only=True) if frame.get('document_quality_verified') else None
    return bool(known and known!='promotions')


def accepted_primary(account, row, frame, catalog):
    if not (frame.get('quality_verified') and frame.get('understood') and not frame.get('analysis_reason')
            and frame.get('input_coverage', {}).get('body_complete')):
        return None
    target = frame.get('suggested_category_id')
    if not target:
        return None
    nodes = {node['id']:node for node in catalog}
    node = nodes.get(target)
    if not node:
        return None
    if row['decision']['source'] == 'manual':
        return row['decision']['category_id']
    if scope_conflict(frame,target,catalog):return None
    proposed = primary_target(target, catalog)
    if proposed is None:return None
    result = organize(Understanding(account, row['message_id'], row.get('input_fingerprint', ''),
                                    primary=Fact(proposed, 'model', True), complete=True))
    primary = result.primary if result.primary in nodes else target
    if (node.get('semantic_family') or primary_id(primary)) == 'career' and re.search(ADVERTISEMENT, row['subject'], re.I):
        return None
    return primary
