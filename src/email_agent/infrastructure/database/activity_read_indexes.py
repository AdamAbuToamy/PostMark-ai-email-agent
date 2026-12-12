"""Selective covering indexes for live status and exact saved-response reads."""
INDEXES = {
    'hybrid_cached_key_done': "CREATE INDEX IF NOT EXISTS hybrid_cached_key_done ON hybrid_attempts(account_id,provider,model,task_key,id DESC) WHERE status='done'",
    'hybrid_recent_done_account': "CREATE INDEX IF NOT EXISTS hybrid_recent_done_account ON hybrid_attempts(account_id,created_at,id) WHERE status='done'",
    'hybrid_verified_outcome_cover': "CREATE INDEX IF NOT EXISTS hybrid_verified_outcome_cover ON hybrid_events(account_id,json_extract(detail,'$.attempt_id')) WHERE event='organization_verified' AND json_extract(detail,'$.verified')=1",
}


def ensure_activity_read_indexes(db):
    for name, sql in INDEXES.items():
        existing = db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (name,)).fetchone()
        if existing:
            normalize = lambda value: ' '.join(value.replace('IF NOT EXISTS ', '').split()).lower()
            if normalize(existing[0]) != normalize(sql):
                raise ValueError('An activity index name belongs to another definition')
        else:
            db.execute(sql)
