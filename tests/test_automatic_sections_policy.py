"""Internal sections are autonomous; new sidebar categories require a user."""
import unittest,json,sqlite3
from types import SimpleNamespace
from email_agent.application.section_discovery import VerifiedSectionDiscovery
from email_agent.application.local_organization_agent import LocalOrganizationAgent
from email_agent.application.semantic_mail import SEMANTIC_VERSION
import test_canonical_taxonomy as fixture

class AutomaticSectionsTests(unittest.TestCase):
    setUp=fixture.CanonicalMigrationTests.setUp
    add=fixture.CanonicalMigrationTests.add
    prepare=fixture.CanonicalMigrationTests.prepare
    seed=fixture.CanonicalMigrationTests.seed
    service=fixture.CanonicalMigrationTests.service
    def evidence(self):
        self.prepare();service=self.service();service.migrate(service.preview()['id'])
        self.store.local_policy('personal',True,True,'Standing local internal organization')
        for i in range(4):
            id=f'personal-{i}'
            with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id='finance',source='automatic',status='classified' WHERE account_id='personal' AND message_id=?",(id,))
            row=self.store.message_row('personal',id);frame=dict(row['semantic']);frame.update(suggested_category_id='finance',quality_verified=True,document_quality_verified=True,taxonomy_quality_verified=False,understood=True,analysis_reason=None,dimensions=dict(primary_category='finance',document_type='field_report'),model='fixture-verified',provider='mistral',source='mistral')
            self.store.put_frame(row,frame,SEMANTIC_VERSION)
        return service
    def test_internal_section_is_published_once_without_user_approval_and_rolls_back(self):
        service=self.evidence();discovery=VerifiedSectionDiscovery(SimpleNamespace(models=lambda:[]),self.engine)
        result=discovery.step('personal');self.assertGreaterEqual(result['automatically_published'],1)
        sections=[c for c in service.snapshot('personal')['sections'] if c['parent_id']=='finance' and c['name']=='Field report'];self.assertEqual(len(sections),1)
        category=sections[0]['id'];proposal=next(p for p in self.store.proposals('personal') if category in p['payload'].get('category_ids',[]))
        self.assertEqual(proposal['status'],'applied');self.assertFalse(self.store.user_approved('personal',proposal['id']))
        self.assertEqual(self.management.mailbox('personal',category,'all')['total'],4)
        self.assertNotIn(category,{c['id'] for c in self.management.categories('university')})
        discovery.step('personal');self.assertEqual(len([c for c in service.snapshot('personal')['sections'] if c['id']==category]),1)
        self.assertEqual(self.store.undo_local_change('personal',proposal['id'])['status'],'undone')
        self.assertNotIn(category,{c['id'] for c in self.management.categories('personal')})
    def test_new_sidebar_category_requires_explicit_approval(self):
        proposal=self.prepare();service=self.service();service.migrate(service.preview()['id']);self.store.local_policy('personal',True,True,'Local consent')
        revised=self.store.revise_proposal('personal',proposal['id'],proposal['fingerprint'],'Field research','__root__')
        proposal=next(p for p in self.store.proposals('personal') if p['id']==proposal['id'])
        self.assertEqual(LocalOrganizationAgent(self.engine,self.store).step('personal')['applied'],0)
        with self.assertRaisesRegex(ValueError,'Explicit user approval'):self.store.decide('personal',proposal['id'],revised['fingerprint'],True,authority='standing_policy')
        self.assertEqual(next(p for p in self.store.proposals('personal') if p['id']==proposal['id'])['status'],'suggested')
        self.store.decide('personal',proposal['id'],revised['fingerprint'],True,authority='user');result=self.store.apply('personal',proposal['id'])
        root=result['category_ids'][0];self.assertIn(root,{c['id'] for c in service.snapshot('personal')['roots']})
        self.assertIn(root,{c['id'] for c in self.management.categories('personal') if c.get('kind')=='root'})
        self.assertNotIn(root,{c['id'] for c in self.management.categories('university')})
        self.assertEqual(self.management.mailbox('personal',root,'all')['total'],4)
        self.assertEqual(self.store.apply('personal',proposal['id'])['affected'],0)

    def test_qualified_new_purpose_is_proposed_from_classified_mail_but_not_published(self):
        self.evidence()
        # The migration fixture carries an unrelated legacy draft on these
        # same messages. Archive it only in this synthetic test database.
        with self.store.connect() as db,db:db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded'")
        for i in range(4):
            row=self.store.message_row('personal',f'personal-{i}');frame=dict(row['semantic'])
            frame.update(section_proposal_quality_verified=True,proposed_primary_missing=True,attributes=dict(category_name='Community research',category_scope='Ongoing collaborative environmental research projects'))
            self.store.put_frame(row,frame,SEMANTIC_VERSION)
        self.engine.propose_categories('personal')
        proposal=next(p for p in self.store.proposals('personal') if p['payload']['name']=='Community research')
        self.assertEqual(proposal['payload']['publication_kind'],'category')
        self.assertIsNone(proposal['payload']['parent_id']);self.assertTrue(proposal['payload']['requires_approval'])
        self.assertEqual(len(proposal['payload']['evidence_fingerprints']),4)
        self.assertEqual(LocalOrganizationAgent(self.engine,self.store).step('personal')['applied'],0)
        self.assertNotIn('Community research',{c['name'] for c in self.service().snapshot('personal')['roots']})
        self.engine.propose_categories('personal')
        self.assertEqual(len([p for p in self.store.proposals('personal') if p['payload']['name']=='Community research']),1)

    def test_document_subtype_is_not_reproposed_as_a_sidebar_category(self):
        self.evidence()
        for i in range(4):
            row=self.store.message_row('personal',f'personal-{i}');frame=dict(row['semantic'])
            frame.update(section_proposal_quality_verified=True,attributes=dict(category_name='Field report',category_scope='A report of field observations'))
            self.store.put_frame(row,frame,SEMANTIC_VERSION)
        self.engine.propose_categories('personal')
        self.assertFalse(any(p['payload'].get('publication_kind')=='category' and p['payload']['name']=='Field report' for p in self.store.proposals('personal')))

    def test_brand_specific_scope_does_not_prove_a_missing_primary_category(self):
        from email_agent.application.taxonomy_fit import novel_scope
        self.evidence()
        for name in ('Steam Purchase Receipts','Microsoft Authentication Code','Game Promotion Updates'):
            frame=dict(self.store.message_row('personal','personal-0')['semantic'])
            frame.update(section_proposal_quality_verified=True,suggested_category_id='finance',attributes=dict(category_name=name,category_scope='Ongoing account correspondence and purchases'))
            self.assertIsNone(novel_scope([frame]*3,self.store.catalog('personal')))
    def test_automatic_section_preserves_manual_category(self):
        self.evidence()
        with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id='personal-0'")
        result=VerifiedSectionDiscovery(SimpleNamespace(models=lambda:[]),self.engine).step('personal')
        self.assertEqual(result['automatically_published'],1)
        row=self.store.message_row('personal','personal-0');self.assertEqual(row['decision']['source'],'manual');self.assertEqual(row['decision']['category_id'],'finance')
    def test_atomic_failure_retains_membership_then_recovers_after_retry(self):
        self.evidence()
        with self.store.connect() as db,db:db.execute("CREATE TRIGGER taxonomy.fail_internal BEFORE INSERT ON categories WHEN NEW.id LIKE 'sem_%' BEGIN SELECT RAISE(ABORT,'forced synthetic failure'); END")
        discovery=VerifiedSectionDiscovery(SimpleNamespace(models=lambda:[]),self.engine)
        with self.assertRaises(sqlite3.IntegrityError):discovery.step('personal')
        self.assertTrue(all(self.store.message_row('personal',f'personal-{i}')['decision']['category_id']=='finance' for i in range(4)))
        with self.store.connect() as db,db:db.execute('DROP TRIGGER taxonomy.fail_internal')
        self.assertEqual(LocalOrganizationAgent(self.engine,self.store).step('personal')['applied'],1)
    def test_unqualified_head_rows_cannot_hide_verified_document_groups(self):
        self.evidence();base=dict(self.store.message_row('personal','personal-0')['semantic']);base['document_quality_verified']=False
        for i in range(96):
            id=f'000-unqualified-{i:03}'
            self.add(id,'Synthetic unqualified document')
            self.messages.record_search_content('personal',id,'Habitat sampling report from this expedition.',complete=True)
            with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id='finance',source='automatic',status='classified' WHERE account_id='personal' AND message_id=?",(id,))
            self.store.put_frame(self.store.message_row('personal',id),dict(base),SEMANTIC_VERSION)
        observations=self.store.section_observations('personal')
        self.assertEqual(len(observations),4)
        self.assertTrue(all(item['frame']['document_quality_verified'] for item in observations))

    def test_cluster_count_is_not_limited_to_preview_and_sections_are_not_reassigned(self):
        self.evidence();base=dict(self.store.message_row('personal','personal-0')['semantic'])
        for i in range(20):
            id=f'cluster-{i:03}'
            self.add(id,'Synthetic verified document')
            self.messages.record_search_content('personal',id,'Habitat sampling report from this expedition.',complete=True)
            with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET category_id='finance',source='automatic',status='classified' WHERE account_id='personal' AND message_id=?",(id,))
            self.store.put_frame(self.store.message_row('personal',id),dict(base),SEMANTIC_VERSION)
        rows=self.store.section_observations('personal')
        self.assertEqual(len(rows),16);self.assertEqual({r['cluster_size'] for r in rows},{24})
        result=VerifiedSectionDiscovery(SimpleNamespace(models=lambda:[]),self.engine).step('personal')
        self.assertEqual(result['automatically_published'],1)
        plan=next(p['payload'] for p in self.store.proposals('personal') if p['status']=='applied' and p['payload'].get('source')=='verified_evidence')
        self.assertEqual(plan['supporting_count'],24);self.assertEqual(plan['affected'],16)
        self.assertEqual(len(self.store.section_observations('personal')),8)
        result=VerifiedSectionDiscovery(SimpleNamespace(models=lambda:[]),self.engine).step('personal')
        self.assertGreaterEqual(result['operations_applied'],1)
        self.assertEqual(result['automatically_published'],0)
        sections=[s for s in self.service().snapshot('personal')['sections'] if s['parent_id']=='finance' and s['name']=='Field report']
        self.assertEqual(len(sections),1)
        self.assertEqual(self.management.mailbox('personal',sections[0]['id'],'all')['total'],24)
        self.assertEqual(self.store.section_observations('personal'),[])

    def test_local_actions_rotate_past_unsupported_head_without_losing_plans(self):
        self.evidence()
        with self.store.connect() as db,db:
            for i in range(17):
                payload=json.dumps(dict(action='create',source='verified_evidence',operations=[],assignments=[]))
                db.execute("INSERT INTO semantic_taxonomy_proposals(id,account_id,proposal_key,payload,fingerprint) VALUES(?,'personal',?,?,?)",(f'rotation-{i:02}',f'rotation-{i:02}',payload,f'fp-{i}'))
        seen=set()
        for _ in range(3):seen.update(p['id'] for p in self.store.pending_local_actions('personal'))
        self.assertTrue({f'rotation-{i:02}' for i in range(17)}<=seen)
        self.assertEqual(self.store.pending_local_actions('university'),[])
    def test_legacy_unresolved_proposal_can_be_explicitly_reviewed_as_sidebar_category(self):
        proposal=self.prepare();service=self.service();service.migrate(service.preview()['id'])
        with self.store.connect() as db,db:db.execute("UPDATE semantic_taxonomy_proposals SET status='deferred' WHERE id=?",(proposal['id'],))
        revised=self.store.revise_proposal('personal',proposal['id'],proposal['fingerprint'],'Reviewed research','__root__')
        self.store.decide('personal',proposal['id'],revised['fingerprint'],True,authority='user')
        result=self.store.apply('personal',proposal['id'])
        self.assertIn(result['category_ids'][0],{r['id'] for r in service.snapshot('personal')['roots']})
        self.assertEqual(self.management.mailbox('personal',result['category_ids'][0],'all')['total'],4)

    def test_legacy_section_members_are_refined_automatically_without_an_approval(self):
        self.evidence()
        with self.store.connect() as db,db:
            db.execute("UPDATE message_category_assignments SET category_id='bills' WHERE account_id='personal'")
        observations=self.store.section_observations('personal')
        self.assertEqual(len(observations),4)
        self.assertEqual({r['parent_id'] for r in observations},{'finance'})
        discovery=VerifiedSectionDiscovery(SimpleNamespace(models=lambda:[]),self.engine)
        self.assertEqual(discovery.step('personal')['automatically_published'],1)
        section=next(s for s in self.service().snapshot('personal')['sections'] if s['name']=='Field report')
        self.assertEqual(self.management.mailbox('personal',section['id'],'all')['total'],4)
        self.assertEqual(self.store.section_observations('personal'),[])

    def test_model_planning_includes_messages_already_in_legacy_sections(self):
        from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore
        self.evidence()
        with self.store.connect() as db,db:
            db.execute("UPDATE message_category_assignments SET category_id='bills' WHERE account_id='personal'")
        work=SQLiteHybridStore(self.path);work.initialize()
        groups=work.group_candidates('personal')
        self.assertTrue(groups)
        self.assertEqual(len(groups[0]),3)
        self.assertEqual(work.group_candidates('university'),[])

    def test_qualified_missing_scope_from_other_survives_planning_and_requires_approval(self):
        from copy import deepcopy
        from unittest.mock import Mock
        from email_agent.application.hybrid_group_organizer import HybridGroupOrganizer
        from email_agent.application.hybrid_ai import ModelCapability
        self.evidence()
        ids=[f'personal-{i}' for i in range(3)]
        with self.store.connect() as db,db:
            db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded'")
            db.execute("UPDATE message_category_assignments SET category_id='other' WHERE account_id='personal'")
        frames={}
        for index,id in enumerate(ids):
            row=self.store.message_row('personal',id);frame=deepcopy(row['semantic'])
            frame.update(suggested_category_id=None,category_hint='other',section_proposal_quality_verified=True,
                         attributes=dict(category_name='Community research',category_scope='Ongoing collaborative environmental research projects'))
            frames[f'm{index}']=frame
            self.store.put_frame(row,frame,SEMANTIC_VERSION)
        model=ModelCapability('mistral','synthetic-fixture',64000,structured=True,free=True,validated=True,quality={'en':1},task_quality={'en':{'section_proposal':1}})
        work=Mock();work.candidates.return_value=[model];work.preference.return_value='auto'
        work.group_candidates.return_value=[ids];work.excluded.return_value=[];work.proposal_qualified.return_value=True
        work.claim_messages.return_value=True;work.claim_group.return_value=True
        inference=Mock();inference.options.return_value=[model];inference.run.return_value=(SimpleNamespace(text='synthetic'),model)
        change=dict(action='create',name='Community research',sources=[],message_ids=list(frames),dimension=None,reason='A distinct recurring research domain')
        gate=Mock();gate.accept.return_value=(frames,[change],[])
        HybridGroupOrganizer(work,self.engine,inference,gate).step('personal')
        proposal=next(p for p in self.store.proposals('personal') if p['payload']['name']=='Community research')
        self.assertEqual(proposal['status'],'suggested')
        self.assertTrue(proposal['payload']['requires_approval'])
        self.assertTrue(all(self.store.message_row('personal',id)['semantic']['proposed_primary_missing'] for id in ids))
        self.assertNotIn('Community research',{r['name'] for r in self.service().snapshot('personal')['roots']})
