"""Regression checks for model contradictions and section vocabulary."""
import unittest
from email_agent.application.direct_review import conflict_reason
from email_agent.application.section_matching import group_meaning

class ClassificationPolicyTests(unittest.TestCase):
    def test_model_rationale_cannot_contradict_its_category(self):
        for domain,intent in [
            ('career','Promotional announcement introducing ChatGPT Work'),
            ('career','Scholarship application confirmation'),
            ('education','A health newsletter with fitness tips'),
            ('people','Automated notification of a new friend'),
            ('shopping','Marketing newsletter advertising products'),
        ]:
            with self.subTest(domain=domain,intent=intent):
                frame=dict(attributes={'category_domain':domain},primary_intent=intent)
                self.assertIsNotNone(conflict_reason(frame,dict(subject='',excerpt='')))

    def test_consistent_decisions_are_not_reclassified_by_guard(self):
        for domain,intent in [
            ('career','Acknowledges receipt of the submitted software engineer application'),
            ('education','Exam results are available for the enrolled course'),
            ('people','A friend asks to meet this weekend'),
            ('promotions','Promotional announcement introducing ChatGPT Work'),
        ]:
            self.assertIsNone(conflict_reason(dict(attributes={'category_domain':domain},primary_intent=intent),dict(subject='',excerpt='')))

    def test_section_variants_share_a_single_identity(self):
        for variants in [
            ['subscription renewal','subscription renewals','subscription confirmations','subscription cancellations','Subscription'],
            ['account alerts','account notifications','account updates'],
            ['statements','billing statements'],
            ['office hours update','office hours notification','office hours schedule'],
            ['exam result available','exam results available','exam results notification'],
        ]:
            self.assertEqual(len({group_meaning(v)[0] for v in variants}),1)
