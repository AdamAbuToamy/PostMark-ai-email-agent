import json
import sqlite3
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock
from email_agent.infrastructure.database.tag_store import SQLiteTagStore

class TagUndoneLookupTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE semantic_taxonomy_proposals(account_id,status,payload)')
        @contextmanager
        def connect():yield self.db
        self.semantic=SimpleNamespace(connect=connect,proposals=Mock(side_effect=AssertionError('full history scan')))
        self.store=SQLiteTagStore(self.semantic,None)
        self.store.concepts=lambda account:{'r':{'state':'published'}}
        self.store.published_paths=lambda account:{}
    def add(self,account='personal',status='undone',source='tag_pipeline',path=None):
        self.db.execute('INSERT INTO semantic_taxonomy_proposals VALUES(?,?,?)',(account,status,json.dumps({'source':source,'tag_path':path or ['r']})))
    def test_undone_path_still_blocks_recreation(self):
        self.add();self.assertIsNone(self.store.propose_node('personal',('r',),[]))
        self.semantic.proposals.assert_not_called()
    def test_other_account_status_source_or_path_does_not_block(self):
        self.add(account='university');self.add(status='suggested');self.add(source='other');self.add(path=['different'])
        with self.assertRaisesRegex(ValueError,'Three distinct'):self.store.propose_node('personal',('r',),[])
        self.semantic.proposals.assert_not_called()
    def test_unicode_path_uses_exact_list_identity(self):
        name='\u05e2\u05d1\u05e8\u05d9\u05ea'
        self.add(path=['r',name]);self.store.concepts=lambda account:{name:{'state':'published'}}
        self.assertIsNone(self.store.propose_node('personal',('r',name),[]))
