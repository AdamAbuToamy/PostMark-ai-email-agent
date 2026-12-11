"""A shared slot must not always be consumed by the first configured account."""
import unittest
from collections import Counter
from email_agent.application.worker_scheduling import account_pass


class AccountSchedulingTests(unittest.TestCase):
    def test_one_available_slot_per_pass_reaches_both_accounts(self):
        served=Counter()
        accounts=("personal","university")
        for ordinal in range(10):
            # Other work can leave just one provider slot before throttling.
            served[account_pass(accounts,ordinal)[0]]+=1
        self.assertEqual(served,{"personal":5,"university":5})

    def test_skipping_disabled_account_keeps_the_other_in_every_pass(self):
        for ordinal in range(4):
            eligible=[a for a in account_pass(("personal","university"),ordinal) if a!="personal"]
            self.assertEqual(eligible,["university"])
        self.assertEqual(account_pass((),0),())

    def test_idle_polling_cannot_return_every_quota_window_to_the_same_account(self):
        from email_agent.application.worker_scheduling import FairAccountOrder
        schedule=FairAccountOrder(("personal","university"))
        served=[]
        for _ in range(6):
            for _ in range(6):schedule.order()  # No capacity during cooldown.
            who=schedule.order()[0]
            served.append(who);schedule.served(who)
        self.assertEqual(served,["personal","university"]*3)

    def test_only_actual_service_advances_priority(self):
        from email_agent.application.worker_scheduling import FairAccountOrder
        schedule=FairAccountOrder(("personal","university"))
        self.assertEqual(schedule.order(),schedule.order())
        schedule.served("personal")
        self.assertEqual(schedule.order(),("university","personal"))
        schedule.served("university")
        self.assertEqual(schedule.order(),("personal","university"))
