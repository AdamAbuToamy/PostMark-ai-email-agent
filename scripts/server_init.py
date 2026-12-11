"""Prepare private host bind mounts without overwriting existing configuration."""
import os
from pathlib import Path
import secrets


def main():
    if os.getuid() == 0:
        raise ValueError('Run preparation as adam, not root, so persistent storage stays non-root')
    os.umask(0o077)
    root = Path(__file__).resolve().parents[1]
    for folder in ('storage/data', 'storage/tokens', 'storage/runtime/maintenance', 'storage/config'):
        (root / folder).mkdir(mode=0o700, parents=True, exist_ok=True)
    env = root / '.env'
    if not env.exists():
        text = (root / '.env.example').read_text()
        text = text.replace('PUID=1000', 'PUID=' + str(os.getuid()))
        text = text.replace('PGID=1000', 'PGID=' + str(os.getgid()))
        with env.open('x') as output:
            output.write(text)
    password = root / 'storage/config/admin-password'
    if not password.exists():
        with password.open('x') as output:
            output.write(secrets.token_urlsafe(36) + '\n')
    credentials = root / 'storage/config/credentials.json'
    if not credentials.exists():
        with credentials.open('x') as output:
            output.write('{}\n')
    for file in (env, password, credentials):
        os.chmod(file, 0o600)
    print('Private storage prepared. Owner password: storage/config/admin-password (not printed).')


if __name__ == '__main__':
    main()
