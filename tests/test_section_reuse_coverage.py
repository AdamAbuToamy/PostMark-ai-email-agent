"""Every parent member gets AI membership review, not only generation nominees."""
import json
import time
import unittest
from copy import deepcopy
from unittest.mock import Mock,patch
import test_organic_taxonomy as fixture
from email_agent.application.section_planning import CollectionSectionPlanner,VERSION
from email_agent.application.hybrid_ai import InferenceResult
from email_agent.application.semantic_mail import SEMANTIC_VERSION
from email_agent.application.semantic_fit import SemanticFitService,FitPending,contract,scope_contract,scope_hash
from email_agent.application.semantic_organizer import row_fingerprint

class SectionReuseCoverageTests(unittest.TestCase):
    def setUp(self):
        self.case=fixture.OrganicTaxonomyTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
        self.store=self.case.store;self.parent=self.case.classify_parent()
        self.model=self.case.model();self.case.work.collection_qualified=Mock(return_value=True)
        self.inference=Mock();self.inference.options.return_value=[self.model]
        self.inference.run.side_effect=lambda account,key,ids,system,data,schema,*a,**kw:(InferenceResult(json.dumps(self.case.plan_response(data)),self.model.provider,self.model.model,{},.01),self.model)
        self.case.work.register(self.model,time.time()+86400)
        CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step("personal","mistral")
        self.child=next(c for c in self.store.model_catalog("personal",include_observed=False) if c.get("parent_id")==self.parent)
        # Fixture reset only: model-selected members are again directly in the parent.
        with self.store.connect() as db,db:
            db.execute("UPDATE message_category_assignments SET category_id=? WHERE account_id='personal'",(self.parent,))
            db.execute("DELETE FROM section_plan_checks WHERE account_id='personal'")
            db.execute("DELETE FROM semantic_taxonomy_proposals WHERE account_id='personal' AND json_extract(payload,'$.publication_kind')='section'")
        self.store.enable_semantic_fit("personal");self.store.enable_navigation_discovery("personal")
        root=next(c for c in self.store.model_catalog("personal",include_observed=False,include_ineligible=True) if c['id']==self.parent)
        for node in (root,self.child):self.store.save_scope_audit("personal",node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level=node['kind'],reason='Fixture scope'))
        for row in self.store.snapshot("personal"):
            frame=deepcopy(row['semantic']);frame['suggested_category_id']=self.parent
            frame['attributes'].pop('section_id',None);frame['attributes'].pop('section_name',None)
            frame['semantic_fit']=dict(contract=contract(),scope_hash=scope_hash(root),verdict='fit',input_fingerprint=row_fingerprint(row))
            self.store.put_frame(row,frame,SEMANTIC_VERSION)
        self.before=[r['decision'] for r in self.store.snapshot('personal')]

    def proof(self,row,node,verdict='fit'):
        return dict(contract=contract(),scope_hash=scope_hash(node),verdict=verdict,input_fingerprint=row_fingerprint(row),reason='Fixture independently read current body',checks=[dict(criterion_id='definition',satisfied=verdict=='fit',evidence=['m0:excerpt:0'])])

    def test_collection_selector_uses_the_shared_cohort_limit(self):
        with patch('email_agent.application.section_planning.MAX_COHORT_MESSAGES',3):
            parent,rows=self.store.section_planning_batch('personal')
        self.assertEqual(parent,self.parent)
        self.assertEqual(len(rows),3)

    def test_existing_membership_is_completed_without_candidate_capacity_or_generation(self):
        self.inference.reset_mock()  # Exclude the setUp taxonomy fixture creation.
        self.inference.options.return_value=[]
        self.inference.run.side_effect=AssertionError('Existing membership must not invoke candidate generation')
        def verify(service,account,pairs,*args):
            return {(row['message_id'],scope_hash(node)):self.proof(row,node) for row,node in pairs}
        with patch.object(SemanticFitService,'verify',verify):
            result=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        self.assertEqual(result['status'],'sections_reused')
        self.assertEqual(result['applied'],1)
        self.assertEqual({r['decision']['category_id'] for r in self.store.snapshot('personal')},{self.child['id']})
        self.inference.run.assert_not_called()

    def test_opt_in_reuse_does_not_rejudge_published_tree_and_cannot_change_its_scope(self):
        from email_agent.application.section_structure import SectionStructureReview
        from email_agent.application.local_organization_agent import LocalOrganizationAgent
        self.store.enable_relationship_layout('personal');self.inference.reset_mock()
        def verify(service,account,pairs,*args):
            return {(r['message_id'],scope_hash(n)):self.proof(r,n) for r,n in pairs}
        with patch.object(SemanticFitService,'verify',verify),patch.object(SectionStructureReview,'observe',side_effect=AssertionError('Reuse is not fact discovery')),patch.object(SectionStructureReview,'review',side_effect=AssertionError('Reuse is not a new tree decision')),patch.object(LocalOrganizationAgent,'step',return_value=dict(applied=0)):
            result=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        plan=next(p['payload'] for p in self.store.proposals('personal') if p['id']==result['plans'][0])
        agent=LocalOrganizationAgent(self.case.engine,self.store)
        self.assertTrue(agent._supported('personal',plan))
        changed=deepcopy(plan);changed['reason']='A different membership definition'
        self.assertFalse(agent._supported('personal',changed))
        changed=deepcopy(plan);changed['section_analysis']['context_revision']='stale'
        self.assertFalse(agent._supported('personal',changed))
        changed=deepcopy(plan);changed['section_analysis']['fit_proofs']={}
        self.assertFalse(agent._supported('personal',changed))
        changed=deepcopy(plan);changed['operations']=[dict(kind='create',id='unpublished',name=plan['name'],parent_id=self.parent)]
        self.assertFalse(agent._supported('personal',changed))
        self.assertEqual(plan['operations'],[])
        self.inference.run.assert_not_called()

    def test_one_existing_match_is_reused_even_after_novel_group_retries_are_exhausted(self):
        self.inference.reset_mock()  # Exclude the setUp taxonomy fixture creation.
        from email_agent.application.semantic_mail import digest
        row=self.store.snapshot('personal')[0]
        catalog=self.store.section_planning_catalog('personal');root=next(c for c in catalog if c['id']==self.parent)
        revision=digest([VERSION,root,[c for c in catalog if c.get('parent_id')==self.parent]])
        key='section-fit-feedback:'+digest([contract(),'personal',revision,row['message_id'],row_fingerprint(row)])
        self.store.cache(key,json.dumps(dict(attempts=3,reason='No supported new group')))
        self.inference.options.return_value=[]
        self.inference.run.side_effect=AssertionError('Single existing match needs no new proposal')
        def verify(service,account,pairs,*args):
            return {(r['message_id'],scope_hash(n)):self.proof(r,n) for r,n in pairs}
        with patch.object(self.store,'section_planning_batch',return_value=(self.parent,[row])),patch.object(SemanticFitService,'verify',verify):
            result=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        self.assertEqual(result['applied'],1)
        self.assertEqual(self.store.message_row('personal',row['message_id'])['decision']['category_id'],self.child['id'])
        self.inference.run.assert_not_called()

    def test_exhausted_nonmatching_members_are_settled_for_this_context_instead_of_stalling_the_queue(self):
        self.inference.reset_mock()  # Exclude the setUp taxonomy fixture creation.
        from email_agent.application.semantic_mail import digest
        rows=self.store.snapshot('personal');catalog=self.store.section_planning_catalog('personal')
        root=next(c for c in catalog if c['id']==self.parent)
        revision=digest([VERSION,root,[c for c in catalog if c.get('parent_id')==self.parent]])
        for row in rows:
            key='section-fit-feedback:'+digest([contract(),'personal',revision,row['message_id'],row_fingerprint(row)])
            self.store.cache(key,json.dumps(dict(attempts=3,reason='No supported new group')))
        def verify(service,account,pairs,*args):
            return {(r['message_id'],scope_hash(n)):self.proof(r,n,'not_fit') for r,n in pairs}
        with patch.object(SemanticFitService,'verify',verify):
            result=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        self.assertEqual(result['status'],'sections_evidence_exhausted')
        self.assertEqual(result['applied'],0)
        self.assertIsNone(self.store.section_planning_batch('personal'))
        self.assertEqual(self.before,[r['decision'] for r in self.store.snapshot('personal')])
        self.inference.run.assert_not_called()

    def test_existing_section_reuses_every_independently_fitting_member_even_if_generator_omits_them(self):
        self.inference.run.return_value=None
        self.inference.run.side_effect=lambda *a,**kw:(InferenceResult(json.dumps(dict(parent_name=None,rename_reason=None,groups=[])),self.model.provider,self.model.model,{},.01),self.model)
        seen=[]
        def verify(service,account,pairs,*args):
            seen.extend(row['message_id'] for row,node in pairs)
            return {(row['message_id'],scope_hash(node)):self.proof(row,node) for row,node in pairs}
        with patch.object(SemanticFitService,'verify',verify):
            result=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        self.assertEqual(result['applied'],1)
        rows=self.store.snapshot('personal')
        self.assertEqual(set(seen),{r['message_id'] for r in rows})
        self.assertEqual({r['decision']['category_id'] for r in rows},{self.child['id']})

    def test_temporary_verifier_unavailability_does_not_defer_all_members_for_fifteen_minutes(self):
        def response(*a,**kw):
            return InferenceResult(json.dumps(dict(parent_name=None,rename_reason=None,groups=[dict(target_id=self.child['id'],name=self.child['name'],scope=self.child['purpose'],reason='Fixture reuse',compared_ids=[self.child['id']],members=[dict(id='m0',source_id='m0:excerpt:0')])])),self.model.provider,self.model.model,{},.01),self.model
        self.inference.run.side_effect=response
        with patch.object(SemanticFitService,'verify',side_effect=FitPending('Fixture busy provider')):
            result=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        self.assertEqual(result['status'],'sections_verification_pending')
        with self.store.connect() as db:
            due=[r[0] for r in db.execute("SELECT due FROM section_plan_checks WHERE account_id='personal'")]
        self.assertTrue(due and max(due)-time.time()<=31)
        self.assertEqual(self.before,[r['decision'] for r in self.store.snapshot('personal')])

    def test_changed_section_context_reopens_coverage_without_waiting_for_old_failure_delay(self):
        rows=self.store.snapshot('personal')
        self.store.finish_section_planning('personal',rows,'old-section-context',failed=True)
        selected=self.store.section_planning_batch('personal')
        self.assertIsNotNone(selected)
        self.assertEqual(selected[0],self.parent)

    def test_unchanged_context_still_obeys_its_retry_deadline(self):
        from email_agent.application.semantic_mail import digest
        catalog=self.store.section_planning_catalog('personal')
        root=next(c for c in catalog if c['id']==self.parent)
        revision=digest([VERSION,root,[c for c in catalog if c.get('parent_id')==self.parent]])
        self.store.finish_section_planning('personal',self.store.snapshot('personal'),revision,failed=True)
        self.assertIsNone(self.store.section_planning_batch('personal'))

    def test_nonfitting_member_stays_in_parent_while_other_members_reuse_section(self):
        self.inference.run.side_effect=lambda *a,**kw:(InferenceResult(json.dumps(dict(parent_name=None,rename_reason=None,groups=[])),self.model.provider,self.model.model,{},.01),self.model)
        def verify(service,account,pairs,*args):
            return {(row['message_id'],scope_hash(node)):self.proof(row,node,'not_fit' if row['message_id']=='personal-0' else 'fit') for row,node in pairs}
        with patch.object(SemanticFitService,'verify',verify):
            CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        rows={r['message_id']:r for r in self.store.snapshot('personal')}
        self.assertEqual(rows['personal-0']['decision']['category_id'],self.parent)
        self.assertTrue(all(rows[id]['decision']['category_id']==self.child['id'] for id in ('personal-1','personal-2','personal-3')))
