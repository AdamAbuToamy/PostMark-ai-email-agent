"""Restart only Email Agent after Gmail operations AND AI consumers are idle."""
from contextlib import ExitStack, closing
from pathlib import Path
import argparse
import json
import sqlite3
import subprocess
import sys
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from email_agent.infrastructure.gmail.request_policy import sync_lock, SyncBusyError


def has_active_ai_work(db, now):
    # A returned wire response can still be undergoing validation/publication.
    # The batch lease spans that consumer phase; inference leases alone do not.
    if db.execute("SELECT 1 FROM hybrid_attempts WHERE status='running' AND COALESCE(NULLIF(lease_until,0),created_at+120)>? LIMIT 1", (now,)).fetchone():
        return True
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tag_batch_leases'").fetchone()
    return bool(exists and db.execute('SELECT 1 FROM tag_batch_leases WHERE expires>? LIMIT 1', (now,)).fetchone())



def reserve_idle_window(db, now, owner, expires):
    """Atomically prevent another tag consumer entering after the idle check."""
    with db:
        db.execute('BEGIN IMMEDIATE')
        policies={r[0] for r in db.execute('SELECT account_id FROM tag_pipeline_policy WHERE enabled=1')}
        if not {'personal','university'}<=policies:
            raise RuntimeError('Current service preserved: both account pipelines must support the deployment lease')
        if has_active_ai_work(db,now) or db.execute('SELECT 1 FROM tag_batch_leases LIMIT 1').fetchone():
            return False
        db.executemany('INSERT INTO tag_batch_leases(account_id,owner,expires) VALUES(?,?,?)',
            [(account,owner,expires) for account in ('personal','university')])
        return True


def release_idle_window(db,owner):
    with db:db.execute('DELETE FROM tag_batch_leases WHERE owner=?',(owner,))


def reserve_drain_slots(db,now,owner,expires):
    """Reserve only idle accounts; live consumers keep their lease until done."""
    with db:
        db.execute('BEGIN IMMEDIATE')
        policies={r[0] for r in db.execute('SELECT account_id FROM tag_pipeline_policy WHERE enabled=1')}
        if not {'personal','university'}<=policies:raise RuntimeError('Current service preserved: unsupported deployment admission')
        for account in ('personal','university'):
            lease=db.execute('SELECT owner FROM tag_batch_leases WHERE account_id=?',(account,)).fetchone()
            if lease:
                if lease[0]==owner:db.execute('UPDATE tag_batch_leases SET expires=? WHERE account_id=? AND owner=?',(expires,account,owner))
                continue
            running=db.execute("SELECT 1 FROM hybrid_attempts WHERE account_id=? AND status='running' AND COALESCE(NULLIF(lease_until,0),created_at+120)>? LIMIT 1",(account,now)).fetchone()
            if not running:db.execute('INSERT INTO tag_batch_leases VALUES(?,?,?)',(account,owner,expires))
        owned=db.execute('SELECT COUNT(*) FROM tag_batch_leases WHERE account_id IN (?,?) AND owner=?',('personal','university',owner)).fetchone()[0]
        running=db.execute("SELECT 1 FROM hybrid_attempts WHERE status='running' AND COALESCE(NULLIF(lease_until,0),created_at+120)>? LIMIT 1",(now,)).fetchone()
        return owned==2 and not running


def restart_when_idle(root=ROOT, timeout=600, before_restart=None, after_ready=None,drain=False):
    deadline=time.monotonic()+timeout
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    owner='maintenance:'+uuid.uuid4().hex
    try:
        while time.monotonic()<deadline:
            with ExitStack() as locks:
                try:
                    for account in ('personal','university'):locks.enter_context(sync_lock(account,root/'data'))
                except SyncBusyError:
                    # A sync may start between partial drain turns. Do not
                    # hold an idle AI account while waiting for unrelated I/O.
                    with closing(sqlite3.connect(root/'data/email_agent.db',timeout=3)) as db:
                        release_idle_window(db,owner)
                else:
                    with closing(sqlite3.connect(root/'data/email_agent.db',timeout=3)) as db:
                        reserve=reserve_drain_slots if drain else reserve_idle_window
                        reserved=reserve(db,time.time(),owner,time.time()+timeout+120)
                    if reserved:
                        if before_restart:before_restart()
                        subprocess.run(['/usr/bin/systemctl','restart','email-agent-web.service'],check=True)
                        ready_until=time.monotonic()+120
                        while time.monotonic()<ready_until:
                            try:
                                with opener.open('http://127.0.0.1:8000/api/health',timeout=2) as response:ready=json.load(response).get('status')=='ok'
                            except (OSError,ValueError):ready=False
                            if ready:
                                if after_ready:after_ready()
                                subprocess.run(['/usr/bin/systemctl','show','email-agent-web.service','-p','MainPID','-p','ActiveState','-p','ExecMainStartTimestamp'],check=True)
                                return
                            time.sleep(.5)
                        raise RuntimeError('Web readiness was not verified within 120 seconds')
            time.sleep(.25)
        raise RuntimeError('Current service preserved: no idle Gmail/AI consumer window')
    finally:
        with closing(sqlite3.connect(root/'data/email_agent.db',timeout=3)) as db:release_idle_window(db,owner)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--timeout', type=int, default=600)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 1800:
        parser.error('timeout must be between 1 and 1800 seconds')
    restart_when_idle(timeout=args.timeout)
