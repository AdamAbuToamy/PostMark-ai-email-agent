import json
import sqlite3
import unittest
from unittest.mock import patch

from email_agent.infrastructure.database.provider_authorization import ProviderAuthorization


class ProviderDiagnosticIndexTests(unittest.TestCase):
    def test_indexed_repair_preserves_attempts_and_only_updates_current_budget_health(self):
        with sqlite3.connect(':memory:') as db:
            db.row_factory=sqlite3.Row
            db.executescript('''
                CREATE TABLE hybrid_versions(version PRIMARY KEY);
                CREATE TABLE hybrid_attempts(id INTEGER PRIMARY KEY,provider,model,task_key,created_at,status,error);
                CREATE TABLE hybrid_attempt_diagnostics(attempt_id INTEGER PRIMARY KEY,payload);
                CREATE TABLE hybrid_health(provider,model,failures,until,disabled,last_error,PRIMARY KEY(provider,model));
            ''')
            db.executemany('INSERT INTO hybrid_attempts VALUES(?,?,?,?,?,?,?)',[
                (1,'expired','m','x:credential:1',90000,'failed','provider_unavailable'),
                (2,'recovered','m','x:credential:1',99900,'failed','provider_unavailable'),
                (3,'recovered','m','x:credential:1',99950,'done',None),
                (4,'capped','m','x:credential:1',99900,'failed','provider_unavailable'),
            ])
            db.executemany('INSERT INTO hybrid_attempt_diagnostics VALUES(?,?)',[(n,json.dumps({'http_status':402})) for n in (1,2,4)])
            before=[tuple(r) for r in db.execute('SELECT * FROM hybrid_attempts ORDER BY id')]
            service=ProviderAuthorization()
            service.credential_revision=lambda provider,connection:1
            with patch('email_agent.infrastructure.database.provider_authorization.time.time',return_value=100000):
                service.initialize_provider_authorization(db)
                service.initialize_provider_authorization(db)
            self.assertEqual(before,[tuple(r) for r in db.execute('SELECT * FROM hybrid_attempts ORDER BY id')])
            self.assertEqual([tuple(r) for r in db.execute('SELECT provider,last_error FROM hybrid_health')],[('capped','provider_budget_exhausted')])
            self.assertEqual(db.execute('SELECT count(*) FROM hybrid_paid_scopes').fetchone()[0],0)
            plans=[
                ('hybrid_diagnostic_error_latest',"SELECT id FROM hybrid_attempts WHERE error='provider_unavailable' ORDER BY id DESC"),
                ('hybrid_success_provider_latest',"SELECT 1 FROM hybrid_attempts WHERE provider='capped' AND status='done' AND id>2"),
            ]
            for name,query in plans:
                plan=' '.join(str(tuple(r)) for r in db.execute('EXPLAIN QUERY PLAN '+query))
                self.assertIn(name,plan)


if __name__=='__main__':unittest.main()
