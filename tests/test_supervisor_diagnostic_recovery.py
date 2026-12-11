import unittest,json,tempfile
from pathlib import Path
from unittest.mock import patch
from email_agent.infrastructure.runtime_host import report
class DiagnosticCheckpointTests(unittest.TestCase):
 def test_temporary_io_error_does_not_end_supervision_or_replace_last_good_status(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'host-status.json';p.write_text('{"saved":true}')
   with patch.object(Path,'write_text',side_effect=OSError('simulated storage outage')):
    with self.assertLogs('postmark.host',level='WARNING'):self.assertFalse(report(p,{'running':True}))
   self.assertEqual(json.loads(p.read_text()),{'saved':True});self.assertTrue(report(p,{'running':True}));self.assertEqual(json.loads(p.read_text()),{'running':True})
 def test_atomic_replace_failure_keeps_last_good_checkpoint_and_retries(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'status.json';self.assertTrue(report(p,{'generation':1}))
   with patch('email_agent.infrastructure.runtime_host.os.replace',side_effect=PermissionError('simulated locked diagnostic file')):
    with self.assertLogs('postmark.host',level='WARNING'):self.assertFalse(report(p,{'generation':2}))
   self.assertEqual(json.loads(p.read_text())['generation'],1);self.assertTrue(report(p,{'generation':2}))
if __name__=='__main__':unittest.main()
