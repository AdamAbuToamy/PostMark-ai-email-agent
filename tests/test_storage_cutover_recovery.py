import unittest,tempfile,sqlite3,json,os
from pathlib import Path
from contextlib import closing
from email_agent.infrastructure.runtime_storage import repair_storage_junctions
class StorageCutoverRecoveryTests(unittest.TestCase):
 def test_partial_cutover_finishes_missing_links_without_moving_or_replacing_data(self):
  with tempfile.TemporaryDirectory() as folder:
   base=Path(folder);r=base/'app';g=base/'storage';(r/'.runtime').mkdir(parents=True);(g/'data').mkdir(parents=True);(g/'.runtime/maintenance').mkdir(parents=True)
   for name in ('email_agent.db','categories.db'):
    with closing(sqlite3.connect(g/'data'/name)) as d,d:d.execute('create table retained(id)')
   (r/'data.before-storage-fixture').mkdir();(r/'.runtime/maintenance.before-storage-fixture').mkdir();(r/'.runtime/storage-layout.json').write_text(json.dumps({'version':1,'operation':'storage-fixture','target_root':str(g)}))
   try:
    self.assertTrue(repair_storage_junctions(r));self.assertFalse(repair_storage_junctions(r));self.assertEqual((r/'data').resolve(),g/'data');self.assertTrue((r/'data.before-storage-fixture').is_dir())
   finally:
    for p in (r/'data',r/'.runtime/maintenance'):
     if os.path.lexists(p):os.rmdir(p) if os.name=='nt' else p.unlink()
 def test_prepared_layout_does_not_replace_existing_source(self):
  with tempfile.TemporaryDirectory() as folder:
   r=Path(folder)/'app';(r/'.runtime/maintenance').mkdir(parents=True);(r/'data').mkdir();(r/'.runtime/storage-layout.json').write_text(json.dumps({'version':1,'operation':'storage-fixture','target_root':str(Path(folder)/'target')}))
   self.assertFalse(repair_storage_junctions(r));self.assertEqual((r/'data').resolve(),r/'data')
 def test_activated_layout_repairs_missing_link_after_originals_were_moved(self):
  with tempfile.TemporaryDirectory() as folder:
   base=Path(folder);r=base/'app';g=base/'storage';(r/'.runtime').mkdir(parents=True);(g/'data').mkdir(parents=True);(g/'.runtime/maintenance').mkdir(parents=True)
   for name in ('email_agent.db','categories.db'):
    with closing(sqlite3.connect(g/'data'/name)) as d,d:d.execute('create table retained(id)')
   (r/'.runtime/storage-layout.json').write_text(json.dumps({'version':1,'operation':'storage-fixture','target_root':str(g),'activated':True}))
   try:
    self.assertTrue(repair_storage_junctions(r));self.assertEqual((r/'data').resolve(),g/'data');self.assertFalse((r/'data.before-storage-fixture').exists())
   finally:
    for p in (r/'data',r/'.runtime/maintenance'):
     if os.path.lexists(p):os.rmdir(p) if os.name=='nt' else p.unlink()
 def test_activated_layout_rejects_replacement_local_directory(self):
  with tempfile.TemporaryDirectory() as folder:
   base=Path(folder);r=base/'app';g=base/'storage';(r/'.runtime').mkdir(parents=True);(r/'data').mkdir();(g/'data').mkdir(parents=True)
   (r/'.runtime/storage-layout.json').write_text(json.dumps({'version':1,'operation':'storage-fixture','target_root':str(g),'activated':True}))
   with self.assertRaisesRegex(ValueError,'must remain'):repair_storage_junctions(r)
   self.assertEqual(list((r/'data').iterdir()),[])
 def test_unavailable_volume_refuses_empty_local_replacement(self):
  with tempfile.TemporaryDirectory() as folder:
   r=Path(folder)/'app';(r/'.runtime').mkdir(parents=True)
   (r/'.runtime/storage-layout.json').write_text(json.dumps({'version':1,'operation':'storage-fixture','target_root':str(Path(folder)/'offline-volume'),'activated':True}))
   with self.assertRaisesRegex(ValueError,'unavailable'):repair_storage_junctions(r)
   self.assertFalse((r/'data').exists())
if __name__=='__main__':unittest.main()
