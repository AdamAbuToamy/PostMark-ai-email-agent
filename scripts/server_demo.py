"""Synthetic seed only: no credentials, network, model or Gmail writes."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from email_agent.infrastructure.runtime_paths import project_root
from email_agent.infrastructure.database.message_repository import SQLiteMessageRepository
from email_agent.domain.message import EmailMessage


def main():
    root = project_root()
    marker = root / 'data' / '.synthetic-demo'
    db = root / 'data' / 'email_agent.db'
    if db.exists() and not marker.exists():
        import sqlite3
        with sqlite3.connect(db) as connection:
            if connection.execute('SELECT COUNT(*) FROM messages').fetchone()[0]:
                raise ValueError('Refusing to mix demo with existing mailbox data')
    repository = SQLiteMessageRepository(db)
    repository.initialize()
    for account in ('personal', 'university'):
        repository.save(EmailMessage('demo-' + account, account,
            'demo@example.invalid', 'Synthetic deployment check', 1700000000000, ('INBOX',)))
    marker.touch(mode=0o600)
    print('Two synthetic messages saved; no external request made')


if __name__ == '__main__':
    main()
