import json
from pathlib import Path
import tempfile
import time
import unittest
from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore
from email_agent.infrastructure.database.activity_read_indexes import ensure_activity_read_indexes, INDEXES
from scripts.optimize_activity_reads import optimize


class ActivityReadIndexesTests(unittest.TestCase):
    def test_covering_outcome_and_recent_indexes_keep_exact_count_semantics(self):
        with tempfile.TemporaryDirectory() as folder:
            store=SQLiteHybridStore(Path(folder)/'state.db');store.initialize()
            now=time.time()
            with store.connect() as db:
                for id,created,finished in ((1,now-7200,90),(2,now,100),(3,now,120)):
                    db.execute("INSERT INTO hybrid_attempts(id,account_id,provider,model,task_key,status,created_at,finished_at) VALUES(?,'personal','groq','fixture',?,'done',?,?)",(id,str(id),created,finished))
                for id,verified in ((1,True),(2,True),('2',True),(2,True),(3,False)):
                    db.execute("INSERT INTO hybrid_events(account_id,event,detail) VALUES('personal','organization_verified',?)",(json.dumps({'attempt_id':id,'verified':verified}),))
                old="SELECT COUNT(DISTINCT a.id),MAX(a.finished_at) FROM hybrid_events e JOIN hybrid_attempts a ON a.id=json_extract(e.detail,'$.attempt_id') WHERE e.event='organization_verified' AND e.account_id=? AND json_extract(e.detail,'$.verified')=1 AND a.created_at>=?"
                self.assertEqual(tuple(db.execute(old,('personal',now-3600)).fetchone()),(1,100))
                ensure_activity_read_indexes(db)
                self.assertEqual(tuple(db.execute(old,('personal',now-3600)).fetchone()),(1,100))
                indexes={r[1] for r in db.execute('PRAGMA index_list(hybrid_attempts)')}
                self.assertIn('hybrid_recent_done_account',indexes)
                self.assertIn('hybrid_cached_key_done',indexes)

    def test_migration_refuses_existing_conflicting_definition(self):
        with tempfile.TemporaryDirectory() as folder:
            store=SQLiteHybridStore(Path(folder)/'state.db');store.initialize()
            with store.connect() as db:
                db.execute('DROP INDEX hybrid_cached_key_done')
                db.execute('CREATE INDEX hybrid_cached_key_done ON hybrid_attempts(status)')
                with self.assertRaises(ValueError):ensure_activity_read_indexes(db)

    def test_online_migration_preserves_work_and_refuses_missing_database(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with self.assertRaises(ValueError):optimize(root)
            (root/'data').mkdir()
            store=SQLiteHybridStore(root/'data/email_agent.db');store.initialize()
            with store.connect() as db:
                db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,status,created_at) VALUES('personal','fixture','unchanged','saved','done',1)")
                db.execute("INSERT INTO hybrid_providers(provider,enabled) VALUES('fixture',1)")
                before=tuple(db.execute('SELECT * FROM hybrid_attempts').fetchone())
            optimize(root);optimize(root)
            with store.connect() as db:
                self.assertEqual(tuple(db.execute('SELECT * FROM hybrid_attempts').fetchone()),before)
                self.assertEqual(db.execute("SELECT enabled FROM hybrid_providers WHERE provider='fixture'").fetchone()[0],1)
                self.assertEqual(db.execute('PRAGMA quick_check').fetchone()[0],'ok')
