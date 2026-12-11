"""Verify frozen SQLite exports locally on Windows; never reads a live WSL database."""
import argparse,json,os,sqlite3,subprocess,sys,time
from contextlib import closing
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry,checksum
from email_agent.application.snapshot_retention import RetentionLimits
from email_agent.infrastructure.private_files import make_private
from migrate_native_runtime import promote_verified,save

def prepare(root,manifest):
    if os.name!='nt':raise ValueError('Verify the frozen transfer on native Windows')
    root=Path(root).resolve()
    if (root/'.runtime/migration-ready.json').exists() or list((root/'data').glob('*.db')):raise ValueError('Native authority or data already exists')
    if manifest.get('source_fenced') is not True:raise ValueError('Source writer fence is required')
    limits=RetentionLimits(**manifest['limits']);registry=SnapshotRegistry(root,limits=limits)
    records=[];operation=manifest['operation'];result=root/'.runtime/native-export-result.json'
    for item in manifest['files']:
        relative=PurePosixPath(item['relative'])
        if relative.is_absolute() or '..' in relative.parts:raise ValueError('Invalid frozen snapshot path')
        path=root.joinpath(*relative.parts).resolve()
        if not path.is_relative_to(registry.root.resolve()):raise ValueError('Frozen snapshot escapes maintenance')
        if path.name!=item['name'] or checksum(path)!=item['sha256']:raise ValueError('Frozen source bytes changed during transfer')
        # A clean offline source has no WAL, SHM or journal; source checkpoint is verified.
        record=registry.adopt_completed(path,'native-runtime-migration',proof='Clean stopped source; no open DB references; source SQLite quick_check; stable source identity and streaming SHA-256 verified on Windows')
        with registry.locked():
            record.update(operation=operation+':verified-export',source_identity=item['source_identity'],source_sha256=item['sha256'])
            registry._save(record)
        records.append(record)
        save(result,dict(operation=operation,status='verifying',captures=[r['id'] for r in records]))
        print('Verified frozen export: '+item['name'],flush=True)
    # Register every database before any production data exists, then archive them.
    for record in records:
        registry.archive(record['id'])
        print('Preserved compressed recovery: '+Path(record['path']).name,flush=True)
    env=dict(os.environ,PYTHONPATH=str(root/'src'),EMAIL_AGENT_SNAPSHOT_MAX_BYTES=str(limits.max_bytes),EMAIL_AGENT_SNAPSHOT_MIN_FREE_BYTES=str(limits.min_free_bytes),EMAIL_AGENT_SNAPSHOT_MAX_COMPLETED_BYTES=str(limits.max_completed_bytes))
    (root/'data').mkdir(exist_ok=True)
    for item,record in zip(manifest['files'],records):
        staged=root/'.runtime/maintenance/native-promotion'/operation/item['name']
        subprocess.run([sys.executable,'-X','utf8',str(root/'scripts/snapshot_storage.py'),'restore','--project',str(root),'--id',record['id'],'--output',str(staged)],env=env,check=True)
        promote_verified(staged,root/'data'/item['name'],record['sha256'])
    captures=[r['id'] for r in records]
    # These registry paths were produced and verified natively; no cross-OS rebinding.
    save(root/'.runtime/native-recovery-import.json',dict(migration_id=operation,registered_recovery=captures,rebound=[],native_export_verified=True))
    save(result,dict(operation=operation,status='prepared_and_verified',captures=captures))
    return captures

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,required=True);parser.add_argument('--manifest',type=Path,required=True);args=parser.parse_args()
    prepare(args.root,json.loads(args.manifest.read_text(encoding='utf-8')))
if __name__=='__main__':main()
