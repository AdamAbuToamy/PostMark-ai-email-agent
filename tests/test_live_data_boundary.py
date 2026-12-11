import os,unittest,tempfile,subprocess
from pathlib import Path
from email_agent.infrastructure.database.snapshot_registry import SnapshotRegistry
class LiveDataBoundaryTests(unittest.TestCase):
 def test_maintenance_alias_cannot_reclassify_live_data_as_disposable_recovery(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'.runtime').mkdir();data=root/'data';data.mkdir();live=data/'retain.txt';live.write_text('fixture-retain');link=root/'.runtime/maintenance'
   if os.name=='nt':subprocess.run(['powershell.exe','-NoProfile','-Command',"New-Item -ItemType Junction -Path '"+str(link)+"' -Target '"+str(data)+"' | Out-Null"],check=True,capture_output=True)
   else:link.symlink_to(data,target_is_directory=True)
   try:
    with self.assertRaises(ValueError):SnapshotRegistry(root)
    self.assertEqual(live.read_text(),'fixture-retain');self.assertFalse((data/'snapshot-registry').exists())
   finally:os.rmdir(link) if os.name=='nt' else link.unlink()
if __name__=='__main__':unittest.main()
