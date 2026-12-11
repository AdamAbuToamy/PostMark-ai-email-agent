"""Account-local archival; category identities and other accounts remain intact."""
def archived_ids(db,account,schema='taxonomy'):
    if account is None:return set()
    if not db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE name='account_category_archive'").fetchone():return set()
    return {r[0] for r in db.execute(f'SELECT category_id FROM {schema}.account_category_archive WHERE account_id=?',(account,))}


def active_rebuild(db,account):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='organization_rebuilds'").fetchone():return None
    row=db.execute("SELECT id FROM organization_rebuilds WHERE account_id=? AND status='active'",(account,)).fetchone()
    return row[0] if row else None
