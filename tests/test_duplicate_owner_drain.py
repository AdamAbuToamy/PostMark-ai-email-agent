import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from email_agent.infrastructure.runtime_host import run
class DuplicateOwnerDrainTests(unittest.TestCase):
 def test_second_launcher_does_not_restore_the_active_migration_drain(self):
  with tempfile.TemporaryDirectory() as folder:
   with patch('email_agent.infrastructure.runtime_host.file_lock.flock',side_effect=BlockingIOError),patch('email_agent.infrastructure.runtime_drain.resume_storage_drain') as resume:
    run(Path(folder),51321)
   resume.assert_not_called()
if __name__=='__main__':unittest.main()
