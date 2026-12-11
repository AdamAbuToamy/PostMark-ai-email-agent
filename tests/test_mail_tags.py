import unittest
from email_agent.domain.mail_tags import TaggedMessage,supported_paths

class TagPathsTests(unittest.TestCase):
 def test_same_rule_works_for_unrelated_domains_without_label_rules(self):
  for root,relationship,purpose in [('r1','team-beacon','needs-approval'),('r2','course-delta','submission-required'),('r3','matter-orbit','awaiting-record')]:
   rows=[TaggedMessage(str(i),root,relationship,purpose) for i in range(3)]
   self.assertEqual(set(supported_paths(rows).values()),{(root,relationship,purpose)})
 def test_root_relationship_and_intersection_have_independent_support(self):
  rows=[TaggedMessage(str(i),'r','entity','action-a' if i<3 else 'action-b') for i in range(5)]
  paths=supported_paths(rows)
  self.assertEqual(paths['0'],('r','entity','action-a'))
  self.assertEqual(paths['4'],('r','entity'))
 def test_action_evidence_from_other_relationships_cannot_publish_a_leaf(self):
  rows=[TaggedMessage(str(i),'r','x' if i<3 else 'y','action' if i%2 else 'another') for i in range(6)]
  self.assertTrue(all(len(p)==2 for p in supported_paths(rows).values()))
 def test_relationship_with_two_messages_stays_at_root_and_is_not_replaced_by_global_action(self):
  rows=[TaggedMessage(str(i),'r','x' if i<2 else 'y','common') for i in range(4)]
  self.assertEqual(set(supported_paths(rows).values()),{('r',)})
 def test_purpose_section_is_supported_when_no_underlying_relationship_exists(self):
  rows=[TaggedMessage(str(i),'r',None,'action') for i in range(3)]
  self.assertEqual(set(supported_paths(rows).values()),{('r','action')})
 def test_duplicate_evidence_and_cross_account_root_identity_cannot_inflate_support(self):
  with self.assertRaises(ValueError):supported_paths([TaggedMessage('m','r')]*3)
  rows=[TaggedMessage(str(i),'r1' if i<2 else 'r2','same','same') for i in range(4)]
  self.assertTrue(all(len(p)==1 for p in supported_paths(rows).values()))

 def test_published_path_accepts_a_new_message_without_recreating_the_section(self):
  row=TaggedMessage('new','r','group','action')
  self.assertEqual(supported_paths([row],published=frozenset({('r','group'),('r','group','action')}))['new'],('r','group','action'))
 def test_published_leaf_does_not_authorize_a_different_parent(self):
  row=TaggedMessage('new','r','other','action')
  self.assertEqual(supported_paths([row],published=frozenset({('r','group'),('r','group','action')}))['new'],('r',))
 def test_names_are_opaque_and_do_not_change_grouping(self):
  original=[TaggedMessage(str(i),'root','relationship','purpose') for i in range(4)]
  renamed=[TaggedMessage(str(i),'arbitrary-root','arbitrary-relationship','arbitrary-purpose') for i in range(4)]
  a=supported_paths(original);b=supported_paths(renamed)
  self.assertEqual({id:len(path) for id,path in a.items()},{id:len(path) for id,path in b.items()})
