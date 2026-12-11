"""Durable account-scoped invalidation for read models; never caches mail text."""
from contextlib import closing
import sqlite3

WATCHED_TABLES = ('messages','message_category_assignments','message_list_headers',
    'message_search_content','message_content_state','semantic_frames','message_attention',
    'local_message_state','cleanup_protections','cleanup_policy','organization_decisions',
    'canonical_taxonomy_audit','action_previews','tag_analyses','tag_concepts',
    'tag_navigation_nodes','tag_input_holds','tag_pipeline_policy','organization_rebuilds',
    'history_observations','hybrid_tasks')


def initialize_read_revisions(path):
    with closing(sqlite3.connect(path,timeout=3)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS organization_read_revisions(account_id TEXT PRIMARY KEY,revision INTEGER NOT NULL DEFAULT 0)')
        db.executemany('INSERT OR IGNORE INTO organization_read_revisions VALUES(?,0)', [('personal',),('university',)])
        for table in WATCHED_TABLES:
            fields=[r[1] for r in db.execute(f'PRAGMA table_info({table})')]
            if 'account_id' not in fields:continue
            columns=[c for c in fields if c not in ('updated_at','created_at')]
            changed=' OR '.join(f'NEW."{c}" IS NOT OLD."{c}"' for c in columns)
            for action,account,condition in [('INSERT','NEW',''),('DELETE','OLD',''),('UPDATE','NEW',' AND ('+changed+')')]:
                db.execute(f'''CREATE TRIGGER IF NOT EXISTS pm_read_{table}_{action.lower()}
                    AFTER {action} ON {table} WHEN {account}.account_id IN ('personal','university'){condition}
                    BEGIN UPDATE organization_read_revisions SET revision=revision+1 WHERE account_id={account}.account_id; END''')


def read_revision(path,account):
    with closing(sqlite3.connect(path,timeout=3)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='organization_read_revisions'").fetchone():return None
        row=db.execute('SELECT revision FROM organization_read_revisions WHERE account_id=?',(account,)).fetchone()
        return row[0] if row else None
