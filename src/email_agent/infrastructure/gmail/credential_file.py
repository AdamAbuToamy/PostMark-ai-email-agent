"""Private atomic credential updates shared by readers and explicit reconnects."""
from contextlib import contextmanager
from email_agent.infrastructure import file_lock as fcntl
import hashlib
import os
from pathlib import Path
import tempfile
import time
from email_agent.infrastructure.private_files import make_private,sync_directory


class TokenChangedError(RuntimeError):
    """An older refresh/reconnect must never overwrite a newer grant."""


def revision(path):
    try:return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except FileNotFoundError:return 'missing'


@contextmanager
def token_lock(path, timeout=30):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd=os.open(path.with_name(path.name+'.lock'),os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    try:
        make_private(path.with_name(path.name+'.lock'));deadline=time.monotonic()+timeout
        while True:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise TimeoutError('Credential update is busy; retry later')
                time.sleep(.05)
        yield
    finally:
        fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)


def atomic_write(path,text,expected_revision=None):
    """Caller owns token_lock. Fail closed on symlinks and concurrent grants."""
    path=Path(path)
    if path.is_symlink():raise ValueError('Credential target must not be a symlink')
    if expected_revision is not None and revision(path)!=expected_revision:
        raise TokenChangedError('Credentials changed; the newer connection was preserved')
    fd,name=tempfile.mkstemp(prefix='.'+path.name+'.',dir=path.parent)
    try:
        make_private(name)
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            stream.write(text);stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
        sync_directory(path.parent)
    finally:
        if os.path.exists(name):os.unlink(name)


def bounded_request(delegate):
    def request(*args,**kwargs):
        kwargs['timeout']=min(float(kwargs.get('timeout',20) or 20),20)
        kwargs['allow_redirects']=False
        return delegate(*args,**kwargs)
    return request


def revoked(error):
    return any(isinstance(value,dict) and value.get('error')=='invalid_grant' for value in getattr(error,'args',()))
