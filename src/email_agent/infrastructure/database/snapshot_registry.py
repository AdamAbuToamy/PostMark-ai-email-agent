"""Private, atomic recovery registry; retention compresses, never expires unique history."""
from contextlib import closing, contextmanager
from email_agent.infrastructure import file_lock as fcntl
from email_agent.infrastructure.private_files import sync_directory
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import time
import uuid
import warnings
from email_agent.application.snapshot_retention import RetentionLimits,archive_candidates

def identity(path):
    s=path.lstat()
    return dict(device=s.st_dev,inode=s.st_ino,size=s.st_size,mtime_ns=s.st_mtime_ns,nlink=s.st_nlink)

def checksum(path,compressed=False):
    h=hashlib.sha256()
    with (gzip.open(path,"rb") if compressed else path.open("rb")) as stream:
        for chunk in iter(lambda:stream.read(1024**2),b""):h.update(chunk)
    return h.hexdigest()

def open_references(path):
    """Fail closed on inaccessible userspace processes; disappearing PIDs are normal."""
    if os.name=='nt':
        # The kernel can prove an exclusive open without enumerating other users.
        # A sharing conflict has an unknown owner; never invent a process ID.
        import win32file,win32con,pywintypes
        try:
            handle=win32file.CreateFile(str(path),win32con.GENERIC_READ,0,None,win32con.OPEN_EXISTING,win32con.FILE_ATTRIBUTE_NORMAL,None)
            handle.Close();return []
        except pywintypes.error as error:
            if error.winerror in (32,33):return [None]
            raise ValueError('Cannot prove exclusive access; recovery preserved') from error
    matches=[]
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():continue
        try:
            if not (proc/"cmdline").read_bytes():continue
            for fd in (proc/"fd").iterdir():
                try:
                    if fd.stat().st_ino==path.stat().st_ino and fd.stat().st_dev==path.stat().st_dev:
                        matches.append(int(proc.name))
                except FileNotFoundError:pass
        except FileNotFoundError:continue
        except PermissionError as exc:raise ValueError("Cannot prove absence of open references; use an authorized complete process inspection") from exc
    return matches

