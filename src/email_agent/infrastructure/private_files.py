"""Owner-private files: POSIX permissions or protected native Windows ACLs."""
import os
from pathlib import Path


def _windows_security():
    import win32api,win32con,win32security
    token=win32security.OpenProcessToken(win32api.GetCurrentProcess(),win32con.TOKEN_QUERY)
    try:user=win32security.GetTokenInformation(token,win32security.TokenUser)[0]
    finally:token.Close()
    return win32security,user


def make_private(path):
    path=Path(path)
    if path.is_symlink():raise ValueError('Private path must not be a symlink')
    if os.name!='nt':os.chmod(path,0o700 if path.is_dir() else 0o600);return
    security,user=_windows_security();acl=security.ACL()
    flags=3 if path.is_dir() else 0 # OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE
    for sid in (user,security.CreateWellKnownSid(security.WinLocalSystemSid,None),security.CreateWellKnownSid(security.WinBuiltinAdministratorsSid,None)):
        acl.AddAccessAllowedAceEx(security.ACL_REVISION,flags,0x1F01FF,sid)
    security.SetNamedSecurityInfo(str(path),security.SE_FILE_OBJECT,security.DACL_SECURITY_INFORMATION|security.PROTECTED_DACL_SECURITY_INFORMATION,None,None,acl,None)


def is_private(path):
    path=Path(path)
    if path.is_symlink():return False
    if os.name!='nt':return not path.stat().st_mode&0o077
    security,user=_windows_security()
    allowed={str(user),str(security.CreateWellKnownSid(security.WinLocalSystemSid,None)),str(security.CreateWellKnownSid(security.WinBuiltinAdministratorsSid,None))}
    acl=security.GetNamedSecurityInfo(str(path),security.SE_FILE_OBJECT,security.DACL_SECURITY_INFORMATION).GetSecurityDescriptorDacl()
    if acl is None:return False
    return all(ace[0][0]==security.ACCESS_DENIED_ACE_TYPE or ace[0][0]==security.ACCESS_ALLOWED_ACE_TYPE and str(ace[2]) in allowed for ace in (acl.GetAce(i) for i in range(acl.GetAceCount())))


def sync_directory(path):
    if os.name=='nt':return # NTFS atomic replacement; POSIX directory fsync is unavailable.
    fd=os.open(path,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
