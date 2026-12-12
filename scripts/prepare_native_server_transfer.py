"""Fence the Windows donor, then create a registered, verified portable backup.

Never starts a destination worker or restores over production. On failure the
donor stays fenced; its original startup receipt and pending captures survive.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import sys
import tarfile
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from server_transfer_audit import DATABASES, audit
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry, checksum
from email_agent.infrastructure.private_files import make_private
from email_agent.infrastructure.runtime_credentials import materialize_provider_environment


def native_processes(root):
    import psutil
    prefix = os.path.normcase(str(root)) + os.sep
    found = []
    own_chain = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    for process in psutil.process_iter(['pid', 'exe', 'cmdline']):
        if process.pid in own_chain:
            continue
        try:
            exe = os.path.normcase(process.info['exe'] or '')
            command = process.info['cmdline'] or []
            if not exe.startswith(prefix):
                continue
            # The host may remain waiting behind the durable migration gate.
            if 'email_agent.infrastructure.runtime_host' in command:
                continue
            launcher = str(root / 'scripts/run_native.py')
            if launcher in command and '--root' in command and str(root) in command:
                continue
            found.append(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            raise RuntimeError('Cannot prove donor process quiescence') from None
    return found


def fence(root, operation):
    if os.name != 'nt' or str(root).startswith('\\\\'):
        raise ValueError('Run with native Windows Python and a local runtime path')
    import psutil
    from email_agent.infrastructure.runtime_host import stop_idle
    runtime = root / '.runtime'
    gate = runtime / 'migration-ready.json'
    saved = runtime / ('migration-ready.' + operation + '.json')
    status = json.loads((runtime / 'host-status.json').read_text(encoding='utf-8'))
    if not gate.is_file():
        if not saved.is_file():
            raise ValueError('Missing donor receipt for this handoff')
        if status.get('state') == 'waiting_for_verified_migration' and not native_processes(root):
            return saved
    backend = psutil.Process(int(status['backend_pid']))
    command = ' '.join(backend.cmdline()).lower()
    if 'python' not in backend.name().lower() or 'uvicorn' not in command:
        raise ValueError('Backend identity changed; no process was stopped')
    if not os.path.normcase(backend.exe()).startswith(os.path.normcase(str(root)) + os.sep):
        raise ValueError('Backend does not belong to this runtime')
    # Atomic rename first: runtime_host cannot restart this donor after a crash/reboot.
    if gate.is_file():
        if saved.exists():
            raise ValueError('Saved handoff receipt already exists; refusing overwrite')
        gate.replace(saved)
    make_private(saved)
    deadline = time.monotonic() + 600
    while not stop_idle(backend, root):
        if time.monotonic() >= deadline:
            raise RuntimeError('Donor busy; startup remains fenced; no backup captured')
        time.sleep(3)
    # Do not terminate independent jobs: wait until bounded work has exited.
    while native_processes(root):
        if time.monotonic() >= deadline:
            raise RuntimeError('Other donor jobs remain; startup fenced, no backup captured')
        time.sleep(3)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        state = json.loads((runtime / 'host-status.json').read_text(encoding='utf-8'))
        if state.get('state') == 'waiting_for_verified_migration':
            return saved
        time.sleep(1)
    raise RuntimeError('Host has not acknowledged the migration fence')


def package(root, operation, receipt):
    registry = SnapshotRegistry(root)
    staging = registry.root / 'server-transfers' / operation
    staging.mkdir(mode=0o700, parents=True)
    make_private(staging)
    manifest = {'version': 1, 'databases': [], 'files': {}}
    captures = []
    for name in DATABASES:
        source = root / 'data' / name
        if not source.is_file():
            raise ValueError('Missing authoritative database: ' + name)
        record = registry.capture(source, 'server-transfer', operation,
            destination=staging / 'databases' / name)
        captures.append(record)
        manifest['databases'].append({'target': 'data/' + name,
            'source': 'databases/' + name, 'sha256': record['sha256']})
    # Secret stores and OAuth grants are private package inputs, never stdout/Git.
    for folder in ('tokens', 'data/hybrid-secrets'):
        source = root / folder
        if source.exists():
            if source.is_symlink() or any(p.is_symlink() for p in source.rglob('*')):
                raise ValueError('Credential symlinks require explicit review')
            shutil.copytree(source, staging / folder)
    (staging / 'config').mkdir(mode=0o700)
    shutil.copy2(root / 'credentials.json', staging / 'config/credentials.json')
    materialize_provider_environment(root, staging)
    shutil.copy2(receipt, staging / 'config/donor-startup-receipt.json')
    (staging / 'audit.json').write_text(json.dumps(audit(root), sort_keys=True), encoding='utf-8')
    for path in staging.rglob('*'):
        make_private(path)
        if path.is_file():
            manifest['files'][path.relative_to(staging).as_posix()] = checksum(path)
    (staging / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True), encoding='utf-8')
    make_private(staging / 'manifest.json')
    # Conservative archive capacity reservation; do not weaken snapshot retention budgets.
    registry.capacity(sum(p.stat().st_size for p in staging.rglob('*') if p.is_file()))
    archive = staging.with_suffix('.tar.gz')
    with tarfile.open(archive, 'x:gz') as tar:
        tar.add(staging, arcname='backup')
    make_private(archive)
    with tarfile.open(archive) as tar:
        for name, expected in manifest['files'].items():
            with tar.extractfile('backup/' + name) as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                    raise ValueError('Archive verification failed; captures remain pending')
    registry.finalize([r['id'] for r in captures])
    retained = []
    for record in captures:
        try:
            registry.archive(record['id'])
        except ValueError:
            retained.append(record['id'])
    return {'archive': str(archive), 'sha256': checksum(archive),
            'donor_fenced': True, 'destination_started': False,
            'retention_pending': retained}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--destination-stopped', action='store_true')
    parser.add_argument('--resume-operation', help='Resume an existing failed, fenced handoff by its operation ID')
    args = parser.parse_args()
    if not args.destination_stopped:
        parser.error('Stop the server agent first; --destination-stopped acknowledges this prerequisite')
    root = args.root.resolve()
    os.environ['EMAIL_AGENT_PROJECT_ROOT'] = str(root)
    # All preflight checks before interrupting donor work.
    registry = SnapshotRegistry(root)
    if not all((root / 'data' / name).is_file() for name in DATABASES):
        parser.error('All six authoritative databases are required')
    if not all((root / 'tokens' / (a + suffix + '.json')).is_file()
               for a in ('personal', 'university') for suffix in ('', '.modify')):
        parser.error('Both existing read/modify grants must be present')
    if not (root / 'credentials.json').is_file():
        parser.error('Existing OAuth client file is required')
    registry.capacity(2 * sum((root / 'data' / n).stat().st_size for n in DATABASES))
    if registry.completed_bytes() >= registry.limits.max_completed_bytes:
        parser.error('Recovery retention budget reached; donor unchanged')
    operation = args.resume_operation or 'native-to-server-' + uuid.uuid4().hex
    if not re.fullmatch(r'native-to-server-[0-9a-f]{32}', operation):
        parser.error('Invalid handoff operation ID')
    receipt = fence(root, operation)
    print(json.dumps(package(root, operation, receipt)))


if __name__ == '__main__':
    main()
