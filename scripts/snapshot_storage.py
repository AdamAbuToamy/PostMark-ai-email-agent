"""Read-only status by default; retention only processes registered finished operations."""
import argparse
import gzip
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry,checksum
from email_agent.infrastructure.private_files import sync_directory

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("status","retain","restore"),nargs="?",default="status")
    parser.add_argument("--id")
    parser.add_argument("--project",type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    root=args.project.resolve();registry=SnapshotRegistry(root)
    if args.action=="status":
        print(json.dumps(dict(capacity=registry.capacity(enforce=False),records=registry.records()),indent=2));return
    if args.action=="retain":
        print(json.dumps(registry.retain(),indent=2));return
    matches=[r for r in registry.records() if r["id"]==args.id]
    if len(matches)!=1 or args.output is None:parser.error("Choose one registered --id and a new --output")
    record=matches[0];archive=Path(record["path"]+".recovery.gz")
    target=args.output.absolute()
    if target.resolve()!=target or not target.is_relative_to(registry.root.resolve()) or target.exists():
        parser.error("Restore only to a NEW non-symlink maintenance path, never production data")
    if checksum(archive,True)!=record["sha256"]:raise ValueError("Archive verification failed")
    registry.capacity(record["identity"]["size"])
    target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    partial=Path(str(target)+".partial")
    fd=os.open(partial,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as destination,gzip.open(archive,"rb") as source:
        import shutil
        shutil.copyfileobj(source,destination,1024**2);destination.flush();os.fsync(destination.fileno())
    if checksum(partial)!=record["sha256"]:raise ValueError("Restore failed verification; archive retained")
    # Atomic no-overwrite publication; an interrupted partial stays protected.
    os.link(partial,target)
    partial.unlink()
    sync_directory(target.parent)
    print(json.dumps(dict(restored=str(target),sha256=record["sha256"],production_changes=0)))
if __name__=="__main__":main()
