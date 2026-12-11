import json,os,sqlite3,subprocess,tempfile,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry
from email_agent.application.snapshot_retention import RetentionLimits

class RelocatedRecoveryTests(unittest.TestCase):
 def test_capture_through_maintenance_junction_uses_target_and_keeps_wal_rows(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);project=root/'app';target=root/'disk';(project/'.runtime').mkdir(parents=True);target.mkdir();link=project/'.runtime/maintenance'
   if os.name=='nt':
    subprocess.run(['powershell.exe','-NoProfile','-Command',"New-Item -ItemType Junction -Path '"+str(link)+"' -Target '"+str(target)+"' | Out-Null"],check=True,capture_output=True)
   else:os.symlink(target,link,target_is_directory=True)
   try:
    live=root/'live.db'
    with closing(sqlite3.connect(live)) as d:
     d.execute('pragma journal_mode=wal');d.execute('create table mail(id primary key,value)');d.execute("insert into mail values(1,'committed-wal')");d.commit()
     reg=SnapshotRegistry(project,RetentionLimits(min_free_bytes=0));row=reg.capture(live,'fixture','junction-wal')
     self.assertTrue(Path(row['path']).is_relative_to(target));self.assertEqual(reg.root,target)
     with closing(sqlite3.connect(row['path'])) as saved:self.assertEqual(saved.execute('select value from mail').fetchone()[0],'committed-wal')
     self.assertEqual(row['state'],'captured');self.assertFalse(row['verified'])
   finally:
    self.assertEqual(link.resolve(),target);os.rmdir(link) if os.name=='nt' else link.unlink()
 def test_operator_limits_persist_without_overriding_explicit_environment(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'.runtime').mkdir();(root/'.runtime/snapshot-limits.json').write_text(json.dumps({'max_bytes':123456,'min_free_bytes':0}))
   self.assertEqual(SnapshotRegistry(root).limits.max_bytes,123456)
   with patch.dict(os.environ,{'EMAIL_AGENT_SNAPSHOT_MAX_BYTES':'654321'}):self.assertEqual(SnapshotRegistry(root).limits.max_bytes,654321)
 def test_invalid_operator_limits_fail_closed(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'.runtime').mkdir();(root/'.runtime/snapshot-limits.json').write_text('{"max_bytes":true}')
   with self.assertRaises(ValueError):SnapshotRegistry(root)
if __name__=='__main__':unittest.main()
