"""No real services, tokens, providers or production database writes."""
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from email_agent.application.snapshot_retention import RetentionLimits,category,archive_candidates,ACTIVE_OR_REQUIRED,PROTECTED_RECOVERY,UNKNOWN_DO_NOT_TOUCH
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry,checksum

class SnapshotTests(unittest.TestCase):
    def setUp(self):
        maintenance=Path(__file__).resolve().parents[1]/'.runtime/maintenance/test-snapshots'
        maintenance.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.temp=tempfile.TemporaryDirectory(dir=maintenance);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.data=self.root/"data";self.data.mkdir()
        self.source=self.data/"email_agent.db"
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("CREATE TABLE classifications(id PRIMARY KEY,category)")
            db.execute("INSERT INTO classifications VALUES(1,'bills')")
            db.execute("CREATE TABLE approvals(id PRIMARY KEY,decision)")
            db.execute("INSERT INTO approvals VALUES(1,'rejected')")
        self.registry=SnapshotRegistry(self.root,RetentionLimits(keep_raw=1,min_free_bytes=0),reference_check=lambda _:[],dependency_check=lambda _:False)

    def completed(self):
        r=self.registry.capture(self.source,"fixture","operation")
        self.registry.finalize([r["id"]])
        return next(saved for saved in self.registry.records() if saved["id"]==r["id"])

    def test_active_production_path_cannot_be_adopted_or_removed(self):
        before=checksum(self.source)
        with self.assertRaises(ValueError):self.registry.adopt_completed(self.source,"test","proof")
        self.assertEqual(checksum(self.source),before)

    def test_wal_and_shm_sidecars_protect_snapshot(self):
        for suffix in ("-wal","-shm","-journal"):
            r=self.completed();p=Path(r["path"])
            sidecar=Path(str(p)+suffix);sidecar.write_bytes(b"required")
            with self.assertRaises(ValueError):self.registry.archive(r["id"])
            self.assertTrue(p.exists());self.assertEqual(sidecar.read_bytes(),b"required")

    def test_unknown_or_corrupt_metadata_preserves_originals(self):
        r=self.completed();meta=self.registry.index/(r["id"]+".json")
        meta.write_text("{broken")
        self.assertEqual(self.registry.retain(),[])
        self.assertTrue(Path(r["path"]).exists())
        meta.unlink()
        self.assertEqual(self.registry.retain(),[])
        self.assertEqual(category(None),UNKNOWN_DO_NOT_TOUCH)

    def test_pending_failed_and_rollback_dependencies_are_protected(self):
        r=self.registry.capture(self.source,"repair","operation")
        with self.assertRaises(ValueError):self.registry.archive(r["id"])
        self.assertEqual(category(r),PROTECTED_RECOVERY)
        for state in ("pending","failed","complete"):
            value=dict(r,state=state,verified=True,dependencies=["unfinished rollback"])
            self.registry._save(value)
            with self.assertRaises(ValueError):self.registry.archive(r["id"])
        self.assertTrue(Path(r["path"]).exists())

    def test_open_handles_and_persisted_job_references_block_cleanup(self):
        r=self.completed()
        self.registry.reference_check=lambda _:[123]
        with self.assertRaises(ValueError):self.registry.archive(r["id"])
        self.registry.reference_check=lambda _:[]
        self.registry.dependency_check=lambda _:True
        with self.assertRaises(ValueError):self.registry.archive(r["id"])
        self.assertTrue(Path(r["path"]).exists())

    def test_atomic_capture_then_explicit_completion(self):
        r=self.registry.capture(self.source,"fixture","operation")
        self.assertEqual(r["state"],"captured")
        self.assertFalse(r["verified"])
        self.assertFalse(Path(r["path"]+".partial").exists())
        self.registry.finalize([r["id"]])
        self.assertEqual(self.registry.records()[0]["state"],"complete")

    def test_archive_preserves_unique_classifications_approvals_and_source(self):
        source_hash=checksum(self.source);r=self.completed();before=checksum(Path(r["path"]))
        saved=self.registry.archive(r["id"])
        self.assertFalse(Path(r["path"]).exists())
        archive=Path(saved["archive"])
        self.assertEqual(checksum(archive,True),before)
        restored=self.root/"restored.db"
        with gzip.open(archive,"rb") as f:restored.write_bytes(f.read())
        with closing(sqlite3.connect(restored)) as db:
            self.assertEqual(db.execute("SELECT * FROM classifications").fetchall(),[(1,"bills")])
            self.assertEqual(db.execute("SELECT * FROM approvals").fetchall(),[(1,"rejected")])
        self.assertEqual(checksum(self.source),source_hash)

    def test_cleanup_is_idempotent(self):
        r=self.completed()
        first=self.registry.archive(r["id"])
        second=self.registry.archive(r["id"])
        self.assertEqual(first["sha256"],second["sha256"])

    def test_interrupted_unlink_journal_recovers_without_losing_archive(self):
        r=self.completed();original=self.registry._save
        def interrupt(record):
            if record["state"]=="archived":raise RuntimeError("interrupted after unlink")
            original(record)
        with patch.object(self.registry,"_save",side_effect=interrupt):
            with self.assertRaises(RuntimeError):self.registry.archive(r["id"])
        self.assertFalse(Path(r["path"]).exists())
        self.assertEqual(self.registry.archive(r["id"])["state"],"archived")

    def test_interrupted_compression_partial_is_preserved(self):
        r=self.completed();partial=Path(r["path"]+".recovery.gz.partial")
        partial.write_bytes(b"interrupted")
        with self.assertRaises(FileExistsError):self.registry.archive(r["id"])
        self.assertTrue(Path(r["path"]).exists());self.assertEqual(partial.read_bytes(),b"interrupted")

    def test_corrupted_recovery_archive_never_authorizes_unlink(self):
        r=self.completed();archive=Path(r["path"]+".recovery.gz");archive.write_bytes(b"corrupt")
        with self.assertRaises((ValueError,OSError,EOFError)):self.registry.archive(r["id"])
        self.assertTrue(Path(r["path"]).exists())

    def test_file_replacement_and_hardlinks_and_symlinks_are_preserved(self):
        import os
        r=self.completed();p=Path(r["path"])
        p.write_bytes(b"changed")
        with self.assertRaises(ValueError):self.registry.archive(r["id"])
        r=self.completed();p=Path(r["path"]);os.link(p,p.parent/"shared.db")
        with self.assertRaises(ValueError):self.registry.archive(r["id"])
        link=p.parent/"link.db";link.symlink_to(p)
        with self.assertRaises(ValueError):self.registry.adopt_completed(link,"owner","proof")

    def test_retention_preserves_latest_operation_as_a_set_and_pending(self):
        records=[dict(id=str(i),owner="fixture",operation=str(i//2),created_at=i,
            state="complete",verified=True,dependencies=[]) for i in range(6)]
        selected=archive_candidates(records,RetentionLimits(keep_raw=1))
        self.assertEqual({r["id"] for r in selected},{"0","1","2","3"})
        records[0]["state"]="pending"
        self.assertNotIn("0",{r["id"] for r in archive_candidates(records,RetentionLimits(keep_raw=1))})
        self.assertEqual(category(records[0],active=True),ACTIVE_OR_REQUIRED)

    def test_storage_limit_blocks_creation_before_new_backup(self):
        self.registry.limits=RetentionLimits(max_bytes=1,min_free_bytes=0)
        with self.assertWarns(RuntimeWarning),self.assertRaises(ValueError):
            self.registry.capture(self.source,"fixture","operation")
        self.assertEqual(self.registry.records(),[])

    def test_backup_api_preserves_committed_wal_data(self):
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("INSERT INTO classifications VALUES(2,'education')");db.commit()
            r=self.registry.capture(self.source,"fixture","wal")
            with closing(sqlite3.connect(r["path"])) as backup:
                self.assertEqual(backup.execute("SELECT COUNT(*) FROM classifications").fetchone()[0],2)

    def test_incomplete_valid_json_metadata_is_unknown_and_preserved(self):
        r=self.completed();p=self.registry.index/(r["id"]+".json")
        p.write_text(json.dumps(dict(version=1,id=r["id"],state="complete",verified=True)))
        self.assertEqual(self.registry.retain(),[])
        self.assertTrue(Path(r["path"]).exists())

    def test_late_reference_prevents_unlink_after_archive_verification(self):
        r=self.completed();calls=[]
        def references(path):
            calls.append(path)
            return [123] if len(calls)>1 else []
        self.registry.reference_check=references
        with self.assertRaises(ValueError):self.registry.archive(r["id"])
        self.assertTrue(Path(r["path"]).exists())
        self.assertEqual(checksum(Path(r["path"]+".recovery.gz"),True),r["sha256"])

    def test_partially_finalized_operation_protects_its_completed_members(self):
        first=self.completed()
        self.registry.capture(self.source,"fixture","operation")
        with self.assertRaises(ValueError):self.registry.archive(first["id"])
        self.assertEqual(self.registry.retain(),[])
        self.assertTrue(Path(first["path"]).exists())

    def test_nested_application_database_is_not_a_disposable_snapshot(self):
        nested=self.registry.root/"fixture/data/email_agent.db"
        nested.parent.mkdir(parents=True)
        nested.write_bytes(self.source.read_bytes())
        with self.assertRaises(ValueError):self.registry.adopt_completed(nested,"owner","proof")
        self.assertTrue(nested.exists())

    def test_archived_member_remains_inspectable_when_another_member_is_pending(self):
        first=self.completed()
        self.registry.archive(first["id"])
        self.registry.capture(self.source,"fixture","operation")
        self.assertEqual(self.registry.archive(first["id"])["state"],"archived")

    def test_restore_cli_publishes_verified_new_file_and_rejects_overwrite(self):
        import importlib.util,sys,io
        from contextlib import redirect_stdout,redirect_stderr
        script=Path(__file__).resolve().parents[1]/"scripts/snapshot_storage.py"
        spec=importlib.util.spec_from_file_location("snapshot_cli_fixture",script)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        module.__file__=str(self.root/"scripts/snapshot_storage.py")
        record=self.completed();saved=self.registry.archive(record["id"])
        target=self.registry.root/"restored/review.db"
        with patch.object(sys,"argv",["snapshot_storage","restore","--id",saved["id"],"--output",str(target)]),redirect_stdout(io.StringIO()):
            module.main()
        self.assertEqual(checksum(target),record["sha256"])
        with patch.object(sys,"argv",["snapshot_storage","restore","--id",saved["id"],"--output",str(target)]),redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            module.main()
        self.assertEqual(checksum(target),record["sha256"])

    def test_incomplete_metadata_never_classifies_as_disposable(self):
        self.assertEqual(category(dict(version=1,state="archived",archive_verified=True)),UNKNOWN_DO_NOT_TOUCH)

    def test_zero_raw_retention_compresses_latest_verified_operation(self):
        r=self.completed()
        self.registry.limits=RetentionLimits(keep_raw=0,min_free_bytes=0)
        self.registry.retain()
        self.assertFalse(Path(r["path"]).exists())
        self.assertEqual(checksum(Path(r["path"]+".recovery.gz"),True),r["sha256"])

    def test_completed_archive_budget_blocks_growth_and_preserves_original(self):
        r=self.completed()
        self.registry.limits=RetentionLimits(keep_raw=0,min_free_bytes=0,max_completed_bytes=1)
        with self.assertRaises(ValueError):self.registry.archive(r["id"])
        self.assertTrue(Path(r["path"]).exists())
