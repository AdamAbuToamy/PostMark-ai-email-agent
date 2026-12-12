"""Read-only, content-free mailbox migration evidence. Never starts workers."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

DATABASES = ('email_agent.db', 'categories.db', 'ai_usage.db',
             'analysis_cache.db', 'historical_sync.db', 'worker_state.db')
TABLES = ('messages', 'message_category_assignments', 'tag_analyses',
          'hybrid_tasks', 'mail_work', 'organization_rebuilds', 'tag_concepts',
          'categories', 'local_category_accounts')


def audit(root):
    root = Path(root).resolve()
    result = {'version': 1, 'consistency': 'per-database-read-transaction',
              'synthetic_marker': (root / 'data/.synthetic-demo').exists(),
              'databases': {}, 'tokens': {}}
    result['code_contracts'] = {}
    for relative in ('application/tag_pipeline.py', 'infrastructure/database/tag_store.py',
                     'application/semantic_organizer.py',
                     'infrastructure/database/semantic_organizer_store.py'):
        path = root / 'src/email_agent' / relative
        if path.is_file():
            result['code_contracts'][relative] = hashlib.sha256(
                path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    for name in DATABASES:
        path = root / 'data' / name
        if not path.is_file():
            result['databases'][name] = {'present': False}
            continue
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=10)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            report = {'present': True, 'tables': {}}
            for table in TABLES:
                if table not in tables:
                    continue
                columns = {r[1] for r in db.execute('PRAGMA table_info("' + table + '")')}
                item = {'count': db.execute('SELECT COUNT(*) FROM "' + table + '"').fetchone()[0]}
                if 'account_id' in columns:
                    # Only known account identifiers leave the database; never arbitrary mail data.
                    item['accounts'] = {a: db.execute('SELECT COUNT(*) FROM "' + table +
                        '" WHERE account_id=?', (a,)).fetchone()[0] for a in ('personal', 'university')}
                if table == 'tag_concepts' and {'account_id', 'kind', 'state'} <= columns:
                    item['published_roots'] = {a: db.execute(
                        'SELECT COUNT(*) FROM tag_concepts WHERE account_id=? AND kind=? AND state=?',
                        (a, 'root', 'published')).fetchone()[0] for a in ('personal', 'university')}
                report['tables'][table] = item
            if name == 'email_agent.db' and 'tag_analyses' in tables:
                # Existing canonical projection, without constructors/migrations/network access.
                from email_agent.infrastructure.database.tag_store import _tag_progress
                db.row_factory = sqlite3.Row
                report['progress'] = {a: _tag_progress(db, a) for a in ('personal', 'university')}
            result['databases'][name] = report
    for account in ('personal', 'university'):
        result['tokens'][account] = {grant: (root / 'tokens' /
            (account + suffix + '.json')).is_file() for grant, suffix in
            (('read', ''), ('modify', '.modify'), ('delete', '.delete'))}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
    print(json.dumps(audit(args.root), sort_keys=True))


if __name__ == '__main__':
    main()
