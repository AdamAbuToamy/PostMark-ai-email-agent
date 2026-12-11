"""One explicit Linux-to-Windows ownership handoff. Never restart WSL.

Run from an existing Ubuntu shell when WSL's Windows command channel is broken.
Only this project's service is stopped, after live Gmail/model operations finish.
"""
import argparse
from contextlib import ExitStack,closing
import hashlib,json,os,shutil,sqlite3,subprocess,sys,time,uuid
from dataclasses import asdict
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry,checksum
from email_agent.application.snapshot_retention import RetentionLimits
from email_agent.infrastructure.gmail.request_policy import sync_lock,SyncBusyError


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    temp=path.with_suffix('.new');temp.write_text(json.dumps(value,indent=2),encoding='utf-8');temp.chmod(0o600);os.replace(temp,path)


def promote_verified(staged,destination,expected):
    if destination.exists():raise ValueError('Refusing to replace existing native mailbox data')
    if checksum(staged)!=expected:raise ValueError('Restored mailbox checksum mismatch')
    with closing(sqlite3.connect(staged.as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Restored mailbox integrity check failed')
    # Atomic, no-overwrite promotion on the same native volume. Recovery is untouched.
    os.link(staged,destination);staged.unlink()


def reserve(root,owner,timeout=600):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        with ExitStack() as held:
            try:
                for account in ('personal','university'):held.enter_context(sync_lock(account,root/'data'))
            except SyncBusyError:pass
            else:
                with closing(sqlite3.connect(root/'data/email_agent.db',timeout=3)) as db,db:
                    db.execute('BEGIN IMMEDIATE');now=time.time()
                    active=db.execute("SELECT 1 FROM hybrid_attempts WHERE status='running' AND COALESCE(NULLIF(lease_until,0),created_at+120)>? LIMIT 1",(now,)).fetchone()
                    leased=db.execute('SELECT 1 FROM tag_batch_leases WHERE expires>? LIMIT 1',(now,)).fetchone()
                    if not active and not leased:
                        db.execute('DELETE FROM tag_batch_leases WHERE expires<=?',(now,))
                        for account in ('personal','university'):db.execute('INSERT INTO tag_batch_leases VALUES(?,?,?)',(account,owner,now+timeout+300))
                        # Commit the admission fence before systemd; shutdown writes need the DB.
                        db.commit()
                        try:subprocess.run(['systemctl','stop','email-agent-web.service'],check=True)
                        finally:
                            with closing(sqlite3.connect(root/'data/email_agent.db',timeout=3)) as released,released:released.execute('DELETE FROM tag_batch_leases WHERE owner=?',(owner,))
                        return
        time.sleep(1)
    raise TimeoutError('No safe idle handoff window; existing service preserved')



def stream_frozen_export(target,databases,state,limits):
    """Copy only clean, stopped SQLite files; native SQLite validates the copy."""
    from email_agent.infrastructure.database.snapshot_registry import identity
    folder=target/'.runtime/maintenance/offline-transfer'/state['operation']
    folder.mkdir(parents=True,mode=0o700,exist_ok=False)
    manifest=dict(operation=state['operation'],source_fenced=True,limits=asdict(limits),files=[])
    for source in databases:
        with closing(sqlite3.connect(source,timeout=5)) as db:
            checkpoint=db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
            if checkpoint and checkpoint[0]:raise ValueError('Source WAL is still busy')
            if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Source SQLite integrity failed')
        if any(Path(str(source)+suffix).exists() for suffix in ('-wal','-shm','-journal')):raise ValueError('Source SQLite sidecar still exists; transfer refused')
        before=identity(source);partial=folder/(source.name+'.partial');digest=hashlib.sha256()
        with source.open('rb') as incoming,partial.open('xb') as outgoing:
            os.chmod(partial,0o600)
            for chunk in iter(lambda:incoming.read(8*1024**2),b''):
                if shutil.disk_usage(target).free<limits.min_free_bytes+len(chunk):raise ValueError('Transfer reserve exhausted')
                outgoing.write(chunk);digest.update(chunk)
            outgoing.flush();os.fsync(outgoing.fileno())
        if identity(source)!=before:raise ValueError('Stopped source database changed during transfer')
        frozen=folder/source.name;os.link(partial,frozen);partial.unlink()
        manifest['files'].append(dict(name=source.name,relative=str(frozen.relative_to(target)),sha256=digest.hexdigest(),source_identity=before))
        print('Streamed clean SQLite state: '+source.name,flush=True)
    file=folder/'manifest.json';save(file,manifest)
    windows_root=subprocess.check_output(['wslpath','-w',str(target)],text=True).strip()
    windows_manifest=subprocess.check_output(['wslpath','-w',str(file)],text=True).strip()
    helper=windows_root+'\\scripts\\prepare_native_export.py'
    subprocess.run([str(target/'.venv/Scripts/python.exe'),'-X','utf8',helper,'--root',windows_root,'--manifest',windows_manifest],cwd=target,check=True)
    result=json.loads((target/'.runtime/native-export-result.json').read_text(encoding='utf-8'))
    if result.get('operation')!=state['operation'] or result.get('status')!='prepared_and_verified':raise ValueError('Native export did not verify')
    state['captures']=result['captures'];state['status']='verified_export';save(target/'.runtime/migration-transfer.json',state)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--destination',type=Path,required=True);parser.add_argument('--stream-offline',action='store_true')
    args=parser.parse_args();target=args.destination.resolve()
    if os.name!='posix' or not target.is_relative_to(Path('/mnt')):raise ValueError('Run in Ubuntu and choose the prepared native Windows runtime')
    if not (target/'src/email_agent/infrastructure/runtime_host.py').is_file():raise ValueError('Prepare and test the native runtime first')
    if (target/'.runtime/migration-ready.json').exists():raise ValueError('A runtime handoff already exists; do not overwrite its authority')
    # Verify the one service being replaced belongs to this exact project.
    directory=subprocess.check_output(['systemctl','show','email-agent-web.service','-p','WorkingDirectory','--value'],text=True).strip()
    if Path(directory).resolve()!=ROOT:raise ValueError('Service does not belong to this project')
    if list((target/'data').glob('*.db')):raise ValueError('Native data already exists; refuse a second handoff')
    databases=list((ROOT/'data').glob('*.db'));size=sum(p.stat().st_size for p in databases)
    available=shutil.disk_usage(target).free
    if available<size*2+2*1024**3:raise ValueError('Need two verified database sets plus 2 GiB free; no deletion or restart performed')
    was_enabled=subprocess.run(['systemctl','is-enabled','--quiet','email-agent-web.service']).returncode==0
    operation='native-handoff-'+uuid.uuid4().hex;state=dict(operation=operation,status='waiting_for_idle',source=str(ROOT),destination=str(target),bytes=size,free_bytes=available,started_at=time.time(),captures=[])
    status=target/'.runtime/migration-transfer.json';save(status,state)
    print('Waiting for a safe idle boundary; other WSL sessions remain running.',flush=True)
    timers=('email-agent-organizer.timer','email-agent-sync.timer')
    timer_active={name:subprocess.run(['systemctl','is-active','--quiet',name]).returncode==0 for name in timers}
    timer_enabled={name:subprocess.run(['systemctl','is-enabled','--quiet',name]).returncode==0 for name in timers}
    for name in timers:subprocess.run(['systemctl','stop',name],check=True)
    try:
        deadline=time.monotonic()+600
        while any(subprocess.check_output(['systemctl','show',name,'-p','ActiveState','--value'],text=True).strip() in ('active','activating') for name in ('email-agent-organizer.service','email-agent-sync.service')):
            if time.monotonic()>=deadline:raise TimeoutError('Existing bounded Gmail job has not finished; no session was cancelled')
            time.sleep(2)
        reserve(ROOT,operation)
    except BaseException:
        for name,active in timer_active.items():
            if active:subprocess.run(['systemctl','start',name],check=True)
        raise
    state['status']='source_stopped';save(status,state)
    # Explicit task-local bounded capacity exception for a 5+ GiB live mailbox.
    # Default retention/staging limits and all historical recovery remain unchanged.
    existing=sum(p.stat().st_size for p in (target/'.runtime/maintenance').rglob('*') if p.is_file() and not p.is_symlink())
    limits=RetentionLimits(max_bytes=existing+size*2+512*1024**2,min_free_bytes=2*1024**3,max_completed_bytes=size+512*1024**2)
    export_operation=operation+':verified-export'
    records=[]
    registry=SnapshotRegistry(target,limits=limits)
    try:
        for process in Path('/proc').iterdir():
            if not process.name.isdigit() or int(process.name)==os.getpid():continue
            try:
                for handle in (process/'fd').iterdir():
                    try:reference=os.readlink(handle)
                    except FileNotFoundError:continue
                    if reference.startswith(str(ROOT/'data')+'/') and ('.db' in reference):raise ValueError('Another project database process is still active; its session was preserved')
            except FileNotFoundError:continue
        (target/'data').mkdir(exist_ok=True)
        if args.stream_offline:
            subprocess.run(['systemctl','disable','email-agent-web.service',*timers],check=True)
            stream_frozen_export(target,databases,state,limits)
        else:
            for source in databases:
                print('Capturing committed SQLite state: '+source.name,flush=True)
                record=registry.capture(source,'native-runtime-migration',export_operation);state['captures'].append(record['id']);records.append(record);save(status,state)
            # This operation is the verified immutable export, distinct from host activation.
            registry.finalize(state['captures']);state['status']='verified_export';save(status,state)
            for record in records:registry.archive(record['id'])
            env=dict(os.environ,PYTHONPATH=str(ROOT/'src'),EMAIL_AGENT_SNAPSHOT_MAX_BYTES=str(limits.max_bytes),EMAIL_AGENT_SNAPSHOT_MIN_FREE_BYTES=str(limits.min_free_bytes),EMAIL_AGENT_SNAPSHOT_MAX_COMPLETED_BYTES=str(limits.max_completed_bytes))
            for record,source in zip(records,databases):
                staged=target/'.runtime/maintenance/native-promotion'/operation/source.name
                subprocess.run([sys.executable,str(ROOT/'scripts/snapshot_storage.py'),'restore','--project',str(target),'--id',record['id'],'--output',str(staged)],env=env,check=True)
                promote_verified(staged,target/'data'/source.name,record['sha256'])
        for name in ('tokens','data/hybrid-secrets'):
            source=ROOT/name
            if source.exists():
                for item in source.rglob('*'):
                    if item.is_symlink():raise ValueError('Credential migration refuses symlinks')
                shutil.copytree(source,target/name,dirs_exist_ok=True,ignore=shutil.ignore_patterns('*.lock'))
        gate=ROOT/'data/gmail-requests.lock'
        if gate.is_file():shutil.copyfile(gate,target/'data/gmail-requests.lock')
        for name in ('credentials.json','token.json','.env'):
            source=ROOT/name
            if source.exists():
                if source.is_symlink():raise ValueError('Credential migration refuses symlinks')
                shutil.copyfile(source,target/name)
        from email_agent.infrastructure.runtime_credentials import materialize_provider_environment
        materialize_provider_environment(ROOT,target)
        # No settings or consent records are reset. Old installation stays intact.
        subprocess.run(['systemctl','disable','email-agent-web.service',*timers],check=True)
        ready=dict(status='verified',migration_id=operation,recovery_operation=export_operation,source=str(ROOT),linux_destination=str(target),created_at=time.time(),databases=[p.name for p in databases],captures=state['captures'],background_jobs=[name for name,unit in (('organizer','email-agent-organizer.timer'),('sync','email-agent-sync.timer')) if timer_active[unit]])
        state['status']='native_authority_transferred';save(status,state);save(target/'.runtime/migration-ready.json',ready)
        # The native host writes an acknowledgement; Linux localhost may be NAT-isolated.
        deadline=time.monotonic()+240;healthy=False
        while time.monotonic()<deadline:
            try:
                receipt=json.loads((target/'.runtime/host-status.json').read_text(encoding='utf-8'))
                healthy=receipt.get('migration_id')==operation and receipt.get('state')=='running' and receipt.get('health',{}).get('runtime')=='Windows'
            except (OSError,ValueError):pass
            if healthy:break
            time.sleep(2)
        if not healthy:raise TimeoutError('Native runtime owns the data but has not acknowledged health; preserve both installations and use native host logs. Do not restart the stale source writer.')
        state.update(status='activated_and_verified',finished_at=time.time());save(status,state);print('Native Windows runtime verified. Existing mail, classification and grants preserved.',flush=True)
    except BaseException as error:
        state.update(error_type=type(error).__name__,error=str(error));save(status,state)
        if not (target/'.runtime/migration-ready.json').exists():
            if was_enabled:subprocess.run(['systemctl','enable','email-agent-web.service'],check=True)
            subprocess.run(['systemctl','start','email-agent-web.service'],check=True)
            for name,active in timer_active.items():
                subprocess.run(['systemctl','enable' if timer_enabled[name] else 'disable',name],check=True)
                if active:subprocess.run(['systemctl','start',name],check=True)
        raise


if __name__=='__main__':main()
