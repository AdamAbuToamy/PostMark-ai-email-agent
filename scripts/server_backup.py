"""Stopped-service backup and restore-to-new-directory; never overwrite production."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from email_agent.infrastructure.runtime_paths import project_root
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry, checksum


def backup(root):
    registry = SnapshotRegistry(root)
    operation = 'server-backup-' + uuid.uuid4().hex
    staging = registry.root / 'server-backups' / operation
    staging.mkdir(mode=0o700, parents=True)
    captures = []
    manifest = {'version': 1, 'databases': [], 'files': {}}
    # The operator stops the service first for a consistent multi-DB/mail-token
    # boundary. SQLite backup APIs still include any committed WAL pages.
    for source in sorted((root / 'data').rglob('*')):
        if source.is_symlink():
            raise ValueError('Symlinked data requires an explicit migration')
        if not source.is_file():
            continue
        relative = source.relative_to(root)
        with source.open('rb') as stream:
            sqlite = stream.read(16) == b'SQLite format 3\x00'
        if sqlite:
            record = registry.capture(source, 'server-deployment', operation,
                destination=staging / 'databases' / (uuid.uuid4().hex + '.db'))
            captures.append(record)
            manifest['databases'].append({'target': relative.as_posix(),
                'source': Path(record['path']).relative_to(staging).as_posix(), 'sha256': record['sha256']})
        elif not source.name.endswith(('-wal', '-shm', '-journal')):
            target = staging / relative
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copy2(source, target)
            os.chmod(target, 0o600)
    for folder in ('tokens',):
        if (root / folder).exists():
            if (root / folder).is_symlink() or any(path.is_symlink() for path in (root / folder).rglob('*')):
                raise ValueError('Symlinked credentials require an explicit migration')
            shutil.copytree(root / folder, staging / folder)
    if (root / 'credentials.json').is_file():
        (staging / 'config').mkdir(mode=0o700, exist_ok=True)
        shutil.copy2(root / 'credentials.json', staging / 'config/credentials.json')
    for path in staging.rglob('*'):
        if path.is_file():
            if path.is_symlink():
                raise ValueError('Credential symlinks are not backup inputs')
            os.chmod(path, 0o600)
            manifest['files'][path.relative_to(staging).as_posix()] = checksum(path)
    (staging / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    registry.capacity(sum(p.stat().st_size for p in staging.rglob('*') if p.is_file()))
    archive = staging.with_suffix('.tar.gz')
    with tarfile.open(archive, 'x:gz') as tar:
        tar.add(staging, arcname='backup', recursive=True)
    os.chmod(archive, 0o600)
    with tarfile.open(archive) as tar:
        assert tar.getmember('backup/manifest.json').isfile()
        for name, expected in manifest['files'].items():
            stream = tar.extractfile('backup/' + name)
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            if digest != expected:
                raise ValueError('Archive verification failed; captures remain pending')
    registry.finalize([record['id'] for record in captures])
    pending = []
    for record in captures:
        try:
            registry.archive(record['id'])
        except ValueError as error:
            # A valid packaged backup is still usable. Never waive registry
            # reference/capacity checks to discard its raw recovery snapshot.
            pending.append({'id': record['id'], 'reason': str(error)})
    print(json.dumps({'archive': str(archive), 'sha256': checksum(archive),
        'databases': len(captures), 'retention_pending': pending}))


def restore(root, archive):
    registry = SnapshotRegistry(root)
    target = registry.root / 'server-restores' / uuid.uuid4().hex
    target.mkdir(mode=0o700, parents=True)
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        total = sum(member.size for member in members)
        registry.capacity(total)
        for member in members:
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != 'backup' or not (member.isfile() or member.isdir()):
                raise ValueError('Unsafe recovery archive; production unchanged')
        tar.extractall(target, members=members, filter='data')
    package = target / 'backup'
    manifest = json.loads((package / 'manifest.json').read_text())
    if manifest.get('version') != 1:
        raise ValueError('Unsupported backup manifest')
    for name, expected in manifest['files'].items():
        path = (package / name).resolve()
        if not path.is_relative_to(package.resolve()) or checksum(path) != expected:
            raise ValueError('Backup checksum mismatch')
    for database in manifest['databases']:
        path = (package / database['target']).resolve()
        if not path.is_relative_to((package / 'data').resolve()) or path.exists():
            raise ValueError('Invalid database restore target')
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        source = (package / database['source']).resolve()
        if not source.is_relative_to((package / 'databases').resolve()):
            raise ValueError('Invalid staged recovery source')
        os.replace(source, path)
        if checksum(path) != database['sha256']:
            raise ValueError('Database verification failed')
        import sqlite3
        with sqlite3.connect(path) as db:
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('Restored database is invalid')
    print(json.dumps({'staged_restore': str(package), 'production_changes': 0}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('backup', 'restore'))
    parser.add_argument('--stopped', action='store_true', help='Confirm all app/worker containers are stopped')
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    if not args.stopped:
        parser.error('Stop the service and pass --stopped for a consistent recovery boundary')
    os.umask(0o077)
    if args.action == 'backup':
        backup(project_root())
    elif args.archive:
        restore(project_root(), args.archive)
    else:
        parser.error('restore requires --archive')


if __name__ == '__main__':
    main()
