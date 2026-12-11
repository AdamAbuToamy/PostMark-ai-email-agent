"""Existing approved-parent sections must not wait for unrelated root surveys."""
import unittest
from unittest.mock import Mock,patch
import test_section_reuse_coverage as fixture
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.navigation_discovery import NavigationDiscovery
from email_agent.application.section_planning import CollectionSectionPlanner
from email_agent.application.semantic_fit import SemanticFitService,scope_hash

class SectionSchedulingTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.SectionReuseCoverageTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.store=self.case.store;self.work=self.case.case.work
  self.agent=HybridOrganizer(self.work,self.case.case.engine,Mock())
 def test_existing_section_can_publish_while_unrelated_root_survey_is_pending(self):
  def verify(service,account,pairs,*args):return {(r['message_id'],scope_hash(n)):self.case.proof(r,n) for r,n in pairs}
  with patch.object(SemanticFitService,'verify',verify),patch.object(NavigationDiscovery,'ensure',side_effect=AssertionError('Root discovery cannot block an already evidenced approved-parent placement')):
   result=self.agent.batch('personal',provider='mistral')
  self.assertEqual(result['applied'],1)
  self.assertEqual({r['decision']['category_id'] for r in self.store.snapshot('personal')},{self.case.child['id']})
 def test_no_section_work_preserves_root_discovery_requirement(self):
  with patch.object(CollectionSectionPlanner,'step',return_value=None),patch.object(NavigationDiscovery,'ensure',return_value=dict(status='navigation_verification_pending')) as survey:
   result=self.agent.batch('personal',provider='mistral')
  self.assertEqual(result['status'],'navigation_verification_pending');survey.assert_called_once()
 def test_waiting_section_verification_does_not_starve_other_work(self):
  before=[r['decision'] for r in self.store.snapshot('personal')]
  with patch.object(CollectionSectionPlanner,'step',return_value=dict(status='sections_verification_pending',applied=0)),patch.object(NavigationDiscovery,'ensure',return_value=dict(status='navigation_read')) as survey:
   result=self.agent.batch('personal',provider='mistral')
  self.assertEqual(result['status'],'navigation_read');survey.assert_called_once()
  self.assertEqual(before,[r['decision'] for r in self.store.snapshot('personal')])
