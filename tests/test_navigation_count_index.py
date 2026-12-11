"""Counts preserve bounded navigation without rebuilding a tree per node."""
import unittest
from unittest.mock import Mock,patch
from email_agent.domain.navigation import ancestry,descendant_ids,descendant_index
from email_agent.application.message_management import MessageManagement

class NavigationCountIndexTests(unittest.TestCase):
 def catalog(self):
  return [dict(id='root',kind='root',parent_id=None,source='approved'),dict(id='section',kind='section',parent_id='root',source='approved'),dict(id='leaf',kind='section',parent_id='section',source='approved'),dict(id='too-deep',kind='section',parent_id='leaf',source='approved'),dict(id='orphan',kind='section',parent_id='missing',source='approved'),dict(id='loop',kind='section',parent_id='loop',source='approved'),dict(id='legacy',kind='legacy',parent_id=None,source='approved')]
 def test_index_matches_valid_ancestry_and_rejects_invalid_branches(self):
  catalog=self.catalog();index=descendant_index(catalog)
  for parent in catalog:
   expected=[n['id'] for n in catalog if any(p['id']==parent['id'] for p in ancestry(n['id'],catalog))]
   self.assertEqual(index.get(parent['id'],[]),expected)
   self.assertEqual(descendant_ids(parent['id'],catalog),expected)
 def test_counts_include_each_descendant_once_and_keep_legacy_fallback(self):
  store=Mock();store.category_counts.return_value={'root':{'new':1,'done':0,'all':1},'section':{'new':0,'done':2,'all':2},'leaf':{'new':3,'done':1,'all':4},'legacy':{'all':5}}
  registry=Mock();registry.categories.return_value=self.catalog()
  service=MessageManagement(Mock(),store,registry,Mock())
  with patch('email_agent.domain.navigation.descendant_index',wraps=descendant_index) as index:
   counts={r['id']:r['counts'] for r in service.categories('personal')}
   self.assertEqual(index.call_count,1)
  self.assertEqual(counts['root'],{'new':4,'done':3,'all':7})
  self.assertEqual(counts['section']['all'],6);self.assertEqual(counts['legacy']['all'],5)
 def test_one_catalog_iteration_builds_map_and_one_walks_nodes(self):
  class Counted(list):
   iterations=0
   def __iter__(self):self.iterations+=1;return super().__iter__()
  catalog=Counted([dict(id='r',kind='root',parent_id=None)]+[dict(id=str(i),kind='section',parent_id='r') for i in range(1000)])
  self.assertEqual(len(descendant_index(catalog)['r']),1001)
  self.assertEqual(catalog.iterations,2)
