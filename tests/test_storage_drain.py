import unittest,tempfile,sqlite3,json
from pathlib import Path
from contextlib import closing
from email_agent.infrastructure.runtime_drain import resume_storage_drain

class StorageDrainTests(unittest.TestCase):
 def test_startup_restores_original_flags_and_only_owned_fence_once(self):
  with tempfile.TemporaryDirectory() as folder:
   r=Path(folder);(r/'data').mkdir();(r/'.runtime').mkdir()
   with closing(sqlite3.connect(r/'data/email_agent.db')) as d,d:
    d.execute('create table automation_accounts(account_id primary key,enabled)');d.executemany('insert into automation_accounts values(?,?)',[('personal',0),('university',0)])
    d.execute('create table automation_events(account_id,stage,status,reason)');d.execute('create table tag_batch_leases(owner)');d.executemany('insert into tag_batch_leases values(?)',[('ours',),('unrelated',)])
   (r/'.runtime/storage-drain.json').write_text(json.dumps({'kind':'storage-relocation-v1','operation':'ours','account_enabled':{'personal':True,'university':False}}))
   self.assertTrue(resume_storage_drain(r));self.assertFalse(resume_storage_drain(r))
   with closing(sqlite3.connect(r/'data/email_agent.db')) as d:
    self.assertEqual(d.execute('select * from automation_accounts order by account_id').fetchall(),[('personal',1),('university',0)])
    self.assertEqual(d.execute('select owner from tag_batch_leases').fetchall(),[('unrelated',)])
    self.assertEqual(d.execute('select count(*) from automation_events').fetchone()[0],2)
 def test_untrusted_drain_shape_fails_without_creating_database(self):
  with tempfile.TemporaryDirectory() as folder:
   r=Path(folder);(r/'.runtime').mkdir();(r/'.runtime/storage-drain.json').write_text('{"kind":"storage-relocation-v1","operation":"x","account_enabled":{"other":true}}')
   with self.assertRaises(ValueError):resume_storage_drain(r)
   self.assertFalse((r/'data/email_agent.db').exists())
if __name__=='__main__':unittest.main()
