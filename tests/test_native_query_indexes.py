import unittest,tempfile
from pathlib import Path
from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore
class NativeQueryIndexTests(unittest.TestCase):
 def test_latest_attempt_is_account_and_provider_local_and_uses_covering_indexes(self):
  with tempfile.TemporaryDirectory() as temp:
   store=SQLiteHybridStore(Path(temp)/'state.db');store.initialize()
   with store.connect() as db:
    db.executemany("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,created_at,status) VALUES(?,?,?,'unique',0,'done')",[('personal','groq','a'),('university','zai','b'),('personal','zai','c')])
   self.assertEqual(store.attempt_version('personal'),3)
   self.assertEqual(store.attempt_version('university'),2)
   self.assertEqual(store.attempt_version('personal','groq'),1)
   self.assertEqual(store.attempt_version('university','groq'),0)
   with store.connect() as db:
    plan=' '.join(str(tuple(r)) for r in db.execute("EXPLAIN QUERY PLAN SELECT COALESCE(MAX(id),0) FROM hybrid_attempts WHERE account_id=? AND provider=?",('personal','groq')))
   self.assertIn('COVERING INDEX hybrid_attempt_provider_latest',plan)
 def test_task_certificate_event_lookup_does_not_scan_unrelated_history(self):
  with tempfile.TemporaryDirectory() as temp:
   store=SQLiteHybridStore(Path(temp)/'state.db');store.initialize()
   with store.connect() as db:
    db.execute("INSERT INTO hybrid_events(event,provider,model,detail) VALUES('unrelated','groq','a','not JSON')")
    db.execute("INSERT INTO hybrid_events(event,provider,model,detail) VALUES('task_capabilities_evaluated','groq','a',?)",('{"plan":"proof","version":"v1"}',))
    query="SELECT 1 FROM hybrid_events WHERE event='task_capabilities_evaluated' AND provider=? AND model=? AND json_extract(detail,'$.plan')=? AND json_extract(detail,'$.version')=?"
    self.assertIsNotNone(db.execute(query,('groq','a','proof','v1')).fetchone())
    self.assertIsNone(db.execute(query,('groq','a','other','v1')).fetchone())
    plan=' '.join(str(tuple(r)) for r in db.execute('EXPLAIN QUERY PLAN '+query,('groq','a','proof','v1')))
   self.assertIn('hybrid_task_capability_event_lookup',plan)
