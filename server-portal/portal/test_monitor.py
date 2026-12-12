import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import time
from unittest.mock import patch
from django.core.management import call_command
from django.test import TestCase, override_settings
from .monitor import snapshot
from .origins import exact_origin


class MonitorTests(TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.token='a'*64
        (self.root/'monitor-token.sha256').write_text(hashlib.sha256(self.token.encode()).hexdigest())
        self.override=override_settings(STATE=self.root,MONITOR_DATABASE=self.root/'mail.db',ALLOWED_HOSTS=['testserver'])
        self.override.enable();self.addCleanup(self.override.disable)

    def test_monitor_credential_is_read_only_and_revocable(self):
        self.assertEqual(self.client.get('/monitor/status').status_code,401)
        with patch('portal.monitor.snapshot',return_value={'state':'idle','active':[]}):
            self.assertEqual(self.client.get('/monitor/status',HTTP_AUTHORIZATION='Bearer '+self.token).status_code,200)
        self.assertEqual(self.client.get('/auth/verify',HTTP_AUTHORIZATION='Bearer '+self.token).status_code,401)
        self.assertEqual(self.client.post('/monitor/status',HTTP_AUTHORIZATION='Bearer '+self.token).status_code,405)
        out=io.StringIO();call_command('monitor_token',issue_to_pipe=True,stdout=out)
        self.assertEqual(len(out.getvalue().strip()),64)
        self.assertEqual(self.client.get('/monitor/status',HTTP_AUTHORIZATION='Bearer '+self.token).status_code,401)

    def test_unavailable_status_is_never_reported_as_stopped(self):
        with patch('portal.monitor.backend_authorization',return_value='fixture'),patch('portal.monitor.build_opener') as op:
            op.return_value.open.side_effect=OSError()
            self.assertEqual(snapshot()['state'],'unreachable')

    def test_actual_lease_and_heartbeat_distinguish_running_idle_and_stopped(self):
        now=time.time()
        with sqlite3.connect(self.root/'mail.db') as db:
            db.execute('CREATE TABLE hybrid_attempts(id INTEGER PRIMARY KEY,account_id TEXT,provider TEXT,model TEXT,created_at REAL,lease_until REAL,status TEXT)')
            db.execute('CREATE TABLE hybrid_providers(provider TEXT,enabled INTEGER)')
            db.execute('CREATE TABLE hybrid_account_providers(provider TEXT,account_id TEXT,enabled INTEGER)')
            db.execute("INSERT INTO hybrid_providers VALUES('fixture',1)")
            db.execute("INSERT INTO hybrid_account_providers VALUES('fixture','personal',1)")
            db.execute("INSERT INTO hybrid_attempts VALUES(1,'personal','fixture','model',?,?, 'running')",(now,now+60))
        def feed(state='running',stamp=now):
            return io.BytesIO(json.dumps({'observed_at':time.time(),'workers':{'provider:fixture':{'state':state,'heartbeat_at':stamp,'started_at':now-10},'provider:disabled':{'state':'running','heartbeat_at':now,'started_at':now-10}}}).encode())
        with patch('portal.monitor.backend_authorization',return_value='fixture'),patch('portal.monitor.build_opener') as op:
            op.return_value.open.return_value=feed()
            value=snapshot();self.assertEqual(value['state'],'running');self.assertEqual(value['active'][0]['model'],'model')
            with sqlite3.connect(self.root/'mail.db') as db:db.execute('UPDATE hybrid_attempts SET created_at=?',(now-100,))
            op.return_value.open.return_value=feed();self.assertEqual(snapshot()['state'],'idle')
            with sqlite3.connect(self.root/'mail.db') as db:db.execute('UPDATE hybrid_attempts SET lease_until=0')
            op.return_value.open.return_value=feed();self.assertEqual(snapshot()['state'],'idle')
            op.return_value.open.return_value=feed(stamp=now-1000);self.assertEqual(snapshot()['state'],'unreachable')
            # A disabled but healthy lane must not mask a stalled enabled lane.
            op.return_value.open.return_value=feed(stamp=now-1000);self.assertEqual(snapshot()['state'],'unreachable')
            op.return_value.open.return_value=feed('stopped');self.assertEqual(snapshot()['state'],'stopped')


class ExactOriginsTests(TestCase):
    def test_wildcards_and_untrusted_origin_forms_are_rejected(self):
        for value in ('http://*.local','http://.example.com','http://adamserver/path','http://user@adamserver','http://adamserver:99999','http://adam server'):
            with self.subTest(value=value),self.assertRaises(ValueError):exact_origin(value)
        self.assertEqual(exact_origin('http://192.168.10.97')[1],'192.168.10.97')
