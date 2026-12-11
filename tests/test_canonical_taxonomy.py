"""Canonical roots are an additive, recoverable projection of historical categories."""
import json,sqlite3,unittest
import test_local_organization_agent as fixture
from email_agent.application.canonical_taxonomy import CanonicalTaxonomy
from email_agent.infrastructure.database.canonical_taxonomy_store import SQLiteCanonicalTaxonomyStore
from email_agent.domain.canonical_taxonomy import PRIMARY_IDS
from email_agent.application.local_organization_agent import LocalOrganizationAgent

class CanonicalMigrationTests(unittest.TestCase):
    setUp=fixture.LocalAgentTests.setUp
    add=fixture.LocalAgentTests.add
    seed=fixture.LocalAgentTests.seed
    prepare=fixture.LocalAgentTests.prepare
    def service(self):
        store=SQLiteCanonicalTaxonomyStore(self.path,self.root/'data/categories.db');store.initialize();return CanonicalTaxonomy(store)
    def assignments(self):
        with self.store.connect() as db:return [tuple(r) for r in db.execute('SELECT * FROM message_category_assignments ORDER BY account_id,message_id')]
    def test_dry_run_apply_restart_and_rollback_never_rewrite_assignments(self):
        self.add('manual','Synthetic record');before=self.assignments();service=self.service();plan=service.preview()
        self.assertFalse(service.snapshot('personal')['enabled']);self.assertEqual(self.assignments(),before)
        self.assertEqual(plan['assignments_migrated'],0)
        service.migrate(plan['id']);self.assertEqual(service.migrate(plan['id'])['status'],'applied')
        snap=self.service().snapshot('personal');self.assertEqual({r['id'] for r in snap['roots']},PRIMARY_IDS)
        self.assertEqual(len(snap['roots']),8);self.assertEqual(self.assignments(),before)
        self.assertEqual(service.rollback(plan['id'])['status'],'rolled_back');self.assertEqual(self.assignments(),before)
    def test_ambiguous_manual_category_is_retained_and_mapping_requires_confirmation(self):
        with self.store.connect() as db,db:db.execute("INSERT INTO taxonomy.categories VALUES('custom_private','Synthetic custom','approved','file-text')");db.execute("INSERT INTO taxonomy.local_category_accounts VALUES('custom_private','personal')")
        service=self.service();plan=service.preview();self.assertIn('custom_private',[c['id'] for c in plan['review']]);service.migrate(plan['id'])
        with self.assertRaises(ValueError):service.map_section('personal','custom_private','finance',False)
        with self.assertRaises(ValueError):service.map_section('university','custom_private','finance',True)
        service.map_section('personal','custom_private','finance',True)
        self.assertEqual(next(c for c in service.snapshot('personal')['sections'] if c['id']=='custom_private')['parent_id'],'finance')
    def test_failed_cross_file_migration_rolls_back_and_same_preview_can_resume(self):
        service=self.service();plan=service.preview()
        with self.store.connect() as db,db:db.execute("CREATE TRIGGER taxonomy.fail_root BEFORE INSERT ON categories WHEN NEW.id='finance' BEGIN SELECT RAISE(ABORT,'forced failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):service.migrate(plan['id'])
        self.assertFalse(service.snapshot('personal')['enabled']);self.assertEqual(service.snapshot('personal')['roots'],[])
        with self.store.connect() as db,db:db.execute('DROP TRIGGER taxonomy.fail_root')
        self.assertEqual(self.service().migrate(plan['id'])['status'],'applied')
    def test_automated_section_requires_user_approval_and_parent(self):
        proposal=self.prepare();service=self.service();service.migrate(service.preview()['id'])
        self.store.local_policy('personal',True,True,'Synthetic standing local consent')
        revision=self.store.revise_proposal('personal',proposal['id'],proposal['fingerprint'],'Research records','career')
        proposal={**proposal,'fingerprint':revision['fingerprint']}
        agent=LocalOrganizationAgent(self.engine,self.store)
        self.assertEqual(agent.step('personal')['applied'],0)
        self.store.decide('personal',proposal['id'],proposal['fingerprint'],True,authority='standing_policy')
        with self.assertRaisesRegex(ValueError,'Explicit user approval'):self.store.apply('personal',proposal['id'])
        self.store.decide('personal',proposal['id'],proposal['fingerprint'],True,authority='user')
        self.assertEqual(self.store.apply('personal',proposal['id'])['status'],'applied')
        self.assertTrue(any(c['parent_id']=='career' and c['name']=='Research records' for c in service.snapshot('personal')['sections']))
    def test_model_cannot_rename_or_retire_primary_categories(self):
        self.prepare();service=self.service();service.migrate(service.preview()['id'])
        with self.assertRaisesRegex(ValueError,'Canonical roots'):
            self.engine.propose_change('personal',dict(action='rename',name='Different',sources=['finance'],message_ids=['personal-0','personal-1'],dimension=None,reason='Synthetic'))
        with self.assertRaises(ValueError):service.customize_root('finance','Money',False)
        self.assertEqual(service.customize_root('finance','Money',True)['name'],'Money')
    def test_missing_parent_is_rejected_before_recording_approval(self):
        proposal=self.prepare();service=self.service();service.migrate(service.preview()['id'])
        with self.assertRaisesRegex(ValueError,'Choose a canonical parent'):
            self.store.decide('personal',proposal['id'],proposal['fingerprint'],True)
        self.assertEqual(next(p for p in self.store.proposals('personal') if p['id']==proposal['id'])['status'],'suggested')
    def test_root_mailbox_aggregates_existing_sections_without_changing_membership(self):
        self.add('legacy-bill','Known financial record');service=self.service();service.migrate(service.preview()['id'])
        with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id='bills',source='manual',status='classified' WHERE message_id='legacy-bill'")
        before=self.assignments();rows=self.management.mailbox('personal','finance',state='all')
        self.assertIn('legacy-bill',[r['message_id'] for r in rows['items']]);self.assertEqual(rows['discovery']['analyzed'],0)
        self.assertEqual(next(r for r in rows['items'] if r['message_id']=='legacy-bill')['primary_category_id'],'finance')
        self.assertEqual(self.assignments(),before)
        self.assertNotIn('legacy-bill',[r['message_id'] for r in self.management.mailbox('university','finance',state='all')['items']])
    def test_permanent_section_rollback_restores_parent_metadata(self):
        proposal=self.prepare();service=self.service();service.migrate(service.preview()['id']);self.store.local_policy('personal',True,True,'synthetic')
        r=self.store.revise_proposal('personal',proposal['id'],proposal['fingerprint'],'Research records','career')
        self.engine.decide('personal',proposal['id'],r['fingerprint'],True)
        created=next(c for c in service.snapshot('personal')['sections'] if c['name']=='Research records')
        self.assertEqual(self.store.undo_local_change('personal',proposal['id'])['status'],'undone')
        self.assertNotIn(created['id'],[c['id'] for c in service.snapshot('personal')['sections']])
        with self.store.connect() as db:self.assertFalse(db.execute('SELECT 1 FROM taxonomy.section_aliases WHERE category_id=?',(created['id'],)).fetchone())

    def legacy_category(self,id='custom_root',scoped=True):
        with self.store.connect() as db,db:
            db.execute("INSERT INTO taxonomy.categories VALUES(?,?,'approved','file-text')",(id,'Synthetic '+id))
            if scoped:db.execute("INSERT INTO taxonomy.local_category_accounts VALUES(?,'personal')",(id,))
        return id

    def test_existing_legacy_category_can_be_promoted_without_reassignment(self):
        id=self.legacy_category();self.add('retained','Synthetic retained message')
        with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id=?,source='manual' WHERE message_id='retained'",(id,))
        service=self.service();service.migrate(service.preview()['id']);before=self.assignments()
        with self.assertRaises(ValueError):service.map_section('personal',id,'__root__',False)
        with self.assertRaises(ValueError):service.map_section('university',id,'__root__',True)
        result=service.map_section('personal',id,'__root__',True);self.assertEqual(result['assignments_changed'],0)
        roots=self.service().snapshot('personal')['roots'];self.assertEqual(len(roots),9)
        root=next(c for c in roots if c['id']==id);self.assertEqual((root['name'],root['icon_key']),('Synthetic '+id,'file-text'))
        self.assertEqual(self.assignments(),before)
        service.map_section('personal',id,'__root__',True)
        with service.store.connect() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM canonical_taxonomy_audit WHERE action='legacy_category_promoted'").fetchone()[0],1)
        self.assertNotIn(id,[c['id'] for c in service.snapshot('university')['roots']])
        self.assertTrue(any(c['id']==id and c['kind']=='root' for c in self.management.categories('personal')))

    def test_promotion_is_atomic_and_restart_retry_recovers(self):
        id=self.legacy_category(scoped=False);service=self.service();service.migrate(service.preview()['id'])
        with service.store.connect() as db,db:db.execute("CREATE TRIGGER fail_promotion BEFORE INSERT ON canonical_taxonomy_audit WHEN NEW.action='legacy_category_promoted' BEGIN SELECT RAISE(ABORT,'forced'); END")
        with self.assertRaises(sqlite3.IntegrityError):service.map_section('personal',id,'__root__',True)
        self.assertIn(id,[c['id'] for c in service.snapshot('personal')['unmapped']])
        with service.store.connect() as db,db:
            self.assertFalse(db.execute('SELECT 1 FROM taxonomy.local_category_accounts WHERE category_id=?',(id,)).fetchone())
            db.execute('DROP TRIGGER fail_promotion')
        self.assertEqual(self.service().map_section('personal',id,'__root__',True)['kind'],'root')

    def test_promoted_root_accepts_explicit_sections_and_preserves_canonical_roots(self):
        root=self.legacy_category();child=self.legacy_category('custom_child');service=self.service();service.migrate(service.preview()['id'])
        service.map_section('personal',root,'__root__',True);service.map_section('personal',child,root,True)
        self.assertEqual(next(c for c in service.snapshot('personal')['sections'] if c['id']==child)['parent_id'],root)
        with self.assertRaises(ValueError):service.map_section('personal',root,'finance',True)
        for id in (*PRIMARY_IDS,'other'):
            with self.assertRaises(ValueError):service.map_section('personal',id,'__root__',True)
