"""Historical retirement requires tested authoritative recovery and state coverage."""
from pathlib import Path
from contextlib import closing
import gzip,hashlib,json,sqlite3,tempfile,unittest,os
from email_agent.infrastructure.database.recovery_coverage import compare_snapshot,preserve_historical_delta
from email_agent.infrastructure.database.verified_retirement import VerifiedRetirement
from email_agent.infrastructure.database.snapshot_registry import identity,checksum

class RetirementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.path=self.root/".runtime/maintenance/old/snapshot.db";self.path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("CREATE TABLE messages(account_id TEXT,message_id TEXT,subject TEXT,PRIMARY KEY(account_id,message_id))")
            db.execute("INSERT INTO messages VALUES('personal','a','mail')")
            db.execute("CREATE TABLE classification_audit(id INTEGER PRIMARY KEY,payload BLOB)")
            db.execute("INSERT INTO classification_audit VALUES(1,'original decision')")
        self.baseline=self.root/".runtime/recovery";self.baseline.mkdir()
        (self.baseline/"email_agent.db").write_bytes(self.path.read_bytes())
        self.archive=self.baseline/"verified-recovery.tar.gz";self.archive.write_bytes(b"verified recovery fixture")
        self.journal=self.root/".runtime/retirement.jsonl"
        self.cleaner=VerifiedRetirement(self.root,self.archive,checksum(self.archive),self.journal,reference_check=lambda _:[],dependency_check=lambda _:False)

    def proof(self):return compare_snapshot(self.path,self.baseline)

    def test_full_audit_and_email_coverage_allows_retirement(self):
        before=checksum(self.baseline/"email_agent.db");proof=self.proof()
        self.assertTrue(proof["verified"])
        self.assertEqual(self.cleaner.remove(self.path,proof,identity(self.path))["status"],"deleted")
        self.assertEqual(checksum(self.baseline/"email_agent.db"),before)

    def test_different_historical_audit_is_not_discarded(self):
        with closing(sqlite3.connect(self.path)) as db,db:db.execute("INSERT INTO classification_audit VALUES(2,'unique approval')")
        proof=self.proof();self.assertFalse(proof["verified"])
        with self.assertRaises(ValueError):self.cleaner.remove(self.path,proof,identity(self.path))
        self.assertTrue(self.path.exists())

    def test_exact_supplement_preserves_unique_audit_then_allows_retirement(self):
        with closing(sqlite3.connect(self.path)) as db,db:db.execute("INSERT INTO classification_audit VALUES(2,?)",(b"unique binary approval",))
        proof=self.proof();supplement=preserve_historical_delta(self.path,self.baseline,proof,self.baseline/"delta.jsonl.gz")
        self.assertEqual(supplement["rows"],1)
        with gzip.open(supplement["path"],"rt") as f:
            record=json.loads(next(f));self.assertEqual(record["table"],"classification_audit")
            self.assertIn("blob_base64",record["values"][1])
        proof.update(verified=True,supplement=supplement)
        self.cleaner.remove(self.path,proof,identity(self.path));self.assertTrue(Path(supplement["path"]).exists())

    def test_uncovered_mail_never_becomes_disposable(self):
        with closing(sqlite3.connect(self.path)) as db,db:db.execute("INSERT INTO messages VALUES('personal','important','only here')")
        proof=self.proof();self.assertFalse(proof["verified"])
        self.assertIsNone(preserve_historical_delta(self.path,self.baseline,proof,self.baseline/"delta.gz"))
        proof["verified"]=True
        with self.assertRaises(ValueError):self.cleaner.remove(self.path,proof,identity(self.path))
        self.assertTrue(self.path.exists())

    def test_active_database_and_wal_are_outside_cleanup_roots(self):
        data=self.root/"data";data.mkdir();active=data/"email_agent.db";active.write_bytes(self.path.read_bytes())
        for path in [active,Path(str(active)+"-wal"),Path(str(active)+"-shm")]:
            if not path.exists():path.write_bytes(b"active state")
            proof=dict(path=str(path),verified=True,checks=[dict(table="messages",missing=0)])
            with self.assertRaises(ValueError):self.cleaner.remove(path,proof,identity(path))
            self.assertTrue(path.exists())

    def test_active_and_pending_dependencies_are_protected(self):
        for attribute in ["reference_check","dependency_check"]:
            original=getattr(self.cleaner,attribute)
            setattr(self.cleaner,attribute,lambda _:True)
            with self.assertRaises(ValueError):self.cleaner.remove(self.path,self.proof(),identity(self.path))
            setattr(self.cleaner,attribute,original)

    def test_changed_file_and_shared_links_are_protected(self):
        expected=identity(self.path);self.path.touch()
        with self.assertRaises(ValueError):self.cleaner.remove(self.path,self.proof(),expected)
        os.link(self.path,self.path.parent/"shared.db")
        with self.assertRaises(ValueError):self.cleaner.remove(self.path,self.proof(),identity(self.path))

    def test_baseline_change_and_wrong_certificate_are_protected(self):
        proof=self.proof();proof["path"]=str(self.root/"other.db")
        with self.assertRaises(ValueError):self.cleaner.remove(self.path,proof,identity(self.path))
        self.archive.write_bytes(b"changed")
        with self.assertRaises(ValueError):self.cleaner.remove(self.path,self.proof(),identity(self.path))

    def test_unknown_schema_and_missing_recovery_are_not_eligible(self):
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("CREATE TABLE user_decisions(id PRIMARY KEY,decision)")
            db.execute("INSERT INTO user_decisions VALUES(1,'important')")
        proof=self.proof();self.assertFalse(proof["verified"])
        self.assertIsNone(preserve_historical_delta(self.path,self.baseline,proof,self.baseline/"unknown.gz"))
        with self.assertRaises(ValueError):VerifiedRetirement(self.root,self.archive,"bad",self.journal)

    def test_repeated_cleanup_is_idempotent(self):
        proof=self.proof();expected=identity(self.path)
        self.cleaner.remove(self.path,proof,expected)
        self.assertEqual(self.cleaner.remove(self.path,proof,expected)["status"],"already_absent")

    def test_corrupted_supplement_does_not_authorize_removal(self):
        with closing(sqlite3.connect(self.path)) as db,db:db.execute("INSERT INTO classification_audit VALUES(2,'unique')")
        proof=self.proof();supplement=preserve_historical_delta(self.path,self.baseline,proof,self.baseline/"delta.gz")
        Path(supplement["path"]).write_bytes(b"corrupted")
        proof.update(verified=True,supplement=supplement)
        with self.assertRaises((ValueError,OSError,EOFError)):self.cleaner.remove(self.path,proof,identity(self.path))
        self.assertTrue(self.path.exists())
