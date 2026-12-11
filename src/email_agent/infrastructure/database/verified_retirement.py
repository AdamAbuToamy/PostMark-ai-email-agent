"""Explicit retirement certificates; no implicit discovery or production writes."""
from pathlib import Path
import gzip,hashlib,json,os,sqlite3
from contextlib import closing
from email_agent.infrastructure.database.snapshot_registry import identity,checksum,open_references

def runtime_references(path):
    found=open_references(path)
    prefix=str(path.parent)
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():continue
        try:
            command=(proc/"cmdline").read_bytes().replace(b"\\0",b" ").decode(errors="replace")
            cwd=os.readlink(proc/"cwd")
            if prefix in command or cwd==prefix or cwd.startswith(prefix+"/"):found.append(int(proc.name))
        except FileNotFoundError:continue
        except PermissionError as exc:raise ValueError("Cannot inspect active workflow ownership") from exc
    return found

def pending_references(project,path):
    database=Path(project)/"data/email_agent.db"
    if not database.exists():return False
    pending_tables={"canonical_taxonomy_migrations","organizer_campaigns","organizer_batches",
        "qualification_plans","qualification_jobs","organization_rebuilds","bulk_mail_runs","action_previews"}
    with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in sorted(tables & pending_tables):
            columns=[r[1] for r in db.execute('PRAGMA table_info("'+table+'")') if r[2].upper() in {"TEXT",""}]
            if not columns:continue
            where=" OR ".join('"'+c+'" LIKE ?' for c in columns)
            if db.execute('SELECT 1 FROM "'+table+'" WHERE '+where+' LIMIT 1',tuple("%"+str(path.parent)+"%" for _ in columns)).fetchone():return True
    return False

class VerifiedRetirement:
    def __init__(self,project,archive,archive_sha256,journal,reference_check=runtime_references,dependency_check=None):
        self.project=Path(project).resolve();self.archive=Path(archive).resolve()
        self.reference_check=reference_check;self.dependency_check=dependency_check or (lambda path:pending_references(self.project,path))
        if checksum(self.archive)!=archive_sha256:raise ValueError("Authoritative recovery checksum mismatch")
        self.archive_identity=identity(self.archive)
        self.journal=Path(journal);self.journal.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.roots=[self.project/".runtime/maintenance",self.project/".runtime/memory-repair-20261031",
            self.project/".runtime/rebuild-organization-20261104",self.project/"backups"]

    def _record(self,value):
        fd=os.open(self.journal,os.O_WRONLY|os.O_APPEND|os.O_CREAT,0o600)
        with os.fdopen(fd,"a") as f:
            f.write(json.dumps(value)+"\n");f.flush();os.fsync(f.fileno())

    def remove(self,path,proof,expected):
        path=Path(path).absolute()
        if path.resolve()!=path or not any(path.is_relative_to(r) for r in self.roots):
            raise ValueError("Outside explicitly reviewed historical storage roots")
        if proof.get("path")!=str(path):raise ValueError("Coverage proof belongs to another file")
        if identity(self.archive)!=self.archive_identity:raise ValueError("Authoritative recovery changed")
        if proof.get("verified") is not True or not proof.get("checks"):raise ValueError("No verified state coverage")
        if any(c.get("table") in {"messages","categories"} and c.get("missing",0) for c in proof["checks"]):
            raise ValueError("Uncovered email/category identity must be preserved")
        missing=sum(c.get("missing",0) for c in proof["checks"])
        if missing:
            supplement=proof.get("supplement") or {}
            if supplement.get("verified") is not True or supplement.get("rows")!=missing:
                raise ValueError("Unique history is not protected")
            if checksum(Path(supplement["path"]),True)!=supplement.get("sha256"):raise ValueError("History supplement corrupted")
        if not path.exists():
            # No deletion occurs on retry; recovery certificate remains mandatory.
            return dict(path=str(path),status="already_absent")
        if identity(path)!=expected or expected["nlink"]!=1:raise ValueError("File identity/shared links changed")
        if self.reference_check(path) or self.dependency_check(path):raise ValueError("Active or pending dependency")
        record=dict(path=str(path),identity=expected,category="VERIFIED_DISPOSABLE",
            reason="Authoritative recovery plus verified audit coverage supersedes historical snapshot",
            baseline=str(self.archive),supplement=proof.get("supplement"),status="verified_before_unlink")
        self._record(record)
        # Last possible identity/reference checks immediately precede unlink.
        if identity(path)!=expected or self.reference_check(path) or self.dependency_check(path):
            raise ValueError("Reference or identity changed before unlink")
        path.unlink()
        directory=os.open(path.parent,os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
        record["status"]="deleted";self._record(record)
        return record
