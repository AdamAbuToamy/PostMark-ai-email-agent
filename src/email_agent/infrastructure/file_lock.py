"""Exclusive process locks on Linux and Windows; kernel releases them on exit."""
import errno
import os
import time

LOCK_EX=2
LOCK_NB=4
LOCK_UN=8


def flock(handle,operation):
    fd=handle if isinstance(handle,int) else handle.fileno()
    if os.name!='nt':
        import fcntl
        return fcntl.flock(fd,operation)
    import msvcrt
    position=os.lseek(fd,0,os.SEEK_CUR)
    try:
        while True:
            os.lseek(fd,0,os.SEEK_SET)
            try:
                msvcrt.locking(fd,msvcrt.LK_UNLCK if operation&LOCK_UN else msvcrt.LK_NBLCK,1)
                return
            except OSError as exc:
                if operation&LOCK_UN or exc.errno not in (errno.EACCES,errno.EAGAIN,errno.EDEADLK):raise
                if operation&LOCK_NB:raise BlockingIOError(errno.EAGAIN,'Process lock is held') from exc
                time.sleep(.05)
    finally:os.lseek(fd,position,os.SEEK_SET)
