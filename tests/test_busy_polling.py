import unittest,threading
from email_agent.application.worker_scheduling import batch_advanced
from email_agent.application.tag_pipeline import TagPipeline
class BusyPollingTests(unittest.TestCase):
 def test_other_lane_revision_does_not_make_a_busy_lane_spin(self):
  self.assertFalse(batch_advanced({'status':'batch_in_progress','accepted':0},10,11))
  self.assertTrue(batch_advanced({'status':'review_saved','progress':True,'accepted':0},10,10))
  self.assertTrue(batch_advanced({'status':'waiting','accepted':0},10,11))
 def test_busy_hint_uses_same_per_account_live_guard(self):
  pipeline=object.__new__(TagPipeline);pipeline._guards_lock=threading.Lock();guard=threading.Lock();pipeline._account_guards={'personal':guard}
  self.assertFalse(pipeline.in_progress('personal'));guard.acquire()
  try:self.assertTrue(pipeline.in_progress('personal'));self.assertFalse(pipeline.in_progress('university'))
  finally:guard.release()
if __name__=='__main__':unittest.main()
