import unittest,importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location("resource_watch",Path(__file__).resolve().parents[1]/"scripts/resource_watch.py")
watch=importlib.util.module_from_spec(spec);spec.loader.exec_module(watch)
class ResourceWatchTests(unittest.TestCase):
 def test_cpu_is_time_window_based_and_never_spans_restart(self):
  before=dict(pid=10,start_ticks=1,cpu_seconds=3)
  after=dict(pid=10,start_ticks=1,cpu_seconds=5)
  self.assertEqual(watch.cpu_delta(before,after,4),50)
  self.assertIsNone(watch.cpu_delta(before,{**after,"start_ticks":2},4))
  self.assertIsNone(watch.cpu_delta(None,after,4))
 def test_missing_process_is_unknown_not_zero(self):
  import tempfile
  with tempfile.TemporaryDirectory() as temp:self.assertIsNone(watch.read_process(12345,Path(temp)))
