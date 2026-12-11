"""Current-review activity boundaries; historical ledgers stay read-only."""
from email_agent.infrastructure.database.category_visibility import active_rebuild
from email_agent.infrastructure.database.tag_store import enabled


def review_scope(db,account,alias='a'):
    review=active_rebuild(db,account)
    row=db.execute('SELECT started_at FROM organization_rebuilds WHERE account_id=? AND id=?',(account,review)).fetchone() if review else None
    started=row[0] if row else 0
    tagged=enabled(db,account)
    info=dict(review_id=review,review_started_at=started,policy=None)
    if tagged:
        from email_agent.application.tag_analysis import VERSION,SYSTEM,ROOT_REVIEW_SYSTEM
        from email_agent.application import tag_catalog_routing,excluded_mail_review,category_icon_review,merge_review
        from email_agent.application.semantic_mail import digest
        prompts=[digest(v) for v in (SYSTEM,ROOT_REVIEW_SYSTEM,tag_catalog_routing.SYSTEM,excluded_mail_review.SYSTEM,category_icon_review.SYSTEM,merge_review.SYSTEM)]
        slots=','.join('?' for _ in prompts)
        info['policy']=VERSION
        policy=db.execute('SELECT started_at FROM tag_pipeline_policy WHERE account_id=?',(account,)).fetchone()
        started=max(started,policy[0]);info['review_started_at']=started
        # Build an indexed candidate-ID set once. Evaluating the same JSON
        # provenance predicate against every historical attempt stalls polling,
        # especially just after a prompt change when no recent result matches.
        predicate=f"""{alias}.created_at>=? AND {alias}.id IN (
          SELECT scope_attempt.id FROM hybrid_attempts scope_attempt
          WHERE scope_attempt.account_id=? AND scope_attempt.created_at>=?
          AND json_valid(scope_attempt.usage)
          AND json_extract(scope_attempt.usage,'$.prompt_digest') IN ({slots})
          AND json_extract(scope_attempt.usage,'$.review_id')=?
          UNION
          SELECT json_extract(scope_event.detail,'$.attempt_id') FROM hybrid_events scope_event
          WHERE scope_event.account_id=? AND scope_event.event='routing_selected'
          AND json_valid(scope_event.detail)
          AND scope_event.created_at>=datetime(?,'unixepoch') AND json_extract(scope_event.detail,'$.review_id')=?
          AND json_extract(scope_event.detail,'$.task_role')='tag_analysis'
          AND json_extract(scope_event.detail,'$.prompt_digest') IN ({slots}))"""
        return predicate,[started,account,started,*prompts,review,account,started,review,*prompts],info
    return (f'{alias}.created_at>=?' if review else '1'),([started] if review else []),info
