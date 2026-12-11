from pathlib import Path
from contextlib import closing
import hashlib,sqlite3,tempfile,unittest
from email_agent.infrastructure.runtime_credentials import materialize_provider_environment
from email_agent.infrastructure.private_files import is_private
class RuntimeCredentialMigrationTests(unittest.TestCase):
 def fixture(self,folder,match=True):
  source=folder/'source';target=folder/'target';(source/'data').mkdir(parents=True);target.mkdir()
  secret='synthetic-authorized-test-key';(source/'.env').write_text('GEMINI_API_KEY='+secret+'\n')
  with closing(sqlite3.connect(source/'data/email_agent.db')) as db,db:
   db.execute('CREATE TABLE hybrid_credential_fingerprints(provider TEXT PRIMARY KEY,digest TEXT)');db.execute('INSERT INTO hybrid_credential_fingerprints VALUES(?,?)',('gemini',hashlib.sha256((secret if match else 'other-key').encode()).hexdigest()))
  return source,target,secret
 def test_existing_environment_key_is_preserved_without_changing_saved_evidence(self):
  with tempfile.TemporaryDirectory() as tmp:
   source,target,secret=self.fixture(Path(tmp));before=(source/'data/email_agent.db').read_bytes()
   self.assertEqual(materialize_provider_environment(source,target),['gemini'])
   path=target/'data/hybrid-secrets/gemini';self.assertEqual(path.read_text(),secret);self.assertTrue(is_private(path));self.assertEqual((source/'data/email_agent.db').read_bytes(),before)
 def test_different_credential_cannot_inherit_existing_qualification(self):
  with tempfile.TemporaryDirectory() as tmp:
   source,target,secret=self.fixture(Path(tmp),False)
   with self.assertRaisesRegex(ValueError,'does not match'):materialize_provider_environment(source,target)
   self.assertFalse((target/'data/hybrid-secrets/gemini').exists())
