"""Install portal code independently, preserving all existing secrets and state."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil


def prepare(destination, email_project, origin='http://adamserver'):
    if os.getuid() == 0:
        raise ValueError('Run as adam, not root')
    os.umask(0o077)
    source = Path(__file__).resolve().parent
    destination, email_project = Path(destination).resolve(), Path(email_project).resolve()
    if not (email_project / 'storage/config/admin-password').is_file():
        raise ValueError('Existing Email Agent credential is required; no app protection changed')
    if not origin.startswith(('http://', 'https://')) or any(char in origin for char in '\n\r\"'):
        raise ValueError('Invalid portal origin')
    marker = destination/'.server-portal-owned'
    if destination.exists() and any(destination.iterdir()) and not marker.is_file():
        raise ValueError('Destination contains an unknown deployment; preserved unchanged')
    destination.mkdir(mode=0o750, parents=True, exist_ok=True)
    if not marker.exists():
        marker.write_text('server-portal-managed-deployment\n')
    if source != destination:
        for item in source.rglob('*'):
            relative = item.relative_to(source)
            if any(part in {'storage','.env','__pycache__','.runtime'} for part in relative.parts) or item.suffix == '.pyc':
                continue
            if item.is_file():
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, target)
                target.chmod(0o644)  # Public code/config, readable by the unprivileged proxy UID.
    storage = destination / 'storage'
    storage.mkdir(mode=0o700, exist_ok=True)
    storage.chmod(0o700)
    for name, value in (('secret-key', secrets.token_urlsafe(64)), ('apps.json', '[]')):
        path = storage / name
        if not path.exists():
            with path.open('x') as stream:
                stream.write(value + '\n')
    env = destination / '.env'
    if not env.exists():
        values = {'PUID':str(os.getuid()), 'PGID':str(os.getgid()), 'EMAIL_PROJECT':str(email_project),
            'PORTAL_ORIGIN':origin, 'PORTAL_PORT':'9080', 'EMAIL_BACKEND_USER':'adam'}
        env.write_text(''.join(key + '=' + json.dumps(value) + '\n' for key,value in values.items()))
    env.chmod(0o600)
    print('Portal prepared; existing application credentials and mail data unchanged.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=Path('/srv/apps/server-portal'))
    parser.add_argument('--email-project', type=Path, default=Path('/srv/apps/email-agent'))
    parser.add_argument('--origin', default='http://adamserver')
    args = parser.parse_args()
    prepare(args.directory, args.email_project, args.origin)
