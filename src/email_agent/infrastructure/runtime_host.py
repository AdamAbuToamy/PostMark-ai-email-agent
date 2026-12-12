"""One supervised native runtime; no dependency on WSL or an open terminal."""
import argparse
from contextlib import ExitStack
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
import uuid
from email_agent.application.runtime_recovery import RecoveryPolicy
from email_agent.infrastructure import file_lock
from email_agent.infrastructure.private_files import make_private


def report(path,value):
    # A diagnostic checkpoint must never take down a healthy runtime. Keep the
    # previous atomic status if storage is temporarily unavailable.
    try:
        temp=path.with_suffix('.new');temp.write_text(json.dumps(value),encoding='utf-8');make_private(temp);os.replace(temp,path)
        return True
    except OSError as exc:
        logging.getLogger('postmark.host').warning('Status checkpoint deferred (%s); supervision continues',type(exc).__name__)
        return False


def probe(port):
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://127.0.0.1:{port}/api/runtime/health',timeout=3) as response:return json.load(response)
    except (OSError,ValueError):return None


def may_stop(root):
    """Caller holds Gmail locks until the owned process is stopped. Fail closed."""
    db=sqlite3.connect((root/'data/email_agent.db').as_uri()+'?mode=ro',uri=True,timeout=1)
    try:
        now=time.time()
        if db.execute("SELECT 1 FROM hybrid_attempts WHERE status='running' AND COALESCE(NULLIF(lease_until,0),created_at+120)>? LIMIT 1",(now,)).fetchone():return False
        return not db.execute('SELECT 1 FROM tag_batch_leases WHERE expires>? LIMIT 1',(now,)).fetchone()
    finally:db.close()


def reserve_stop(root,owner):
    """Fence new tag batches in the same transaction as the idle observation."""
    db=sqlite3.connect(root/'data/email_agent.db',timeout=1)
    try:
        with db:
            db.execute('BEGIN IMMEDIATE');now=time.time()
            if db.execute("SELECT 1 FROM hybrid_attempts WHERE status='running' AND COALESCE(NULLIF(lease_until,0),created_at+120)>? LIMIT 1",(now,)).fetchone():return False
            if db.execute('SELECT 1 FROM tag_batch_leases WHERE expires>? LIMIT 1',(now,)).fetchone():return False
            db.execute('DELETE FROM tag_batch_leases WHERE expires<=?',(now,))
            for account in ('personal','university'):db.execute('INSERT INTO tag_batch_leases(account_id,owner,expires) VALUES(?,?,?)',(account,owner,now+120))
        return True
    finally:db.close()


def release_stop(root,owner):
    db=sqlite3.connect(root/'data/email_agent.db',timeout=1)
    try:
        with db:db.execute('DELETE FROM tag_batch_leases WHERE owner=?',(owner,))
    finally:db.close()


def stop_idle(child,root):
    from email_agent.infrastructure.gmail.request_policy import sync_lock,SyncBusyError
    try:
        with ExitStack() as locks:
            for account in ('personal','university'):locks.enter_context(sync_lock(account,root/'data'))
            owner='native-recovery:'+uuid.uuid4().hex
            if not reserve_stop(root,owner):return False
            try:
                return _stop_owned_process(child)
            finally:release_stop(root,owner)
    except (SyncBusyError,sqlite3.Error,OSError):return False


def _stop_owned_process(child):
    if os.name=='nt':
        # The Windows venv redirector can own the real Python process.
        # Stop only this owned subtree, after Gmail/model admission checks.
        import psutil
        try:owner=psutil.Process(child.pid);owned=owner.children(recursive=True)+[owner]
        except psutil.NoSuchProcess:owned=[]
        for process in reversed(owned):
            try:process.terminate()
            except psutil.NoSuchProcess:pass
        _,remaining=psutil.wait_procs(owned,timeout=20)
        for process in remaining:
            try:process.kill()
            except psutil.NoSuchProcess:pass
        child.wait(timeout=10)
    else:
        child.terminate()
        try:child.wait(timeout=20)
        except subprocess.TimeoutExpired:child.kill();child.wait(timeout=10)
    return True

def command(root,port):
    return [sys.executable,'-X','utf8','-m','uvicorn','email_agent.api.app:app','--host','127.0.0.1','--port',str(port),'--workers','1','--no-access-log']


