"""Queue truth, fair readiness, cooldown wake-up and scoped taxonomy authority."""
import time
from dataclasses import replace
from unittest.mock import Mock,patch
import unittest
import test_hybrid_ai as fixture
import test_taxonomy_fit as taxonomy
from email_agent.application.routing_reason import explain
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.hybrid_group_organizer import HybridGroupOrganizer
from email_agent.application.local_organization_agent import LocalOrganizationAgent

class QueueTests(unittest.TestCase):
    setUp=fixture.HybridTests.setUp
    add=fixture.HybridTests.add
    cap=fixture.HybridTests.cap
    def add_body(self,id):
        self.add(id,'Synthetic message');self.messages.record_search_content('personal',id,'An independent complete English message for testing.',complete=True)
    def test_unestablished_primary_capability_skips_context_and_language_cache_invalidates(self):
        self.store.local_policy('personal',True,True,'synthetic standing consent')
        self.add('cached','Synthetic language test')
        self.messages.record_search_content('personal','cached','הודעה בעברית בלבד עבור בדיקת התאמה.',complete=True)
        self.cap('mistral');model=self.hybrid.models()[0]
        from email_agent.application.hybrid_ai import ModelCapability
        cap=replace(ModelCapability(**model['payload']),quality={'en':.5})
        self.hybrid.register(cap,time.time()+86400)
        agent=HybridOrganizer(self.hybrid,self.engine,Mock())
        with patch.object(agent.inference,'run',side_effect=AssertionError('No inference permitted')):
            agent.step('personal',provider='mistral',preflight=False)
            self.assertIn('cached',self.hybrid.cached_languages('personal'))
            self.assertIn('cached',self.hybrid.select('personal',100,provider='mistral'))
            with patch.object(self.store,'message_row',side_effect=AssertionError('Unchanged unsupported body must not be rebuilt')):
                agent.step('personal',provider='mistral',preflight=False)
        self.messages.record_search_content('personal','cached','Entirely new complete English evidence.',complete=True)
        self.assertNotIn('cached',self.hybrid.cached_languages('personal'))
        self.assertIn('cached',self.hybrid.select('personal',100,provider='mistral'))

    def test_capacity_blocked_lane_does_not_scan_bodies_but_recovers_saved_reply(self):
        from email_agent.application.hybrid_ai import InferenceResult
        self.store.local_policy('personal',True,True,'synthetic standing consent')
        self.add_body('reply');self.hybrid.reconcile_other('personal');cap=self.cap('ollama')
        agent=HybridOrganizer(self.hybrid,self.engine,Mock())
        self.hybrid.resource_admission=lambda:False
        with patch.object(agent,'step',side_effect=AssertionError('No scans under memory pressure')):
            self.assertEqual(agent.batch('personal',provider='ollama')['status'],'waiting_capacity')
        self.hybrid.resource_admission=lambda:True
        attempt=self.hybrid.reserve('personal',cap,'interrupted-after-response',['reply'],100,100)
        self.hybrid.finish(attempt,'done',InferenceResult('{}','ollama',cap.model,{},.1))
        self.hybrid.resource_admission=lambda:False
        self.assertTrue(self.hybrid.has_unapplied_response('personal','ollama'))
        with patch('email_agent.application.hybrid_group_organizer.HybridGroupOrganizer.step',return_value=None),patch.object(agent,'step',return_value={'status':'analyzed_other','provider':'ollama','model':cap.model}) as step:
            agent.batch('personal',provider='ollama');step.assert_called()
        self.hybrid.record_organization_result('personal','interrupted-after-response',cap,False,0,message_id='reply')
        self.assertFalse(self.hybrid.has_unapplied_response('personal','ollama'))

    def test_existing_free_exemption_avoids_unused_shared_count_scan(self):
        self.cap('mistral');quota=Mock();quota.free_automation.return_value=True
        quota.status.side_effect=AssertionError('No shared counter scan for existing exemption')
        self.hybrid.shared_quota=quota
        self.assertTrue(any(m.provider=='mistral' for m in self.hybrid.candidates('personal')))
        quota.free_automation.return_value=False;quota.status.side_effect=None;quota.status.return_value={'remaining':0}
        self.assertFalse(any(m.provider=='mistral' for m in self.hybrid.candidates('personal')))

    def test_rejected_provider_skips_unchanged_body_context_and_options(self):
        self.store.local_policy('personal',True,True,'fixture');self.add_body('rejected');cap=self.cap('mistral');self.hybrid.reconcile_other('personal')
        agent=HybridOrganizer(self.hybrid,self.engine,Mock());row=self.store.message_row('personal','rejected');catalog=self.store.model_catalog('personal')
        self.hybrid.escalate('personal','rejected',agent.evidence_key(row,catalog),cap,'Grounding rejected')
        with patch.object(agent,'inputs',side_effect=AssertionError('No rebuilding rejected evidence')),patch.object(agent.inference,'options',side_effect=AssertionError('No rerouting same rejected provider')):
            self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'waiting_model')

    def test_stale_terminal_result_requeues_but_current_verified_evidence_does_not(self):
        self.add_body('changed');self.add_body('verified');self.hybrid.reconcile_other('personal')
        for id in ('changed','verified'):self.hybrid.task('personal',id,'classified','Verified local organization')
        row=self.store.message_row('personal','verified');f=dict(row.get('semantic') or {});f.update(source='gemini',understood=True,quality_verified=True,analysis_reason=None,input_coverage={'body_complete':True});self.store.put_frame(row,f,'fixture')
        self.hybrid.reconcile_other('personal');states=self.hybrid.task_rows('personal',['changed','verified'])
        self.assertEqual(states['changed']['status'],'waiting_cloud');self.assertEqual(states['verified']['status'],'analyzed_other')
        self.assertNotIn('verified',self.hybrid.select('personal',10))
        d=self.hybrid.other_progress('personal');self.assertEqual(sum(d['diagnostics'].values()),d['total']);self.assertEqual(d['diagnostics']['retained_other'],1)
    def test_readiness_pages_rotate_even_when_revision_changes(self):
        for id in ['a','b','c','d']:self.add_body(id)
        self.hybrid.reconcile_other('personal')
        first=self.hybrid.routing_items('personal','revision1',2)
        for id in first:self.hybrid.route_task('personal',id,'revision1','waiting_cloud','Checking',code='ready')
        second=self.hybrid.routing_items('personal','revision2',2)
        self.assertFalse(set(first)&set(second))
    def test_only_changed_eligibility_recovers_exhausted_task(self):
        self.add_body('a');self.hybrid.reconcile_other('personal')
        self.hybrid.route_task('personal','a','old','waiting_cloud','Ready',code='ready')
        with self.hybrid.connect() as db:db.execute("UPDATE hybrid_tasks SET attempts=3 WHERE message_id='a'")
        self.hybrid.route_task('personal','a','old','waiting_cloud','Ready',code='ready')
        self.assertEqual(self.hybrid.select('personal',10),[])
        self.hybrid.route_task('personal','a','new-qualified-model','waiting_cloud','Ready',code='ready')
        self.assertEqual(self.hybrid.select('personal',10),['a'])

    def test_legacy_cooldown_without_current_evidence_is_not_reported_as_quota(self):
        self.add_body('a');self.hybrid.reconcile_other('personal')
        with self.hybrid.connect() as db:
            db.execute("DELETE FROM hybrid_versions WHERE version=12")
            db.execute("UPDATE hybrid_tasks SET reason='Waiting for rate-limit cooldown',attempts=2,due=123 WHERE message_id='a'")
        self.assertEqual(self.hybrid.normalize_legacy_routes(),1)
        self.assertEqual(self.hybrid.normalize_legacy_routes(),0)
        with self.hybrid.connect() as db:
            r=db.execute("SELECT reason,attempts,due FROM hybrid_tasks WHERE message_id='a'").fetchone()
            self.assertEqual(r['reason'],'Awaiting current model eligibility snapshot');self.assertEqual((r['attempts'],r['due']),(2,123))

    def test_cooldown_expiry_rechecks_fresh_snapshot_without_manual_reset(self):
        self.add_body('a');self.hybrid.reconcile_other('personal');now=time.time()
        self.hybrid.route_task('personal','a','same','waiting_cloud','Quota cooldown',code='provider_cooldown',resume_at=now+10)
        self.assertEqual(self.hybrid.routing_items('personal','same',10),[])
        with patch('time.time',return_value=now+11):self.assertEqual(self.hybrid.routing_items('personal','same',10),['a'])
    def test_no_qualified_permission_and_quality_reasons_are_distinct(self):
        m=self.cap();ready={(m.provider,m.model):dict(reason='ready',resume_at=None)}
        self.assertEqual(explain([replace(m,quality={'en':.5})],[],('en',),100,[],ready)[0],'no_qualified_model')
        self.assertEqual(explain([m],[m],('en',),100,[(m.provider,m.model)],ready)[0],'quality_escalation')
        self.assertEqual(explain([m],[],('en',),100,[],{(m.provider,m.model):dict(reason='account_consent')})[0],'account_consent')
    def test_eligibility_ignores_observation_churn_and_reports_memory_admission(self):
        for id in ['a','b','c']:self.add_body(id)
        self.cap();self.hybrid.reconcile_other('personal');self.hybrid.resource_admission=lambda:False
        agent=HybridOrganizer(self.hybrid,self.engine,Mock());agent.refresh_eligibility('personal',2);agent.refresh_eligibility('personal',2)
        with self.hybrid.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM hybrid_routing').fetchone()[0],3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hybrid_routing WHERE reason_code='local_resource_pressure'").fetchone()[0],3)
    def test_group_cursor_reaches_later_purposes_even_with_unknown_document_type(self):
        for n in range(9):
            for j in range(3):
                id=f'g{n}-{j}';self.add_body(id);row=self.store.message_row('personal',id)
                self.store.put_frame(row,dict(source='gemini',sensitivities=[],primary_intent=f'Purpose {n}',message_type='unknown',understood=True,analysis_reason=None),'fixture')
        first=self.hybrid.group_candidates('personal');second=self.hybrid.group_candidates('personal')
        self.assertEqual(len(first),8);self.assertTrue(any(id.startswith('g8-') for group in second for id in group))
    def test_no_taxonomy_qualified_model_does_not_construct_groups(self):
        self.cap();inference=Mock();gate=Mock()
        with patch.object(self.hybrid,'group_candidates',side_effect=AssertionError('Unnecessary body scan')):
            self.assertIsNone(HybridGroupOrganizer(self.hybrid,self.engine,inference,gate).step('personal'))
        inference.run.assert_not_called()
    def test_language_ineligible_lane_skips_request_context_construction(self):
        self.add('he','Synthetic note');self.messages.record_search_content('personal','he','שלום זוהי הודעה מלאה בעברית עם ראיות ברורות בלבד.',complete=True)
        m=self.cap('mistral');self.hybrid.register(replace(m,quality={'en':.5,'he':0}),time.time()+86400)
        self.store.local_policy('personal',True,True)
        agent=HybridOrganizer(self.hybrid,self.engine,Mock())
        with patch.object(agent,'inputs',side_effect=AssertionError('Unnecessary request context')):
            result=agent.step('personal',provider='mistral',preflight=False)
        self.assertEqual(result['status'],'waiting_model')

    def test_expired_attempt_is_recovered_during_normal_operation(self):
        model=self.cap();id=self.hybrid.reserve('personal',model,'expired',['a'],100,100)
        with self.hybrid.connect() as db:db.execute('UPDATE hybrid_attempts SET lease_until=? WHERE id=?',(time.time()-31,id))
        self.assertEqual(self.hybrid.recover_expired_attempts(),1)
        self.assertEqual(self.hybrid.recover_expired_attempts(),0)
        with self.hybrid.connect() as db:self.assertEqual(db.execute('SELECT status FROM hybrid_attempts WHERE id=?',(id,)).fetchone()[0],'interrupted')

    def test_expired_message_claim_returns_to_bounded_retry(self):
        self.add_body('a');self.hybrid.reconcile_other('personal');self.hybrid.task('personal','a','cloud_processing','Reading complete text')
        with self.hybrid.connect() as db:db.execute('UPDATE hybrid_tasks SET lease=0')
        self.hybrid.reconcile_other('personal')
        self.assertEqual(self.hybrid.task_rows('personal',['a'])['a']['status'],'waiting_cloud');self.assertNotIn('a',self.hybrid.select('personal',10))

