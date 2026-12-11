"""Primary recovery is bounded, grounded and independent of optional metadata."""
import json,time,unittest
from dataclasses import replace
from unittest.mock import Mock
import test_primary_parent_recovery as fixture
from email_agent.application import primary_classification as contract
from email_agent.application.hybrid_ai import ClassificationQualityGate,InferenceResult
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.semantic_mail import public_summary,SEMANTIC_VERSION,digest
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.infrastructure.database.hybrid_store import SQLiteHybridStore

class PrimaryContractTests(unittest.TestCase):
    setUp=fixture.PrimaryParentTests.setUp
    add=fixture.PrimaryParentTests.add
    cap=fixture.PrimaryParentTests.cap

    def test_paid_receipt_can_use_shopping_without_requesting_payment_fields_again(self):
        row,summary,model,provider,agent,raw=self.setup_mail()
        self.messages.record_search_content('personal','pending','Receipt for your purchase. Total paid: $25.00',complete=True)
        row=self.store.message_row('personal','pending');summary=public_summary(row,'m0','full')
        raw=dict(raw,category_id='shopping',primary_intent='Completed purchase',evidence=[dict(source_id='m0:excerpt:0')])
        frames,_,issues=ClassificationQualityGate().accept(json.dumps(dict(frames=[raw],changes=[])),[summary],{'m0':row},self.store.model_catalog('personal'),model,source_references=True,primary_any_language=True,primary_compact=True)
        self.assertFalse(issues);self.assertIsNone(frames['m0']['analysis_reason'])
        self.assertEqual(frames['m0']['suggested_category_id'],'shopping')
        provider.analyze.return_value=InferenceResult(json.dumps(dict(frames=[raw],changes=[])),model.provider,model.model,{},.01)
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'classified')
        self.assertEqual(self.store.message_row('personal','pending')['decision']['category_id'],'shopping')

    def test_organic_scope_fit_replaces_legacy_category_id_guess_without_removing_protection(self):
        row,_,model,_,_,raw=self.setup_mail()
        self.messages.record_search_content('personal','pending','Receipt for your purchase. Total paid: $25.00',complete=True)
        row=self.store.message_row('personal','pending');summary=public_summary(row,'m0','full')
        organic=dict(id='approved-fixture',kind='root',name='Discovered area',purpose='Manage recurring purchases and associated records',semantic_family='shopping')
        catalog=[*self.store.model_catalog('personal'),organic]
        for enabled,target,expected in [(False,organic['id'],'conflicting_category_evidence'),(True,organic['id'],None),(True,'people','conflicting_category_evidence')]:
            with self.subTest(enabled=enabled,target=target):
                reply=dict(raw,category_id=target,primary_intent='Completed purchase',evidence=[dict(source_id='m0:excerpt:0')])
                frames,_,issues=ClassificationQualityGate().accept(json.dumps(dict(frames=[reply],changes=[])),[summary],{'m0':row},catalog,model,source_references=True,primary_any_language=True,primary_compact=True,scope_verification_required=enabled)
                self.assertFalse(issues)
                self.assertEqual(frames['m0']['analysis_reason'],expected)
                self.assertIn('financial',frames['m0']['sensitivities'])
                self.assertNotIn('semantic_fit',frames['m0'])

    def setup_mail(self):
        self.add('pending','A private conversation')
        self.messages.record_search_content('personal','pending','I would like to meet you tomorrow to discuss our plans.',complete=True)
        self.hybrid.reconcile_other('personal')
        row=self.store.message_row('personal','pending');summary=public_summary(row,'m0','full')
        model=self.cap('mistral');provider=Mock();agent=HybridOrganizer(self.hybrid,self.engine,lambda _:provider)
        raw=dict(id='m0',category_id='people',primary_intent='Personal correspondence',confidence=.98,evidence=[dict(source_id='m0:excerpt:0')])
        provider.analyze.return_value=InferenceResult(json.dumps(dict(frames=[raw],changes=[])),model.provider,model.model,{},.01)
        return row,summary,model,provider,agent,raw

    def test_wire_contract_only_requests_primary_fields_and_keeps_complete_body(self):
        row,summary,_,_,agent,_=self.setup_mail()
        _,data,schema,_,_=agent.inputs('personal',row,self.store.model_catalog('personal'))
        self.assertEqual(set(schema['properties']['frames']['items']['properties']),contract.CORE)
        self.assertEqual(schema['properties']['changes']['maxItems'],0)
        self.assertIn(summary['excerpt'],data['messages'][0]['excerpt'])
        ids=schema['properties']['frames']['items']['properties']['evidence']['items']['properties']['source_id']['enum']
        self.assertTrue(all(':excerpt:' in id for id in ids))

    def test_primary_commits_then_restart_never_repeats_successful_request(self):
        _,_,_,provider,agent,_=self.setup_mail()
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'classified')
        self.assertEqual(self.store.message_row('personal','pending')['decision']['category_id'],'people')
        restarted=HybridOrganizer(SQLiteHybridStore(self.path),self.engine,lambda _:provider)
        for _ in range(3):restarted.step('personal',provider='mistral',preflight=False)
        provider.analyze.assert_called_once()

    def test_legacy_optional_attribute_failure_recovers_without_new_inference(self):
        row,_,model,provider,agent,raw=self.setup_mail()
        legacy=digest(['evidence-v1',SEMANTIC_VERSION,row_fingerprint(row),sorted((c['id'],c['name']) for c in self.store.model_catalog('personal'))])
        old=dict(raw,message_type='correspondence',status=None,entity=None,sensitivities=['personal'],attributes=[dict(key='irrelevant_metadata',value='x'*100)],related_ids=[])
        attempt=self.hybrid.reserve('personal',model,'old-full-contract',['pending'],100,100)
        self.hybrid.finish(attempt,'done',InferenceResult(json.dumps(dict(frames=[old],changes=[])),model.provider,model.model,{},.01))
        self.hybrid.escalate('personal','pending',legacy,model,'Invalid optional metadata')
        result=agent.step('personal',provider='mistral',preflight=False)
        self.assertEqual(result['status'],'classified');provider.analyze.assert_not_called()
        self.assertEqual(self.store.message_row('personal','pending')['decision']['category_id'],'people')

    def test_invalid_core_evidence_and_low_confidence_still_reject(self):
        row,summary,model,_,_,raw=self.setup_mail();gate=ClassificationQualityGate();catalog=self.store.model_catalog('personal')
        for changed in [dict(raw,confidence=.4),dict(raw,evidence=[dict(source_id='m0:excerpt:999')])]:
            with self.subTest(confidence=changed['confidence']):
                try:frames,_,issues=gate.accept(json.dumps(dict(frames=[changed],changes=[])),[summary],{'m0':row},catalog,model,source_references=True,primary_any_language=True,primary_compact=True)
                except ValueError:continue
                self.assertTrue(issues or not frames['m0']['understood'])

    def test_primary_projection_never_grants_metadata_or_actions(self):
        row,summary,model,_,_,raw=self.setup_mail()
        raw.update(status='paid',entity='invented',attributes=[dict(key='payment_status',value='paid')],message_type='invoice',sensitivities=['personal'],related_ids=[])
        frames,changes,issues=ClassificationQualityGate().accept(json.dumps(dict(frames=[raw],changes=[])),[summary],{'m0':row},self.store.model_catalog('personal'),model,source_references=True,primary_any_language=True,primary_compact=True)
        self.assertFalse(issues);self.assertFalse(changes)
        self.assertFalse(frames['m0']['document_quality_verified']);self.assertIsNone(frames['m0']['entity']);self.assertIsNone(frames['m0']['status'])
        self.assertNotIn('payment_status',frames['m0']['attributes'])
        with self.assertRaises(ValueError):contract.expand(json.dumps(dict(frames=[raw],changes=[dict(action='create')])),[summary])

    def test_failed_current_contract_is_bounded_across_restarts(self):
        _,_,_,provider,agent,raw=self.setup_mail();raw['confidence']=.3
        provider.analyze.return_value=replace(provider.analyze.return_value,text=json.dumps(dict(frames=[raw],changes=[])))
        agent.step('personal',provider='mistral',preflight=False)
        with self.hybrid.connect() as db:db.execute('UPDATE hybrid_tasks SET due=0')
        restarted=HybridOrganizer(SQLiteHybridStore(self.path),self.engine,lambda _:provider)
        for _ in range(3):restarted.step('personal',provider='mistral',preflight=False)
        provider.analyze.assert_called_once()

    def test_changed_body_and_new_mail_are_automatically_eligible(self):
        _,_,_,provider,agent,raw=self.setup_mail()
        provider.analyze.return_value=replace(provider.analyze.return_value,text=json.dumps(dict(frames=[dict(raw,confidence=.3)],changes=[])))
        agent.step('personal',provider='mistral',preflight=False)
        self.messages.record_search_content('personal','pending','I would like to meet you tomorrow to discuss our revised plans.',complete=True)
        provider.analyze.return_value=replace(provider.analyze.return_value,text=json.dumps(dict(frames=[raw],changes=[])))
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'classified')
        self.add('new-mail','Personal conversation')
        self.messages.record_search_content('personal','new-mail','Let us meet tomorrow to discuss our plans.',complete=True)
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'classified')
        self.assertEqual(provider.analyze.call_count,3)

    def test_forwarded_body_can_establish_primary_but_never_new_payment_status(self):
        row,summary,model,_,_,raw=self.setup_mail()
        summary={**summary,'excerpt':'','history_context':'An older invoice was paid last year.'}
        raw=dict(raw,category_id='finance',primary_intent='Forwarded financial document',evidence=[dict(source_id='m0:history_context:0')])
        frames,_,issues=ClassificationQualityGate().accept(json.dumps(dict(frames=[raw],changes=[])),[summary],{'m0':row},self.store.model_catalog('personal'),model,source_references=True,primary_any_language=True,primary_compact=True)
        self.assertFalse(issues);self.assertTrue(frames['m0']['understood'])
        self.assertEqual(frames['m0']['primary_evidence_scope'],'quoted_body_only')
        self.assertIsNone(frames['m0']['status']);self.assertIsNone(frames['m0']['dimensions']['payment_status'])

    def test_unrelated_taxonomy_statistics_do_not_change_primary_request_identity(self):
        row,_,_,_,agent,_=self.setup_mail();catalog=self.store.model_catalog('personal')
        first=agent.inputs('personal',row,catalog)[3]
        changed=[dict(c,observed_types={'irrelevant_live_count':1000}) for c in catalog]
        self.assertEqual(first,agent.inputs('personal',row,changed)[3])

    def test_internal_section_publication_does_not_clear_primary_quality_rejections(self):
        row,_,_,_,agent,_=self.setup_mail();catalog=self.store.model_catalog('personal')
        first=agent.evidence_key(row,catalog)
        changed=catalog+[dict(id='new-section',name='Nested example',kind='section',parent_id='shopping')]
        self.assertEqual(first,agent.evidence_key(row,changed))
        self.assertNotEqual(first,agent.evidence_key(row,catalog+[dict(id='new-root',name='Approved new purpose',kind='root')]))

    def test_legacy_self_relationship_is_a_noop_but_cross_message_links_reject(self):
        _,summary,_,_,_,raw=self.setup_mail()
        expanded=json.loads(contract.expand(json.dumps(dict(frames=[dict(raw,related_ids=['m0'])],changes=[])),[summary]))
        self.assertEqual(expanded['frames'][0]['related_ids'],[])
        with self.assertRaises(ValueError):contract.expand(json.dumps(dict(frames=[dict(raw,related_ids=['other-message'])],changes=[])),[summary])

    def test_rejected_provider_does_not_delay_an_independent_primary_provider(self):
        _,_,mistral,provider,agent,raw=self.setup_mail();zai=self.cap('zai',model='glm-4.5-flash')
        def reply(model,*args,**kwargs):
            value=dict(raw,confidence=.3 if model.provider=='mistral' else .98)
            return InferenceResult(json.dumps(dict(frames=[value],changes=[])),model.provider,model.model,{},.01)
        provider.analyze.side_effect=reply
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'waiting_cloud')
        self.assertEqual(agent.step('personal',provider='zai',preflight=False)['status'],'classified')
        self.assertEqual(provider.analyze.call_count,2)

    def test_fresh_ready_route_clears_only_artificial_message_delay(self):
        self.setup_mail()
        with self.hybrid.connect() as db:db.execute("UPDATE hybrid_tasks SET due=? WHERE message_id='pending'",(time.time()+300,))
        self.hybrid.route_task('personal','pending','test-scope','waiting_cloud','Cooldown',code='provider_cooldown',resume_at=time.time()+300)
        self.assertEqual(self.hybrid.select('personal',1,provider='mistral'),[])
        self.hybrid.route_task('personal','pending','test-scope','waiting_cloud','Ready for eligible provider',code='ready')
        self.assertEqual(self.hybrid.select('personal',1,provider='mistral'),['pending'])

    def test_schema_failure_does_not_delay_the_independent_provider(self):
        _,_,_,provider,agent,raw=self.setup_mail();self.cap('zai',model='glm-4.5-flash')
        def reply(model,*args,**kwargs):
            value=dict(raw)
            if model.provider=='mistral':value.pop('primary_intent')
            return InferenceResult(json.dumps(dict(frames=[value],changes=[])),model.provider,model.model,{},.01)
        provider.analyze.side_effect=reply
        agent.step('personal',provider='mistral',preflight=False)
        self.assertEqual(agent.step('personal',provider='zai',preflight=False)['status'],'classified')
        self.assertEqual(provider.analyze.call_count,2)

    def test_false_terminal_unverified_assignment_reopens_and_resolves_once(self):
        row,summary,model,provider,agent,raw=self.setup_mail()
        with self.hybrid.connect() as db:
            db.execute("UPDATE message_category_assignments SET category_id='people',status='needs_review' WHERE message_id='pending'")
            db.execute("UPDATE hybrid_tasks SET status='classified' WHERE message_id='pending'")
        self.hybrid.reconcile_other('personal')
        self.assertEqual(self.hybrid.task_rows('personal',['pending'])['pending']['status'],'waiting_cloud')
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'classified')
        self.assertEqual(self.store.message_row('personal','pending')['decision']['status'],'classified')
        self.hybrid.reconcile_other('personal');agent.step('personal',provider='mistral',preflight=False)
        provider.analyze.assert_called_once()
        with self.hybrid.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hybrid_events WHERE event='primary_assignment_reopened'").fetchone()[0],1)

    def test_null_primary_reply_cannot_complete_an_unverified_existing_assignment(self):
        _,_,_,provider,agent,raw=self.setup_mail()
        with self.hybrid.connect() as db:db.execute("UPDATE message_category_assignments SET category_id='people',status='needs_review' WHERE message_id='pending'")
        provider.analyze.return_value=replace(provider.analyze.return_value,text=json.dumps(dict(frames=[dict(raw,category_id=None)],changes=[])))
        result=agent.step('personal',provider='mistral',preflight=False)
        self.assertEqual(result['status'],'waiting_cloud')
        self.assertEqual(self.store.message_row('personal','pending')['decision']['status'],'needs_review')
        self.assertEqual(self.hybrid.task_rows('personal',['pending'])['pending']['status'],'waiting_cloud')

    def test_terminal_recovery_preserves_manual_choices_and_verified_assignments(self):
        row,_,_,provider,agent,_=self.setup_mail()
        self.classifier.manual('personal','pending','people','Synthetic manual choice')
        with self.hybrid.connect() as db:db.execute("UPDATE hybrid_tasks SET status='classified' WHERE message_id='pending'")
        self.hybrid.reconcile_other('personal')
        self.assertEqual(self.hybrid.task_rows('personal',['pending'])['pending']['status'],'classified')
        self.assertEqual(self.store.message_row('personal','pending')['decision']['source'],'manual')
        provider.analyze.assert_not_called()

    def test_reconciliation_never_reopens_an_unchanged_verified_assignment(self):
        _,_,_,provider,agent,_=self.setup_mail()
        self.assertEqual(agent.step('personal',provider='mistral',preflight=False)['status'],'classified')
        for _ in range(3):
            self.hybrid.reconcile_other('personal')
            self.assertEqual(self.hybrid.task_rows('personal',['pending'])['pending']['status'],'classified')
            agent.step('personal',provider='mistral',preflight=False)
        provider.analyze.assert_called_once()

    def test_primary_retains_verified_independent_metadata_with_original_provenance(self):
        row,_,_,_,_,_=self.setup_mail()
        old=dict(source='mistral',model='original-model',quality_verified=True,input_coverage={'body_complete':True},document_quality_verified=True,message_type='invoice',dimensions={'document_type':'invoice'},attributes={},sensitivities=['financial'])
        frame=dict(primary_output_contract=contract.VERSION,document_quality_verified=False,attributes={},dimensions={},sensitivities=[])
        self.assertTrue(contract.retain_metadata(frame,row,old,row_fingerprint(row)))
        self.assertEqual(frame['dimensions']['document_type'],'invoice');self.assertTrue(frame['document_quality_verified'])
        self.assertEqual(frame['metadata_contributors'][0]['model'],'original-model')
        self.assertIn('financial',frame['sensitivities'])
        changed=dict(row,body='Completely different current evidence.')
        self.assertFalse(contract.retain_metadata({},changed,old,row_fingerprint(row)))