class SnapshotRegistry:
    def __init__(self,project,limits=None,reference_check=open_references,dependency_check=None):
        self.project=Path(project).resolve()
        # Resolve an operator-managed NTFS junction before validating captures.
        # A relocated maintenance directory must use its target volume/capacity.
        self.root=(self.project/".runtime/maintenance").resolve()
        live_data=(self.project/'data').resolve()
        if self.root.is_relative_to(live_data) or live_data.is_relative_to(self.root):
            raise ValueError('Maintenance storage must not overlap live application data')
        self.index=self.root/"snapshot-registry"
        saved={}
        settings=self.project/'.runtime/snapshot-limits.json'
        if limits is None and settings.exists():
            saved=json.loads(settings.read_text(encoding='utf-8'))
            allowed={'keep_raw','max_bytes','min_free_bytes','max_completed_bytes'}
            if not isinstance(saved,dict) or set(saved)-allowed or any(type(v) is not int for v in saved.values()):
                raise ValueError('Invalid local snapshot limits')
        self.limits=limits or RetentionLimits(
            keep_raw=int(os.environ.get("EMAIL_AGENT_SNAPSHOT_KEEP_RAW",saved.get('keep_raw',0))),
            max_bytes=int(os.environ.get("EMAIL_AGENT_SNAPSHOT_MAX_BYTES",saved.get('max_bytes',4*1024**3))),
            min_free_bytes=int(os.environ.get("EMAIL_AGENT_SNAPSHOT_MIN_FREE_BYTES",saved.get('min_free_bytes',2*1024**3))),
            max_completed_bytes=int(os.environ.get("EMAIL_AGENT_SNAPSHOT_MAX_COMPLETED_BYTES",saved.get('max_completed_bytes',512*1024**2))))
        self.reference_check=reference_check
        self.dependency_check=dependency_check or self._database_dependencies

    @contextmanager
    def locked(self):
        self.index.mkdir(parents=True,exist_ok=True,mode=0o700)
        if self.index.is_symlink():raise ValueError("Registry cannot be a symlink")
        with (self.index/"lock").open("a") as lock:
            os.chmod(self.index/"lock",0o600)
            fcntl.flock(lock,fcntl.LOCK_EX)
            yield

    def _save(self,record):
        target=self.index/(record["id"]+".json")
        temp=self.index/(record["id"]+".json.partial")
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        try:
            with os.fdopen(fd,"w") as f:
                json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
            os.replace(temp,target)
            sync_directory(self.index)
        finally:
            if temp.exists():temp.unlink()

    def records(self):
        result=[]
        if not self.index.exists():return result
        for p in self.index.glob("*.json"):
            try:
                value=json.loads(p.read_text())
                if value.get("version")!=1 or value.get("id")!=p.stem:continue
                if not isinstance(value.get("path"),str) or not isinstance(value.get("owner"),str) or not isinstance(value.get("created_at"),(int,float)) or not isinstance(value.get("dependencies"),list):continue
                if value.get("state") in {"complete","replacement_verified","archived","archiving"} and (
                    not isinstance(value.get("identity"),dict) or not isinstance(value.get("sha256"),str) or len(value["sha256"])!=64):continue
                result.append(value)
            except (ValueError,AttributeError,OSError):continue
        return result

    def _database_dependencies(self,path):
        """Any persisted path reference blocks automatic cleanup, even historical."""
        for database in (self.project/"data").glob("*.db"):
            with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
                db.execute("PRAGMA query_only=ON")
                for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
                    quoted='"'+table.replace('"','""')+'"'
                    columns=[r[1] for r in db.execute("PRAGMA table_info("+quoted+")") if r[2].upper() in {"TEXT",""}]
                    if not columns:continue
                    condition=" OR ".join('"'+c.replace('"','""')+'" LIKE ?' for c in columns)
                    if db.execute("SELECT 1 FROM "+quoted+" WHERE "+condition+" LIMIT 1",
                        tuple("%"+str(path.parent)+"%" for _ in columns)).fetchone():return True
        return False

    def _safe(self,path):
        path=Path(path).absolute()
        if path.resolve()!=path or not path.is_relative_to(self.root.resolve()):
            raise ValueError("Only non-symlink maintenance snapshots are managed")
        if "data" in path.relative_to(self.root.resolve()).parts:
            raise ValueError("Application data directories remain protected even inside maintenance fixtures")
        if path.suffix not in {".db",".sqlite",".sqlite3"}:
            raise ValueError("Not a standalone SQLite snapshot; WAL/SHM are protected")
        s=path.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:raise ValueError("Shared or nonregular file")
        for suffix in ("-wal","-shm","-journal"):
            if Path(str(path)+suffix).exists():raise ValueError("SQLite sidecars require separate recovery review")
        if self.reference_check(path):raise ValueError("Snapshot has active references")
        if self.dependency_check(path):raise ValueError("Persisted workflow references the snapshot")
        return path

    def capacity(self,expected=0,enforce=True):
        used=sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file() and not p.is_symlink())
        free=shutil.disk_usage(self.root if self.root.exists() else self.project).free
        report=dict(used_bytes=used,free_bytes=free,max_bytes=self.limits.max_bytes,min_free_bytes=self.limits.min_free_bytes)
        if used+expected>self.limits.max_bytes or free-expected<self.limits.min_free_bytes:
            warnings.warn("Maintenance recovery storage limit reached; creation blocked",RuntimeWarning)
            if enforce:raise ValueError("Recovery storage capacity exceeded")
        if used>self.limits.max_bytes*.8:warnings.warn("Maintenance recovery storage exceeds 80 percent",RuntimeWarning)
        return report

    def adopt_completed(self,path,owner,proof,dependencies=(),pinned=False):
        """Explicit reviewed legacy adoption, never called by automatic retention."""
        with self.locked():
            path=self._safe(path)
            if not owner or not proof:raise ValueError("Verified owner and completion evidence required")
            if any(r.get("path")==str(path) for r in self.records()):raise ValueError("Already registered")
            before=identity(path)
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("Invalid recovery database")
            digest=checksum(path)
            if identity(path)!=before:raise ValueError("Snapshot changed during validation")
            value=dict(version=1,id=uuid.uuid4().hex,path=str(path),owner=owner,proof=proof,
                dependencies=list(dependencies),pinned=pinned,state="complete",verified=True,
                created_at=time.time(),identity=before,sha256=digest)
            self._save(value)
            return value

    def completed_bytes(self,exclude=None):
        return sum(Path(r["path"]+".recovery.gz").stat().st_size for r in self.records()
            if r["id"]!=exclude and Path(r["path"]+".recovery.gz").is_file())

    def capture(self,source,owner,operation,destination=None):
        """SQLite backup API includes committed WAL; incomplete captures stay protected."""
        with self.locked():
            source=Path(source).resolve()
            if self.completed_bytes()>=self.limits.max_completed_bytes:
                warnings.warn("Completed recovery budget reached; verify supersession before creating more snapshots",RuntimeWarning)
                raise ValueError("Completed recovery storage limit reached")
            self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
            capacity=self.capacity(source.stat().st_size*2)
            id=uuid.uuid4().hex
            target=Path(destination).absolute() if destination else self.root/"managed"/id/source.name
            if target.resolve()!=target or not target.is_relative_to(self.root.resolve()) or target.exists():
                raise ValueError("New backup destination must be unique and inside maintenance")
            target.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
            record=dict(version=1,id=id,path=str(target),owner=owner,operation=operation,
                state="pending",verified=False,dependencies=[],created_at=time.time())
            self._save(record)
            try:
                partial=Path(str(target)+".partial")
                partial.touch(mode=0o600,exist_ok=False)
                with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as origin,closing(sqlite3.connect(partial)) as backup:
                    page_size=origin.execute("PRAGMA page_size").fetchone()[0]
                    def check(status,remaining,total):
                        if capacity["used_bytes"]+total*page_size>self.limits.max_bytes or shutil.disk_usage(self.root).free<self.limits.min_free_bytes:
                            raise ValueError("Backup exceeds storage capacity")
                    origin.backup(backup,pages=256,progress=check)
                    if backup.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("Backup failed validation")
                with partial.open("r+b") as f:os.fsync(f.fileno())
                os.replace(partial,target)
                sync_directory(target.parent)
                record.update(state="captured",identity=identity(target),sha256=checksum(target))
                self._save(record);return record
            except BaseException:
                record["state"]="failed";self._save(record);raise

    def finalize(self,ids):
        with self.locked():
            records={r["id"]:r for r in self.records()}
            for id in ids:
                r=records[id]
                if r["state"]!="captured" or identity(Path(r["path"]))!=r["identity"] or checksum(Path(r["path"]))!=r["sha256"]:
                    raise ValueError("Snapshot changed or operation not captured")
            for id in ids:
                r=records[id];r.update(state="complete",verified=True);self._save(r)

    def archive(self,id):
        with self.locked():
            records={r["id"]:r for r in self.records()}
            r=records[id]
            if r.get("pinned") or r.get("dependencies") or r.get("state") not in {"complete","archiving","replacement_verified","archived"} or not r.get("verified"):
                raise ValueError("Active, failed, pinned or incomplete recovery is protected")
            operation=r.get("operation") or r.get("owner")
            if Path(r["path"]).exists() and any((other.get("operation") or other.get("owner"))==operation and other["id"]!=id
                and (other.get("state") not in {"complete","archived"} or other.get("pinned") or other.get("dependencies"))
                for other in records.values()):raise ValueError("Operation has unfinished recovery dependencies")
            path=Path(r["path"]);archive=Path(str(path)+".recovery.gz")
            if r["state"] in {"archived","replacement_verified"} and not path.exists():
                if checksum(archive,True)!=r["sha256"]:raise ValueError("Recovery archive failed verification")
                r.update(state="archived",recovered_interrupted_cleanup=True);self._save(r)
                return r
            path=self._safe(path)
            if identity(path)!=r["identity"] or checksum(path)!=r["sha256"]:
                raise ValueError("Snapshot identity changed")
            self.capacity(path.stat().st_size)
            r.update(state="archiving",archive=str(archive));self._save(r)
            partial=Path(str(archive)+".partial")
            if not archive.exists():
                # An interrupted partial is preserved; never overwritten silently.
                with partial.open("xb") as raw:
                    os.chmod(partial,0o600)
                    with gzip.GzipFile(fileobj=raw,mode="wb",compresslevel=6,mtime=0) as packed,path.open("rb") as source:
                        retained=self.completed_bytes(exclude=id)
                        while chunk:=source.read(1024**2):
                            packed.write(chunk)
                            if retained+raw.tell()>self.limits.max_completed_bytes:
                                raise ValueError("Compressed recovery budget exceeded; original preserved")
                    if retained+raw.tell()>self.limits.max_completed_bytes:
                        raise ValueError("Compressed recovery budget exceeded; original preserved")
                    raw.flush();os.fsync(raw.fileno())
                if checksum(partial,True)!=r["sha256"]:raise ValueError("Archive differs from original")
                os.replace(partial,archive)
                sync_directory(path.parent)
            if checksum(archive,True)!=r["sha256"]:raise ValueError("Archive verification failed")
            # Persist replacement proof BEFORE removing the now-redundant raw copy.
            r.update(state="replacement_verified",archive_verified=True,archive_identity=identity(archive),removed_bytes=path.stat().st_size,removed_blocks=getattr(path.stat(),'st_blocks',0)*512 if hasattr(path.stat(),'st_blocks') else None)
            self._save(r)
            self._safe(path)
            if identity(path)!=r["identity"] or identity(archive)!=r["archive_identity"]:
                raise ValueError("Recovery identity changed before unlink")
            size=path.stat().st_size;blocks=getattr(path.stat(),'st_blocks',0)*512 if hasattr(path.stat(),'st_blocks') else None
            path.unlink()
            sync_directory(path.parent)
            r.update(state="archived",removed_at=time.time(),removed_bytes=size,
                removed_blocks=blocks,archive_bytes=archive.stat().st_size,
                reason="VERIFIED_DISPOSABLE raw encoding; byte-identical verified compressed recovery preserved")
            self._save(r);return r

    def retain(self):
        """No legacy adoption or deletion of unique recovery archives."""
        records=self.records()
        recover=[r for r in records if r.get("state")=="replacement_verified" and r.get("archive_verified")]
        result=[]
        for r in recover+archive_candidates(records,self.limits):
            result.append(self.archive(r["id"]))
        return result
