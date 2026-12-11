"""AI-generated internal reorder preserves approved roots, history and ambiguous mail."""
import json
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import Mock,patch
import test_organic_taxonomy as fixture
from email_agent.application.section_planning import CollectionSectionPlanner
from email_agent.application.section_layout import SectionLayoutReview,SYSTEM,validate
from email_agent.application.semantic_fit import SemanticFitService,contract,scope_contract,scope_hash,FitPending
from email_agent.application.semantic_mail import SEMANTIC_VERSION
from email_agent.application.semantic_organizer import row_fingerprint
from email_agent.application.hybrid_ai import InferenceResult
from email_agent.application.navigation_discovery import request
from email_agent.domain.navigation import ancestry

class SectionLayoutTests(unittest.TestCase):
    def setUp(self):
        self.case=fixture.OrganicTaxonomyTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
        self.store=self.case.store;self.root=self.case.classify_parent();self.model=self.case.model()
        self.store.enable_semantic_fit('personal');self.store.enable_navigation_discovery('personal')
        root=next(c for c in self.store.model_catalog('personal',include_observed=False,include_ineligible=True) if c['id']==self.root)
        self.store.save_scope_audit('personal',root,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level='root',reason='Fixture root'))
        for row in self.store.snapshot('personal'):
            frame=deepcopy(row['semantic']);frame['semantic_fit']=self.proof(row,root)
            self.store.put_frame(row,frame,SEMANTIC_VERSION)
        self.inference=Mock();self.inference.options.return_value=[self.model]
        self.inference.run.side_effect=self.old_tree_response
        with patch.object(SemanticFitService,'verify',self.verify):
            for _ in range(2):self.assertEqual(CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')['applied'],1)
        catalog=self.store.model_catalog('personal',include_observed=False)
        self.old=next(c['id'] for c in catalog if c.get('parent_id')==self.root)
        self.leaf=next(c['id'] for c in catalog if c.get('parent_id')==self.old)
        # These tests isolate the reorder transaction from semantic judgments.
        # Supply an explicit current collection-structure proof, like fit proofs.
        from email_agent.application.section_structure import SectionStructureReview,contract as structure_contract,context as structure_context,CHECKS
        def structure(service,account,parent,node,selected,collection,catalog,*args):
            return dict({k:True for k in CHECKS},basis='relationship' if len(ancestry(parent,catalog))==1 else 'purpose',selected_members=['p'+str(i) for i in range(len(selected))],purposes=[dict(label='Fixture current purpose',members=['p'+str(i) for i in range(len(selected))])],relationships=[dict(label='Fixture underlying relationship',members=['p'+str(i) for i in range(len(selected))])] if len(ancestry(parent,catalog))==1 and len(selected)>=3 else [],contract=structure_contract(),context=structure_context(node,ancestry(parent,catalog),selected),qualified=True,reason='Fixture independently useful structure')
        patcher=patch.object(SectionStructureReview,'review',structure);patcher.start();self.addCleanup(patcher.stop)
        def observed(service,account,data,rows,*args):
            return dict(purposes=[dict(label='Required responses',members=data['selected_members'])],relationships=[dict(label='Fixture underlying relationship',members=data['selected_members'])] if len(rows)>=3 else [],unknown=[])
        observation=patch.object(SectionStructureReview,'observe',observed);observation.start();self.addCleanup(observation.stop)

        self.store.enable_relationship_layout('personal')
        self.inference.run.side_effect=self.layout_response

    def proof(self,row,node,verdict='fit'):
        return dict(contract=contract(),scope_hash=scope_hash(node),input_fingerprint=row_fingerprint(row),verdict=verdict,reason='Fixture current complete body',checks=[dict(criterion_id='definition',satisfied=verdict=='fit',evidence=['m0:excerpt:0'])])

    def verify(self,account,pairs,*args):
        out={}
        for row,node in pairs:
            self.store.save_scope_audit(account,node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level=node['kind'],reason='Fixture scope'))
            out[row['message_id'],scope_hash(node)]=self.proof(row,node)
        return out

    def old_tree_response(self,account,key,ids,system,data,schema,*args,**kwargs):
        value=self.case.plan_response(data)
        value['groups'][0]['name']='Legacy layer '+str(len(data['parent_path'])+1)
        value['groups'][0]['scope']='A fixture recurring purpose under '+data['parent']['name']
        return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model

    def layout_response(self,account,key,ids,system,data,schema,*args,**kwargs):
        value=dict(group=dict(target_id=None,name='Project Atlas',scope='All correspondence about the established Atlas project relationship, across its distinct tasks, recipient obligations, operational decisions, progress records and supporting documents; exclude unrelated projects and incidental references.',reason='Relationship first leaves the last level available for precise purposes',replaces=[self.old],members=[dict(id=m['id'],source_id=m['id']+':excerpt:0') for m in data['messages']]))
        return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model

    def test_model_reorders_existing_three_level_tree_without_changing_root_or_mail_state(self):
        before=self.store.snapshot('personal');states=[r['decision']['status'] for r in before]
        with self.store.connect() as db:local_before=[tuple(r) for r in db.execute("SELECT * FROM local_message_state WHERE account_id='personal' ORDER BY message_id")]
        with patch.object(SemanticFitService,'verify',self.verify):
            result=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        self.assertEqual(result['applied'],1)
        catalog=self.store.model_catalog('personal',include_observed=False)
        relationship=next(c for c in catalog if c['name']=='Project Atlas')
        self.assertEqual(relationship['parent_id'],self.root)
        self.assertNotIn(self.old,{c['id'] for c in catalog});self.assertNotIn(self.leaf,{c['id'] for c in catalog})
        rows=self.store.snapshot('personal')
        self.assertEqual(states,[r['decision']['status'] for r in rows])
        with self.store.connect() as db:self.assertEqual(local_before,[tuple(r) for r in db.execute("SELECT * FROM local_message_state WHERE account_id='personal' ORDER BY message_id")])
        self.assertEqual({r['message_id'] for r in before},{r['message_id'] for r in rows})
        self.assertTrue(all(self.store.frame_fit_verified(r,r['semantic']) for r in rows))
        self.assertEqual({r['semantic']['dimensions']['primary_category'] for r in rows},{self.root})
        self.assertEqual({r['decision']['category_id'] for r in rows},{relationship['id']})
        # The same ordinary planner now has a final level available for purposes.
        child_scope=('Concrete required work in the established Atlas project, excluding general feedback requests. '
            'Only communications establishing a current recipient obligation or requesting a specific project response belong here; '
            'exclude generic progress notices, completed work, promotional invitations and correspondence about unrelated projects.')
        def followup(account,key,ids,system,data,schema,*args,**kwargs):
            if system==SYSTEM:value=dict(group=None)
            else:
                value=self.case.plan_response(data);value['groups'][0].update(name='Required responses',scope=child_scope)
                value['groups'][0]['members']=value['groups'][0]['members'][:3]
            return InferenceResult(json.dumps(value),self.model.provider,self.model.model,{},.01),self.model
        self.inference.run.side_effect=followup
        with patch.object(SemanticFitService,'verify',self.verify):
            result=CollectionSectionPlanner(self.case.work,self.case.engine,self.inference).step('personal','mistral')
        self.assertEqual(result['applied'],1)
        catalog=self.store.model_catalog('personal',include_observed=False)
        purpose=next(c for c in catalog if c['name']=='Required responses')
        self.assertGreater(len(purpose['purpose']),240)
        self.assertEqual(purpose['purpose'],child_scope)
        self.assertTrue(all(self.store.frame_fit_verified(r,r['semantic']) for r in self.store.snapshot('personal')))
        self.assertEqual([n['id'] for n in ancestry(purpose['id'],catalog)],[self.root,relationship['id'],purpose['id']])
        self.assertNotIn(purpose['id'],self.store.section_parent_ids('personal'))

    def test_unverified_member_keeps_its_old_assignment_and_nonempty_branch(self):
        def verify(service,account,pairs,*args):
            out=self.verify(account,pairs,*args)
            for row,node in pairs:
                if row['message_id']=='personal-0':out[row['message_id'],scope_hash(node)]=self.proof(row,node,'not_fit')
            return out
        with patch.object(SemanticFitService,'verify',verify):
            SectionLayoutReview(self.case.work,self.case.engine,self.inference).step('personal',60)
        self.assertEqual(self.store.message_row('personal','personal-0')['decision']['category_id'],self.leaf)
        self.assertTrue(all(self.store.message_row('personal',id)['decision']['category_id']!=self.leaf for id in ('personal-1','personal-2','personal-3')))
        self.assertIn(self.old,{c['id'] for c in self.store.catalog('personal')})

    def test_pending_verifier_preserves_tree_and_records_bounded_retry(self):
        before=[r['decision'] for r in self.store.snapshot('personal')]
        with patch.object(SemanticFitService,'verify',side_effect=FitPending('Fixture busy')):
            result=SectionLayoutReview(self.case.work,self.case.engine,self.inference).step('personal',60)
        self.assertEqual(result['status'],'layout_verification_pending')
        self.assertEqual(before,[r['decision'] for r in self.store.snapshot('personal')])
        self.assertTrue(self.store.layout_state('personal',self.root)['due']>0)

    def test_layout_cannot_retire_or_replace_a_root_or_another_account(self):
        root,catalog,rows,automatic,state=self.store.layout_batches('personal')[0]
        summaries,data,_=request('personal',rows,[])
        raw=json.loads(self.layout_response('personal','fixture',[],SYSTEM,data,{},None)[0].text)
        raw['group']['replaces']=[self.root]
        with self.assertRaises(ValueError):validate(json.dumps(raw),summaries,root,catalog,automatic)
        self.assertFalse(self.store.relationship_layout_enabled('university'))

    def test_manual_assignment_and_nonempty_section_are_preserved(self):
        with self.store.connect() as db,db:db.execute("UPDATE message_category_assignments SET source='manual' WHERE account_id='personal' AND message_id='personal-0'")
        with patch.object(SemanticFitService,'verify',self.verify):
            result=SectionLayoutReview(self.case.work,self.case.engine,self.inference).step('personal',60)
        self.assertEqual(result['applied'],1)
        row=self.store.message_row('personal','personal-0')
        self.assertEqual(row['decision']['source'],'manual');self.assertEqual(row['decision']['category_id'],self.leaf)
        self.assertIn(self.leaf,{c['id'] for c in self.store.catalog('personal')})

    def test_missing_or_corrupted_layout_state_does_not_hide_existing_sections(self):
        self.store.layout_state('personal',self.root,dict(superseded='bad metadata',due='invalid'))
        self.assertEqual(self.store.layout_state('personal',self.root),{})
        self.assertEqual({c['id'] for c in self.store.section_planning_catalog('personal')},{c['id'] for c in self.store.model_catalog('personal',include_observed=False)})

    def test_user_customized_section_cannot_be_superseded_by_layout_repair(self):
        with self.store.connect() as db,db:db.execute("UPDATE taxonomy.categories SET name='My own section title' WHERE id=?",(self.old,))
        self.assertNotIn(self.old,self.store.automatic_section_ids('personal'))
        node=next(c for c in self.store.model_catalog('personal',include_observed=False,include_ineligible=True) if c['id']==self.old)
        self.store.save_scope_audit('personal',node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level='section',reason='Fixture reviewed user title'))
        self.store.layout_state('personal',self.root,dict(superseded=[self.old]))
        self.assertIn(self.old,{c['id'] for c in self.store.section_planning_catalog('personal')})

    def test_pending_layout_keeps_its_cohort_and_resumes_without_another_generation(self):
        with patch.object(SemanticFitService,'verify',side_effect=FitPending('Fixture busy')):
            SectionLayoutReview(self.case.work,self.case.engine,self.inference).step('personal',60)
        state=self.store.layout_state('personal',self.root)
        original_ids=state['pending']['ids']
        self.assertIsNone(self.store.section_planning_batch('personal'))
        self.assertIn(self.root,{c['id'] for c in self.store.model_catalog('personal',include_observed=False)})
        with self.store.connect() as db,db:db.execute("UPDATE messages SET internal_date_ms=-internal_date_ms WHERE account_id='personal'")
        self.store.layout_state('personal',self.root,dict(state,due=0))
        batch=self.store.layout_batches('personal')[0]
        self.assertEqual([r['message_id'] for r in batch[2]],original_ids)
        calls=self.inference.run.call_count
        with patch.object(SemanticFitService,'verify',self.verify):
            result=SectionLayoutReview(self.case.work,self.case.engine,self.inference).step('personal',60)
        self.assertEqual(result['applied'],1)
        self.assertEqual(self.inference.run.call_count,calls)

    def test_wire_schema_exposes_only_real_first_level_targets_and_current_body_handles(self):
        from email_agent.application.section_layout import layout_request
        root,catalog,rows,automatic,state=self.store.layout_batches('personal')[0]
        summaries,data,schema=layout_request('personal',root,catalog,rows,automatic,state)
        group=schema['properties']['group']['anyOf'][1]['properties']
        self.assertIn(self.old,group['target_id']['enum']);self.assertNotIn(self.leaf,group['target_id']['enum'])
        self.assertEqual(data['replaceable_first_level_ids'],[self.old])
        handles=group['members']['items']['properties']['source_id']['enum']
        self.assertIn('m0:excerpt:0',handles);self.assertNotIn('m0',handles)

    def test_layout_cannot_add_an_overlapping_peer_without_replacing_old_arrangement(self):
        root,catalog,rows,automatic,state=self.store.layout_batches('personal')[0]
        summaries,data,_=request('personal',rows,[])
        raw=json.loads(self.layout_response('personal','fixture',[],SYSTEM,data,{},None)[0].text)
        raw['group']['replaces']=[]
        with self.assertRaises(ValueError):validate(json.dumps(raw),summaries,root,catalog,automatic)

    def test_rejected_scope_returns_bounded_model_feedback_without_forcing_moves(self):
        before=[r['decision'] for r in self.store.snapshot('personal')]
        def reject(service,account,pairs,*args):return {(row['message_id'],scope_hash(node)):self.proof(row,node,'not_fit') for row,node in pairs}
        with patch.object(SemanticFitService,'verify',reject):
            SectionLayoutReview(self.case.work,self.case.engine,self.inference).step('personal',60)
        state=self.store.layout_state('personal',self.root)
        self.assertEqual(len(state['feedback']),1);self.assertIsNone(state['pending'])
        self.assertEqual(before,[r['decision'] for r in self.store.snapshot('personal')])

    def test_only_unambiguous_structural_source_can_be_resolved_without_model_supplied_id(self):
        original=self.layout_response
        def reply(*args,**kwargs):
            response,model=original(*args,**kwargs);value=json.loads(response.text);value['group']['replaces']=[]
            return replace(response,text=json.dumps(value)),model
        self.inference.run.side_effect=reply
        with patch.object(SemanticFitService,'verify',self.verify):
            result=SectionLayoutReview(self.case.work,self.case.engine,self.inference).step('personal',60)
        self.assertEqual(result['applied'],1)
        proposal=next(p for p in self.store.proposals('personal') if p['payload']['name']=='Project Atlas')
        self.assertTrue(proposal['payload']['section_analysis']['source_reference_resolved'])
        self.assertEqual({r['semantic']['dimensions']['primary_category'] for r in self.store.snapshot('personal')},{self.root})

    def test_missing_source_is_not_resolved_for_ambiguous_or_user_owned_branches(self):
        from email_agent.application.section_layout import resolve_unique_source
        root,catalog,rows,automatic,state=self.store.layout_batches('personal')[0]
        summaries,data,_=request('personal',rows,[])
        raw=json.loads(self.layout_response('personal','fixture',[],SYSTEM,data,{},None)[0].text)
        raw['group']['replaces']=[];raw=json.dumps(raw)
        mapped={s['id']:r for s,r in zip(summaries,rows)}
        self.assertEqual(resolve_unique_source(raw,root,catalog,set(),mapped),(raw,False))
        peer=dict(id='another-auto-branch',parent_id=root['id'],kind='section')
        self.assertEqual(resolve_unique_source(raw,root,catalog+[peer],automatic|{peer['id']},mapped),(raw,False))

    def test_retirement_rechecks_concurrent_user_rename_under_transaction(self):
        self.store.layout_state('personal',self.root,dict(superseded=[self.old]))
        with self.store.connect() as db,db:db.execute('UPDATE message_category_assignments SET category_id=? WHERE account_id=?',(self.root,'personal'))
        original=self.store.automatic_section_ids
        def raced(account):
            ids=original(account)
            with self.store.connect() as db,db:db.execute("UPDATE taxonomy.categories SET name='My concurrent title' WHERE id=?",(self.leaf,))
            return ids
        with patch.object(self.store,'automatic_section_ids',side_effect=raced):self.store.retire_empty_layout_sections('personal',self.root)
        self.assertIn(self.leaf,{n['id'] for n in self.store.catalog('personal')})
