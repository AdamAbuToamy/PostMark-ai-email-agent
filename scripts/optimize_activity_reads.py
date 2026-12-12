"""Apply additive status-read indexes online; never starts AI or resets mail state."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from email_agent.infrastructure.database.activity_read_indexes import ensure_activity_read_indexes, INDEXES


def optimize(root):
    path = Path(root).resolve() / 'data/email_agent.db'
    if not path.is_file():
        raise ValueError('Existing database required; refusing initialization')
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=2)) as db:
        deadline = time.monotonic() + 15
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        with db:
            db.execute('BEGIN IMMEDIATE')
            before = db.execute('PRAGMA schema_version').fetchone()[0]
            ensure_activity_read_indexes(db)
            # Small samples radically underestimate rows per account/status and
            # can prefer the broad status index over the recent-account index.
            # Analyze these bounded indexes, never every JSON history index.
            db.execute('PRAGMA analysis_limit=0')
            names = [*INDEXES]
            for name in ('hybrid_active_attempt', 'hybrid_organization_event_window', 'hybrid_verified_message_window'):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (name,)).fetchone():
                    names.append(name)
            for name in names:
                db.execute('ANALYZE ' + name)
        return {'indexes': list(INDEXES), 'schema_before': before,
                'schema_after': db.execute('PRAGMA schema_version').fetchone()[0],
                'message_data_changed': False, 'models_changed': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    print(json.dumps(optimize(parser.parse_args().root)))
