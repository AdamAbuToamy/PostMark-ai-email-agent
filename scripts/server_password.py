"""Change the owner's password privately on the server, before container recreation."""
import getpass
import os
from pathlib import Path
import tempfile


def set_password(path, password, confirmation):
    if password != confirmation or len(password.strip()) < 24 or password != password.strip():
        raise ValueError('Passwords must match, have at least 24 characters and no surrounding whitespace; unchanged')
    if not path.is_file() or path.is_symlink():
        raise ValueError('Run server_init.py first; password target must be a regular file')
    os.umask(0o077)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, prefix='.admin-password-',
                                         encoding='utf-8', delete=False) as output:
            temporary = Path(output.name)
            output.write(password + '\n')
            output.flush()
            os.fsync(output.fileno())
        temporary.chmod(0o600)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    password = getpass.getpass('New password (a memorable phrase, at least 24 characters): ')
    confirmation = getpass.getpass('Repeat password: ')
    path = Path(__file__).resolve().parents[1] / 'storage/config/admin-password'
    set_password(path, password, confirmation)
    print('Password saved. Run sudo docker compose up -d --force-recreate agent to activate it.')


if __name__ == '__main__':
    main()
