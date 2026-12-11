import hashlib,json,os,sqlite3,tempfile,unittest,sys
from contextlib import closing
from pathlib import Path
from email_agent.application.snapshot_retention import RetentionLimits
from dataclasses import asdict
RUNTIME=next(p for p in Path(__file__).resolve().parents if (p/'scripts/snapshot_storage.py').is_file() and (p/'src/email_agent').is_dir())
sys.path.insert(0,str(RUNTIME/'scripts'))
from prepare_native_export import prepare

@unittest.skipUnless(os.name=='nt','Native Windows frozen export')
class NativeStreamingTests(unittest.TestCase):
 def fixture(self,root):
  folder=root/'.runtime/maintenance/offline-transfer/proof';folder.mkdir(parents=True)
  files=[]
  for name in ('email_agent.db','categories.db'):
   p=folder/name
   with closing(sqlite3.connect(p)) as db,db:
    db.execute('CREATE TABLE evidence(account_id TEXT,value TEXT)')
    db.executemany('INSERT INTO evidence VALUES(?,?)',[('personal','preserved personal'),('university','preserved university')])
   files.append(dict(name=name,relative=p.relative_to(root).as_posix(),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),source_identity={'proof':'synthetic'}))
  scripts=root/'scripts';scripts.mkdir()
  import shutil
  runtime=next(p for p in Path(__file__).resolve().parents if (p/'scripts/snapshot_storage.py').is_file() and (p/'src/email_agent').is_dir())
  shutil.copyfile(runtime/'scripts/snapshot_storage.py',scripts/'snapshot_storage.py')
  shutil.copytree(runtime/'src/email_agent',root/'src/email_agent',ignore=shutil.ignore_patterns('__pycache__'))
  return dict(operation='test-native-stream-proof',source_fenced=True,limits=asdict(RetentionLimits()),files=files)
 def test_frozen_transfer_restores_both_accounts_and_keeps_verified_recovery(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);manifest=self.fixture(root);captures=prepare(root,manifest)
   self.assertEqual(len(captures),2)
   for name in ('email_agent.db','categories.db'):
    with closing(sqlite3.connect(root/'data'/name)) as db:
     self.assertEqual(db.execute('SELECT * FROM evidence ORDER BY account_id').fetchall(),[('personal','preserved personal'),('university','preserved university')])
    self.assertEqual(hashlib.sha256((root/'data'/name).read_bytes()).hexdigest(),next(x['sha256'] for x in manifest['files'] if x['name']==name))
   self.assertFalse((root/'.runtime/migration-ready.json').exists())
   for capture in captures:
    record=json.loads((root/'.runtime/maintenance/snapshot-registry'/(capture+'.json')).read_text())
    self.assertTrue(record['archive_verified']);self.assertTrue(Path(record['archive']).is_file())
 def test_tampered_copy_never_publishes_data(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);manifest=self.fixture(root);manifest['files'][0]['sha256']='0'*64
   with self.assertRaisesRegex(ValueError,'changed'):prepare(root,manifest)
   self.assertFalse((root/'data/email_agent.db').exists())
 def test_existing_native_data_is_never_overwritten(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);manifest=self.fixture(root);(root/'data').mkdir();p=root/'data/email_agent.db';p.write_bytes(b'preserve existing authority')
   with self.assertRaisesRegex(ValueError,'already exists'):prepare(root,manifest)
   self.assertEqual(p.read_bytes(),b'preserve existing authority')