class ReuseTests(unittest.TestCase):
    setUp=taxonomy.TaxonomyTests.setUp
    add=taxonomy.TaxonomyTests.add
    frame=taxonomy.TaxonomyTests.frame
    def test_existing_assignment_needs_primary_quality_not_new_taxonomy_capability(self):
        row=self.frame('invoice',category='bills',name='Bills',type='invoice',intent='invoice')
        frame=dict(row['semantic'],taxonomy_quality_verified=False,quality_verified=True)
        self.store.put_frame(row,frame,'fixture');self.store.local_policy('personal',True,True)
        id=self.engine.propose_change('personal',dict(action='create',name='Bills',sources=[],message_ids=['invoice'],reason='Reuse existing purpose',dimension=None))
        self.assertEqual(LocalOrganizationAgent(self.engine,self.store).step('personal')['applied'],1)
        self.assertEqual(self.store.message_row('personal','invoice')['decision']['category_id'],'bills')
        row=self.frame('novel');self.store.put_frame(row,dict(row['semantic'],taxonomy_quality_verified=False,quality_verified=True),'fixture')
        id=self.engine.propose_change('personal',dict(action='create',name='Habitat studies',sources=[],message_ids=['novel'],reason='Novel purpose',dimension=None))
        self.assertEqual(LocalOrganizationAgent(self.engine,self.store).step('personal')['applied'],0)
