"""Atomic explicit category CRUD, reanalysis and undo; no provider calls."""
import json,sqlite3,unittest
import test_canonical_taxonomy as fixture
from email_agent.application.manual_categories import ManualCategories
from email_agent.infrastructure.database.manual_categories import SQLiteManualCategories
from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore

class ManualCategoryTests(unittest.TestCase):
    setUp=fixture.CanonicalMigrationTests.setUp
    add=fixture.CanonicalMigrationTests.add
    service=fixture.CanonicalMigrationTests.service
    assignments=fixture.CanonicalMigrationTests.assignments
    def manual(self):
        taxonomy=self.service();taxonomy.migrate(taxonomy.preview()['id'])
        SQLiteHybridStore(self.path).initialize()
        return ManualCategories(SQLiteManualCategories(self.path,self.root/'data/categories.db'))
    def create(self,service,name='Synthetic category',parent=None,request='create-request-00001'):
        return service.create('personal',name,'file-text',parent,True,request)
    def test_create_is_scoped_idempotent_and_explicit(self):
        s=self.manual()
        with self.assertRaises(ValueError):s.create('personal','Name','file-text',None,False,'create-request-00001')
        a=self.create(s);self.assertEqual(a,self.create(s));self.assertEqual(a['kind'],'root')
        self.assertTrue(any(c['id']==a['id'] for c in self.management.categories('personal')))
        self.assertFalse(any(c['id']==a['id'] for c in self.management.categories('university')))
        with self.assertRaises(ValueError):self.create(s,request='create-request-00002')
        section=self.create(s,'Nested section',a['id'],'create-request-00003');self.assertEqual(section['parent_id'],a['id'])
        with self.assertRaises(ValueError):s.create('university','Foreign child','file-text',a['id'],True,'create-request-00004')
    def test_removal_requeues_only_its_messages_and_undo_preserves_new_manual_choices(self):
        s=self.manual();a=self.create(s);self.add('a','Synthetic evidence');self.add('b','Synthetic evidence');self.add('unrelated','Synthetic evidence')
        with self.store.connect() as db,db:
            db.execute("UPDATE message_category_assignments SET category_id=?,source='manual',status='classified' WHERE message_id IN ('a','b')",(a['id'],))
        for id in ('a','b'):self.messages.record_search_content('personal',id,'Synthetic complete content.',complete=True)
        old=self.assignments();p=s.preview_removal('personal',a['id']);self.assertEqual((p['messages'],p['manual']),(2,2))
        with self.assertRaises(ValueError):s.remove('personal',a['id'],p['fingerprint'],False,'remove-request-00001')
        result=s.remove('personal',a['id'],p['fingerprint'],True,'remove-request-00001');self.assertEqual(result['queued'],2)
        self.assertEqual(result,s.remove('personal',a['id'],p['fingerprint'],True,'remove-request-00001'))
        with self.store.connect() as db,db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hybrid_tasks WHERE message_id IN ('a','b') AND status='waiting_cloud'").fetchone()[0],2)
            db.execute("UPDATE message_category_assignments SET category_id='finance',source='manual',status='classified' WHERE message_id='b'")
        undone=s.undo('personal',result['operation_id'],True);self.assertEqual((undone['restored'],undone['preserved_newer_decisions']),(1,1))
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT category_id,source FROM message_category_assignments WHERE message_id='a'").fetchone()[:],(a['id'],'manual'))
            self.assertEqual(db.execute("SELECT category_id,source FROM message_category_assignments WHERE message_id='b'").fetchone()[:],('finance','manual'))
        self.assertEqual(undone,s.undo('personal',result['operation_id'],True))
    def test_section_reuses_parent_and_trash_is_not_sent_for_reanalysis(self):
        s=self.manual();a=self.create(s,parent='finance');self.add('a','Synthetic invoice')
        with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id=?,source='manual' WHERE message_id='a'",(a['id'],))
        p=s.preview_removal('personal',a['id']);r=s.remove('personal',a['id'],p['fingerprint'],True,'remove-request-00001');self.assertEqual(r['queued'],0);self.assertTrue(r['reused_parent'])
        s.undo('personal',r['operation_id'],True)
        root=self.create(s,'Second synthetic',request='create-request-00002')
        with self.store.connect() as db,db:
            db.execute("UPDATE message_category_assignments SET category_id=? WHERE message_id='a'",(root['id'],));db.execute("UPDATE messages SET label_ids='[\"TRASH\"]' WHERE message_id='a'")
        p=s.preview_removal('personal',root['id']);r=s.remove('personal',root['id'],p['fingerprint'],True,'remove-request-00002');self.assertEqual(r['queued'],0);self.assertEqual(r['in_trash'],1)
    def test_changed_preview_scope_and_cross_account_and_system_categories_are_blocked(self):
        s=self.manual();a=self.create(s);p=s.preview_removal('personal',a['id']);self.add('later','Synthetic')
        with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id=? WHERE message_id='later'",(a['id'],))
        with self.assertRaises(ValueError):s.remove('personal',a['id'],p['fingerprint'],True,'remove-request-00001')
        with self.assertRaises(ValueError):s.preview_removal('university',a['id'])
        for id in ('people','finance','other'):
            with self.assertRaises(ValueError):s.preview_removal('personal',id)
    def test_atomic_failure_keeps_category_assignments_and_tasks(self):
        s=self.manual();a=self.create(s);self.add('a','Synthetic')
        with self.store.connect() as db,db:
            db.execute("UPDATE message_category_assignments SET category_id=? WHERE message_id='a'",(a['id'],))
            db.execute("CREATE TRIGGER fail_remove BEFORE INSERT ON canonical_taxonomy_audit WHEN NEW.action='category_removed' BEGIN SELECT RAISE(ABORT,'forced'); END")
        before=self.assignments();p=s.preview_removal('personal',a['id'])
        with self.assertRaises(sqlite3.IntegrityError):s.remove('personal',a['id'],p['fingerprint'],True,'remove-request-00001')
        self.assertEqual(before,self.assignments());self.assertEqual(p['messages'],s.preview_removal('personal',a['id'])['messages'])
        with self.store.connect() as db,db:db.execute('DROP TRIGGER fail_remove')
        restarted=ManualCategories(SQLiteManualCategories(self.path,self.root/'data/categories.db'))
        self.assertEqual(restarted.remove('personal',a['id'],p['fingerprint'],True,'remove-request-00001')['status'],'removed')
    def test_section_names_are_unique_within_parent_and_can_repeat_between_roots(self):
        s=self.manual();one=self.create(s,'One',request='create-parent-one-01');two=self.create(s,'Two',request='create-parent-two-02')
        a=self.create(s,'Receipts',one['id'],'create-child-one-01');b=self.create(s,'Receipts',two['id'],'create-child-two-02')
        self.assertNotEqual(a['id'],b['id'])
        with self.assertRaises(ValueError):self.create(s,'Receipts',one['id'],'create-child-dup-01')