def run(root,port):
    root=root.resolve()
    if root.drive.startswith('\\') or str(root).startswith('\\'):raise ValueError('Runtime must use a local disk, not a WSL/network share')
    from email_agent.infrastructure.runtime_storage import repair_storage_junctions
    repair_storage_junctions(root)
    from email_agent.infrastructure.runtime_drain import resume_storage_drain
    maintenance=root/'.runtime';maintenance.mkdir(parents=True,exist_ok=True);make_private(maintenance)
    log=logging.getLogger('postmark.host');log.setLevel(logging.INFO)
    handler=RotatingFileHandler(maintenance/'host.log',maxBytes=1024**2,backupCount=3,encoding='utf-8');log.addHandler(handler)
    backend=logging.getLogger('postmark.backend');backend.setLevel(logging.INFO)
    backend_handler=RotatingFileHandler(maintenance/'backend.log',maxBytes=5*1024**2,backupCount=2,encoding='utf-8');backend.addHandler(backend_handler)
    def pump(stream):
        for line in iter(lambda:stream.readline(65536),b''):backend.info('%s',line.decode('utf-8',errors='replace').rstrip())
        stream.close()
    with (maintenance/'host.lock').open('a+') as lock:
        try:file_lock.flock(lock,file_lock.LOCK_EX|file_lock.LOCK_NB)
        except BlockingIOError:
            log.removeHandler(handler);handler.close();backend.removeHandler(backend_handler);backend_handler.close();return
        child=None;restarts=0;pump_thread=None;jobs=None;recovery_imported=False
        def stopping(*_):raise KeyboardInterrupt
        previous_signal=signal.signal(signal.SIGTERM,stopping)
        try:
            # A duplicate launcher must not undo a migration's admission drain.
            resume_storage_drain(root)
            while True:
                if (maintenance/'server-handoff.json').exists():
                    report(maintenance/'host-status.json',dict(state='server_handoff',at=time.time()))
                    time.sleep(5);continue
                marker=maintenance/'migration-ready.json'
                if not marker.exists():
                    report(maintenance/'host-status.json',dict(state='waiting_for_verified_migration',at=time.time()));time.sleep(5);continue
                receipt=json.loads(marker.read_text(encoding='utf-8'))
                if receipt.get('status')!='verified' or not all((root/'data'/name).is_file() for name in ('email_agent.db','categories.db')):raise ValueError('Verified existing mailbox data is required; refusing an empty replacement')
                if jobs is None:
                    from email_agent.infrastructure.runtime_jobs import PeriodicWorkers
                    def job_output(stream):
                        import threading
                        threading.Thread(target=pump,args=(stream,),daemon=True,name='postmark-job-log').start()
                    jobs=PeriodicWorkers(root,receipt.get('background_jobs',[]),job_output)
                # Never bind over an existing server or start a second installation.
                import socket
                with socket.socket() as check:
                    occupied=check.connect_ex(('127.0.0.1',port))==0
                if occupied:
                    report(maintenance/'host-status.json',dict(state='waiting_for_port_handoff',migration_id=receipt.get('migration_id'),at=time.time()))
                    time.sleep(5);continue
                env=dict(os.environ,EMAIL_AGENT_PROJECT_ROOT=str(root),PYTHONPATH=str(root/'src'),PYTHONUTF8='1')
                flags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP if os.name=='nt' else 0
                child=subprocess.Popen(command(root,port),cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=flags)
                import threading
                pump_thread=threading.Thread(target=pump,args=(child.stdout,),daemon=True,name='postmark-log');pump_thread.start()
                started=time.time();policy=RecoveryPolicy();log.info('Started owned backend pid=%s',child.pid)
                while child.poll() is None:
                    state=probe(port);now=time.time()
                    try:jobs.tick(now,bool(state))
                    except OSError as exc:log.warning('Background worker checkpoint/start deferred (%s); supervision continues',type(exc).__name__)
                    if os.name=='nt' and not recovery_imported:
                        try:
                            from email_agent.infrastructure.database.native_snapshot_handoff import import_recovery
                            recovery_imported=import_recovery(root)
                        except (OSError,ValueError,KeyError,sqlite3.Error):log.warning('Recovery path audit deferred; no snapshot was deleted')
                    report(maintenance/'host-status.json',dict(state='running' if state else 'starting_or_reconnecting',migration_id=receipt.get('migration_id'),backend_pid=child.pid,restarts=restarts,at=now,health=state))
                    if policy.restart_required(now,started,state) and stop_idle(child,root):
                        log.warning('Recovered unresponsive owned backend after safe idle checks');break
                    time.sleep(10)
                restarts+=1;log.warning('Owned backend exited; retry %s',restarts)
                time.sleep(min(60,2**min(restarts,6)))
        except KeyboardInterrupt:
            # A manual host stop never force-cancels an active Gmail/model operation.
            if child and child.poll() is None:
                while not stop_idle(child,root):time.sleep(2)
        except Exception:
            if child and child.poll() is None:
                while not stop_idle(child,root):time.sleep(2)
            raise
        finally:
            if jobs:jobs.finish()
            file_lock.flock(lock,file_lock.LOCK_UN)
            if pump_thread:pump_thread.join(timeout=1)
            signal.signal(signal.SIGTERM,previous_signal)
            log.removeHandler(handler);handler.close();backend.removeHandler(backend_handler);backend_handler.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,required=True);parser.add_argument('--port',type=int,default=8000)
    args=parser.parse_args()
    if not 1024<=args.port<=65535:parser.error('Use an unprivileged local port')
    run(args.root,args.port)


if __name__=='__main__':main()
