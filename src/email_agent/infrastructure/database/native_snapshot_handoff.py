"""Rebind verified handoff recovery paths/identities after crossing OS boundaries."""
import json
from pathlib import Path,PurePosixPath
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry,checksum,identity
from email_agent.infrastructure.private_files import make_private


def import_recovery(root):
    root=Path(root).resolve();status=root/'.runtime/migration-transfer.json';receipt=root/'.runtime/migration-ready.json'
    if not status.exists() or not receipt.exists():return False
    transfer=json.loads(status.read_text(encoding='utf-8'));ready=json.loads(receipt.read_text(encoding='utf-8'))
    if transfer.get('status')!='activated_and_verified' or transfer.get('operation')!=ready.get('migration_id'):return False
    proof=root/'.runtime/native-recovery-import.json'
    if proof.exists():
        if json.loads(proof.read_text(encoding='utf-8')).get('migration_id')==ready['migration_id']:return True
        raise ValueError('Recovery import belongs to another handoff')
    origin=PurePosixPath(ready['linux_destination']);registry=SnapshotRegistry(root);changed=[]
    def target(value):
        relative=PurePosixPath(value).relative_to(origin)
        if '..' in relative.parts:raise ValueError('Recovery path escapes handoff')
        path=root.joinpath(*relative.parts).resolve()
        if not path.is_relative_to(registry.root.resolve()):raise ValueError('Recovery path is outside maintenance')
        return path
    with registry.locked():
        for key in ready['captures']:
            record=json.loads((registry.index/(key+'.json')).read_text(encoding='utf-8'))
            if record['id']!=key or record.get('operation')!=ready.get('recovery_operation',ready['migration_id']) or not record.get('verified'):raise ValueError('Unverified recovery is protected')
            if record.get('native_handoff_import')==ready['migration_id']:continue
            before=dict(record);raw=target(record['path']);record['path']=str(raw)
            if record.get('archive'):record['archive']=str(target(record['archive']))
            if record.get('archive_verified'):
                archive=target(before['archive'])
                if checksum(archive,True)!=record['sha256']:raise ValueError('Recovery archive content changed')
                record.update(archive=str(archive),archive_identity=identity(archive))
            if raw.exists():
                if checksum(raw)!=record['sha256']:raise ValueError('Raw recovery content changed')
                record['identity']=identity(raw)
            elif not record.get('archive_verified'):raise ValueError('No authoritative recovery remains')
            record.update(native_handoff_import=ready['migration_id'],foreign_recovery_identity=dict(path=before['path'],identity=before['identity'],archive_identity=before.get('archive_identity')))
            registry._save(record);changed.append(key)
        temp=proof.with_suffix('.new');temp.write_text(json.dumps(dict(migration_id=ready['migration_id'],registered_recovery=ready['captures'],rebound=changed)),encoding='utf-8');make_private(temp);temp.replace(proof)
    return True
