import unittest
from email_agent.application.runtime_recovery import RecoveryPolicy
class ColdStartRecoveryTests(unittest.TestCase):
 def test_cold_boot_is_bounded_but_not_restarted_as_a_warm_outage(self):
  p=RecoveryPolicy();self.assertFalse(p.restart_required(100,0,None));self.assertFalse(p.restart_required(281,0,None));self.assertTrue(p.restart_required(701,0,None))
 def test_warm_hang_still_recovers_at_original_deadline(self):
  p=RecoveryPolicy();self.assertFalse(p.restart_required(100,0,{'workers':{'provider:fixture':{'heartbeat_at':100}}}));self.assertFalse(p.restart_required(200,0,None));self.assertFalse(p.restart_required(379,0,None));self.assertTrue(p.restart_required(381,0,None))
if __name__=='__main__':unittest.main()
