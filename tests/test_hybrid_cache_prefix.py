import sqlite3
import tempfile
import unittest
from contextlib import contextmanager,closing
from pathlib import Path
from types import SimpleNamespace

from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore


class HybridCachePrefixTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=SQLiteHybridStore(Path(self.tmp.name)/'cache.db')
        self.model=SimpleNamespace(provider='groq',model='m',fingerprint='fp')
        with self.store.connect() as d:
            d.executescript('''CREATE TABLE hybrid_attempts(id INTEGER PRIMARY KEY,account_id,provider,model,task_key TEXT,status,usage DEFAULT '{}',seconds DEFAULT 1,UNIQUE(account_id,provider,model,task_key));
                CREATE TABLE hybrid_responses(attempt_id INTEGER PRIMARY KEY,response);''')

    def add(self,id,key,response,account='personal',provider='groq',status='done'):
        with self.store.connect() as d:
            d.execute('INSERT INTO hybrid_attempts(id,account_id,provider,model,task_key,status) VALUES(?,?,?,?,?,?)',(id,account,provider,'m',key,status))
            d.execute('INSERT INTO hybrid_responses VALUES(?,?)',(id,response))

    def test_prefix_range_keeps_exact_legacy_identity_and_newest_success(self):
        prefix='task-עברית-é:model:fp:credential:'
        self.add(1,prefix+'1','old');self.add(2,prefix+'2#retry1','new')
        self.add(3,prefix+'3','failed',status='failed')
        self.add(4,'task-עברית-é-extra:model:fp:credential:1','neighbor')
        self.add(5,prefix[:-1]+';1','upper neighbor')
        self.add(6,prefix+'4','other account',account='university')
        self.add(7,prefix+'5','other provider',provider='zai')
        self.add(8,'task-עברית-é:model:fp-other:credential:1','other fingerprint')
        with self.store.connect() as d:
            old=d.execute("SELECT r.response FROM hybrid_attempts a JOIN hybrid_responses r ON r.attempt_id=a.id WHERE account_id=? AND provider=? AND model=? AND substr(task_key,1,?)=? AND status='done' ORDER BY a.id DESC LIMIT 1",('personal','groq','m',len(prefix),prefix)).fetchone()[0]
        self.assertEqual(old,'new');self.assertEqual(self.store.saved_result('personal',self.model,'task-עברית-é').text,old)
        self.assertEqual(self.store.saved_result('university',self.model,'task-עברית-é').text,'other account')
        self.assertIsNone(self.store.saved_result('personal',self.model,'TASK-עברית-é'))

    def test_cache_miss_does_not_scan_unrelated_history(self):
        for n in range(300):self.add(n+1,f'old-{n}:model:fp:credential:1','cached')
        with self.store.connect() as d:
            d.execute('CREATE INDEX hybrid_active_attempt ON hybrid_attempts(status)')
        original=self.store.connect
        @contextmanager
        def bounded():
            with original() as d:
                steps=[0]
                def progress():steps[0]+=1;return int(steps[0]>10)
                d.set_progress_handler(progress,100)
                yield d
        self.store.connect=bounded
        self.assertIsNone(self.store.saved_result('personal',self.model,'missing'))


if __name__=='__main__':unittest.main()
