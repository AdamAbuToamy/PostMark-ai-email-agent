import unittest
from email_agent.application.message_text import full_sections,current_text

class BodyBoundariesTests(unittest.TestCase):
 def test_initial_sender_caption_is_current_not_an_entire_quoted_message(self):
  body="From: Example Service\n\nSubject: Current notice\n\nTo: Account owner\nYour current account report is ready."
  self.assertIn('current account report',current_text(body))
  self.assertIn('current account report',full_sections(body)['current'])
 def test_actual_forwarded_header_block_and_quoted_history_remain_untrusted_history(self):
  for body in ["From: Someone\nSent: Yesterday\nTo: Another person\nOld report", "FYI\nFrom: Someone\nOld report"]:
   self.assertNotIn('Old report',current_text(body))
   self.assertNotIn('Old report',full_sections(body)['current'])
 def test_quote_markers_alone_supply_no_current_body_evidence(self):
  self.assertFalse(full_sections('> \n> \n>')['current'].strip())
