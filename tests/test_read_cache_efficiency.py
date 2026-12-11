"""Revision-scoped reuse never bypasses changes to evidence or manual choices."""
import unittest,sqlite3
from unittest.mock import patch
from email_agent.infrastructure.database.read_revisions import initialize_read_revisions
import test_intelligent_organization as groups
import test_category_dimensions as facets

class GroupReadCacheTests(unittest.TestCase):
    setUp=groups.GroupTests.setUp
    add=groups.GroupTests.add
    def test_unchanged_read_skips_snapshot_and_other_account_changes(self):
        initialize_read_revisions(self.path);expected=self.service.overview('personal')
        with patch.object(self.service.store,'snapshot',side_effect=AssertionError('full snapshot repeated')):
            self.assertEqual(self.service.overview('personal'),expected)
            self.messages.save(groups.EmailMessage('other-account','university','sender@example.test','Synthetic'))
            self.assertEqual(self.service.overview('personal'),expected)
    def test_changed_content_labels_and_manual_protection_invalidate(self):
        initialize_read_revisions(self.path);self.service.overview('personal')
        with patch.object(self.service.store,'snapshot',wraps=self.service.store.snapshot) as read:
            self.messages.record_search_content('personal','0','New complete evidence',complete=True);self.service.overview('personal');self.assertEqual(read.call_count,1)
            self.messages.update_labels('personal','0',('TRASH',));self.assertEqual(self.service.overview('personal')['summary']['indexed'],7);self.assertEqual(read.call_count,2)
            self.store.management.protect('personal','message','1','Explicit user choice');self.service.overview('personal');self.assertEqual(read.call_count,3)
    def test_unchanged_sql_update_does_not_invalidate(self):
        initialize_read_revisions(self.path);self.service.overview('personal');before=self.service.store.revision('personal')
        with self.service.store.management.connect() as db:db.execute("UPDATE messages SET subject=subject WHERE account_id='personal'")
        self.assertEqual(self.service.store.revision('personal'),before)

    def test_long_lived_policy_change(self):
        initialize_read_revisions(self.path);self.service.overview('personal')
        self.service.exclusions=lambda _:['example.org']
        from email_agent.application.organization import assess
        with patch('email_agent.application.organization.assess',wraps=assess) as run:
            self.service.overview('personal');self.assertEqual(run.call_count,8)

class FacetReadCacheTests(unittest.TestCase):
    setUp=facets.CategoryDimensionTests.setUp
    api=facets.CategoryDimensionTests.api
    add=facets.CategoryDimensionTests.add
    seed=facets.CategoryDimensionTests.seed
    def test_cached_facets_do_not_read_bodies_again(self):
        self.api();self.seed()
        from email_agent.infrastructure.database.canonical_mailbox import canonical_mailbox,_projections
        _projections.clear();calls=[];connect=sqlite3.connect
        class CountConnection(sqlite3.Connection):
            def execute(self,sql,*args,**kwargs):
                if sql.startswith('SELECT body_text FROM message_search_content'):calls.append(1)
                return super().execute(sql,*args,**kwargs)
        def counted(*args,**kwargs):kwargs['factory']=CountConnection;return connect(*args,**kwargs)
        with patch('email_agent.infrastructure.database.canonical_mailbox.sqlite3.connect',counted):
            first=canonical_mailbox(self.messages.database_path,'personal','shopping',['shopping','orders'],'all','','newest',0,50);self.assertGreater(len(calls),0);calls.clear()
            self.assertEqual(canonical_mailbox(self.messages.database_path,'personal','shopping',['shopping','orders'],'all','','newest',0,50),first);self.assertEqual(calls,[])
            self.messages.record_search_content('personal','parcel','Changed complete evidence',complete=True)
            canonical_mailbox(self.messages.database_path,'personal','shopping',['shopping','orders'],'all','','newest',0,50);self.assertGreater(len(calls),0)
