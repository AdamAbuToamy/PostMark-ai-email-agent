"""Deterministic semantic-review gates. No real mail or model calls."""
import json,unittest
from unittest.mock import Mock,patch
from dataclasses import replace
from email_agent.application.merge_review import validate,request,MergeReview
from email_agent.infrastructure.database.merge_review_store import MergeReviewStore,initialize
from email_agent.infrastructure.database import root_consolidation_store as roots
import test_root_consolidation as fixtures

class MergeReviewTests(unittest.TestCase):
 def setUp(self):
  self.fixture=fixtures.RootConsolidationTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
  self.fixture.publish();self.fixture.enable()
  self.evidence=self.fixture.evidence;self.semantic=self.fixture.store;self.adapter=MergeReviewStore(self.evidence)
 def candidate(self):
  context=self.evidence.context('personal');selected={r['id']:r for r in context['roots']}
  value=dict(root_ids=self.fixture.roots,target_root_id=self.fixture.roots[0],name='Collaborative research',scope='Research collaboration across projects',reason='Candidate proposer argument must not be supplied to the checker',evidence_message_ids=[selected[i]['members'][0]['message_id'] for i in self.fixture.roots])
  id=roots.propose(self.evidence,'personal',value,selected,123)
  row=self.adapter.pending('personal');self.assertEqual(row['id'],id)
  return row
 def verdict(self,row,compatible=True):
  return dict(compatible=compatible,boundary_basis='shared_user_area' if compatible else 'unbounded_parent',child_sections=[dict(root_id=r['id'],name=r['name']) for r in row['roots']] if compatible else [],reason='Independent membership decision',evidence_message_ids=[r['members'][0]['message_id'] for r in row['roots']])
 def refinement(self):
  old=self.candidate();self.assertTrue(self.adapter.save(old,self.verdict(old),124))
  fresh=self.fixture.fixture.base.base
  ids=['research-extension-'+str(i) for i in range(3)]
  for id in ids:
   fresh.add(id,'Synthetic research communication')
   fresh.messages.record_search_content('personal',id,'A recurring collaborative research decision and project document.',complete=True)
  rows=list(self.semantic.message_rows('personal',ids).values())
  self.evidence.save('personal',rows,[replace(self.fixture.fixture.analysis(r),new_root=dict(name='Research resources',scope='Recurring collaborative research resources and project communications')) for r in rows],'fixture','reader')
  selected={r['id']:r for r in self.evidence.context('personal')['roots']}
  suggestion=dict(root_ids=list(selected),target_root_id=old['plan']['merge_target'],name='Research collaboration and resources',scope='Recurring research coordination, records, resources and project communications',reason='These are distinct branches of one research area',evidence_message_ids=[r['members'][0]['message_id'] for r in selected.values()])
  id=roots.propose(self.evidence,'personal',suggestion,selected,125)
  row=self.adapter.pending('personal');self.assertEqual(row['id'],id)
  return old,row
 def test_verified_larger_parent_replaces_unapproved_pairs_atomically(self):
  old,new=self.refinement();before=self.fixture.assignments()
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(old['id'],)).fetchone()[0],'suggested')
  self.assertTrue(self.adapter.save(new,self.verdict(new),126))
  with self.semantic.connect() as db:
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(old['id'],)).fetchone()[0],'superseded')
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(new['id'],)).fetchone()[0],'suggested')
  self.assertEqual(self.fixture.assignments(),before)
 def test_rejected_refinement_preserves_previous_verified_choice(self):
  old,new=self.refinement();self.assertTrue(self.adapter.save(new,self.verdict(new,False),126))
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(old['id'],)).fetchone()[0],'suggested')
 def test_concurrent_user_approval_cannot_be_replaced_by_refinement(self):
  old,new=self.refinement()
  with self.semantic.connect() as db,db:db.execute("UPDATE semantic_taxonomy_proposals SET status='approved' WHERE id=?",(old['id'],))
  self.assertTrue(self.adapter.save(new,self.verdict(new),126))
  with self.semantic.connect() as db:
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(old['id'],)).fetchone()[0],'approved')
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(new['id'],)).fetchone()[0],'superseded')
 def test_pending_merge_is_hidden_from_approval_and_preserves_assignments(self):
  before=self.fixture.assignments();row=self.candidate()
  with self.assertRaisesRegex(ValueError,'compatibility'):self.semantic.decide('personal',row['id'],row['fingerprint'],True)
  self.assertEqual(self.fixture.assignments(),before)
 def test_blinded_request_uses_actual_purpose_distributions(self):
  row=self.candidate();data,schema,ids=request(row)
  self.assertNotIn(row['plan']['reason'],json.dumps(data));self.assertTrue(ids)
  self.assertEqual(data['roots'][0]['purpose_distribution'],row['roots'][0]['purpose_distribution'])
 def test_shared_parent_requires_a_separate_owned_child_for_every_source(self):
  row=self.candidate();verdict=self.verdict(row)
  verdict['child_sections']=verdict['child_sections'][:1]
  with self.assertRaisesRegex(ValueError,'Every source'):validate(json.dumps(verdict),row)
  verdict=self.verdict(row);verdict['child_sections'][0]['root_id']='foreign-root'
  with self.assertRaises(ValueError):validate(json.dumps(verdict),row)
 def test_distinct_leaf_workflows_cannot_be_used_as_a_rejection_basis(self):
  row=self.candidate();verdict=self.verdict(row,False)
  verdict['boundary_basis']='different_workflows'
  with self.assertRaisesRegex(ValueError,'parent area'):validate(json.dumps(verdict),row)
  verdict['boundary_basis']='shared_user_area'
  with self.assertRaises(ValueError):validate(json.dumps(verdict),row)
  for basis in ('unbounded_parent','scope_omission','duplicate_parent'):
   verdict['boundary_basis']=basis
   self.assertFalse(validate(json.dumps(verdict),row)['compatible'])
 def test_positive_result_requires_evidence_from_every_root(self):
  row=self.candidate();verdict=self.verdict(row);verdict['evidence_message_ids']=verdict['evidence_message_ids'][:1]
  with self.assertRaises(ValueError):validate(json.dumps(verdict),row)
  verdict['evidence_message_ids']=['foreign-account-message']
  with self.assertRaises(ValueError):validate(json.dumps(verdict),row)
 def test_rejection_preserves_data_and_cannot_be_approved(self):
  before=self.fixture.assignments();row=self.candidate()
  self.assertTrue(self.adapter.save(row,validate(json.dumps(self.verdict(row,False)),row),124))
  with self.assertRaises(ValueError):self.semantic.decide('personal',row['id'],row['fingerprint'],True)
  self.assertEqual(self.fixture.assignments(),before);self.assertIsNone(self.adapter.pending('personal'))
 def test_confirmation_allows_only_human_approval(self):
  before=self.fixture.assignments();row=self.candidate()
  self.assertTrue(self.adapter.save(row,self.verdict(row),124))
  self.assertEqual(self.fixture.assignments(),before)
  with self.assertRaises(ValueError):self.semantic.decide('personal',row['id'],row['fingerprint'],True,authority='standing')
  self.assertEqual(self.semantic.decide('personal',row['id'],row['fingerprint'],True),'approved')
 def test_changed_scope_cannot_use_a_stale_confirmation(self):
  row=self.candidate()
  with self.semantic.connect() as db,db:db.execute("UPDATE tag_concepts SET scope='Changed actual scope' WHERE id=?",(row['roots'][0]['id'],))
  self.assertFalse(self.adapter.save(row,self.verdict(row),124))
  with self.assertRaises(ValueError):self.semantic.decide('personal',row['id'],row['fingerprint'],True)
 def test_per_candidate_attempt_limits_survive_reinitialization(self):
  row=self.candidate();self.assertTrue(self.adapter.reserve(row));self.assertTrue(self.adapter.reserve(row));self.assertFalse(self.adapter.reserve(row))
  with self.semantic.connect() as db,db:initialize(db)
  self.assertFalse(self.adapter.reserve(row))
 def test_schema_does_not_allow_foreign_proof_or_nonboolean_verdict(self):
  row=self.candidate();v=self.verdict(row);v['compatible']='true'
  with self.assertRaises(ValueError):validate(json.dumps(v),row)
 def test_legacy_unapproved_merge_is_quarantined_but_human_approval_is_preserved(self):
  row=self.candidate()
  with self.semantic.connect() as db,db:
   db.execute("UPDATE semantic_taxonomy_proposals SET status='suggested' WHERE id=?",(row['id'],));initialize(db)
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(row['id'],)).fetchone()[0],'validation_pending')
   db.execute("UPDATE semantic_taxonomy_proposals SET status='approved' WHERE id=?",(row['id'],));initialize(db)
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(row['id'],)).fetchone()[0],'approved')
 def test_no_allowed_model_does_not_consume_review_attempts(self):
  row=self.candidate();inference=Mock();inference.options.return_value=[]
  self.assertEqual(MergeReview(self.adapter,Mock(),inference).step('personal')['status'],'catalog_waiting_capacity')
  inference.run.assert_not_called()
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_merge_validation_attempts').fetchone()[0],0)
 def test_busy_eligible_model_keeps_the_next_review_turn_without_spending_an_attempt(self):
  self.candidate();inference=Mock();cap=self.fixture.fixture.base.cap
  inference.options.side_effect=lambda *a,**kw:[cap] if kw.get('include_busy') else []
  result=MergeReview(self.adapter,Mock(),inference).step('personal')
  self.assertEqual(result['status'],'catalog_waiting_turn')
  self.assertEqual(result['waiting_providers'],[cap.provider])
  self.assertEqual(result['requests'],0);inference.run.assert_not_called()
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_merge_validation_attempts').fetchone()[0],0)
 def test_overlapping_check_does_not_implicitly_create_a_merge(self):
  context=self.evidence.context('personal')
  check=self.fixture.check(self.fixture.roots[0],False,'Two areas have overlapping language but distinct substantive purposes',relation='overlapping',broader_name='Synthetic umbrella',broader_scope='Synthetic combination')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[check],root_merges=[])),context,None)
  self.assertFalse(any(p['payload'].get('action')=='merge_roots' for p in self.semantic.proposals('personal')))

 def test_previous_daily_volume_does_not_block_a_new_candidate(self):
  import time
  row=self.candidate()
  with self.semantic.connect() as db,db:
   for i in range(64):db.execute('INSERT INTO tag_merge_validation_attempts(proposal_id,fingerprint,created_at) VALUES(?,?,?)',('other-'+str(i),'other',time.time()))
  self.assertTrue(self.adapter.reserve(row))
  self.assertTrue(self.adapter.reserve(row))
  self.assertFalse(self.adapter.reserve(row))
 def test_stale_evidence_waits_for_current_readings_before_any_model_request(self):
  row=self.candidate();before=self.fixture.assignments()
  with self.semantic.connect() as db,db:db.execute("UPDATE tag_analyses SET version='scope-pending:tag-analysis-2' WHERE account_id='personal' AND message_id=?",(next(iter(row['plan']['evidence_fingerprints'])),))
  self.assertIsNone(self.adapter.pending('personal'))
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(row['id'],)).fetchone()[0],'validation_pending')
  self.assertEqual(self.fixture.assignments(),before)
 def test_changed_preview_requires_new_validation(self):
  row=self.candidate();self.assertTrue(self.adapter.save(row,self.verdict(row),124))
  selected={r['id']:r for r in row['roots']}
  suggestion=dict(root_ids=row['plan']['merge_roots'],target_root_id=row['plan']['merge_target'],name=row['plan']['name'],scope='Changed combined membership',reason='Changed candidate',evidence_message_ids=self.verdict(row)['evidence_message_ids'])
  self.assertEqual(roots.propose(self.evidence,'personal',suggestion,selected,125),row['id'])
  latest=self.adapter.pending('personal');self.assertNotEqual(latest['fingerprint'],row['fingerprint'])
  with self.assertRaises(ValueError):self.semantic.decide('personal',row['id'],latest['fingerprint'],True)
 def test_corrected_meaning_is_not_lost_behind_an_old_rejected_proposal_key(self):
  row=self.candidate();before=self.fixture.assignments()
  self.assertTrue(self.adapter.save(row,self.verdict(row,False),124))
  selected={r['id']:r for r in row['roots']}
  suggestion=dict(root_ids=row['plan']['merge_roots'],target_root_id=row['plan']['merge_target'],name='Research and collaboration',scope='Research project records, resources and coordination communications',reason='Corrected complete parent scope',evidence_message_ids=self.verdict(row)['evidence_message_ids'])
  id=roots.propose(self.evidence,'personal',suggestion,selected,125)
  self.assertNotEqual(id,row['id']);fresh=self.adapter.pending('personal');self.assertEqual(fresh['id'],id)
  with self.assertRaises(ValueError):self.semantic.decide('personal',id,fresh['fingerprint'],True)
  self.assertEqual(self.fixture.assignments(),before)
 def test_new_review_policy_can_reconsider_an_automatic_rejection_without_reviving_it(self):
  row=self.candidate();self.assertTrue(self.adapter.save(row,self.verdict(row,False),124))
  suggestion=dict(root_ids=row['plan']['merge_roots'],target_root_id=row['plan']['merge_target'],name=row['plan']['name'],scope=row['plan']['merge_scope'],reason='New hierarchy policy review',evidence_message_ids=self.verdict(row)['evidence_message_ids'])
  with patch('email_agent.application.merge_review.REVIEW_CONTRACT','synthetic-next-policy'):
   id=roots.propose(self.evidence,'personal',suggestion,{r['id']:r for r in row['roots']},125)
  self.assertNotEqual(id,row['id'])
  with self.semantic.connect() as db:
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(row['id'],)).fetchone()[0],'superseded')
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(id,)).fetchone()[0],'validation_pending')

 def test_long_explanation_does_not_discard_valid_semantic_decision(self):
  row=self.candidate();value=self.verdict(row,False);value['reason']='A detailed independent scope distinction. '*20
  result=validate(json.dumps(value),row)
  self.assertFalse(result['compatible']);self.assertEqual(len(result['reason']),500)
  self.assertEqual(result['evidence_message_ids'],value['evidence_message_ids'])

 def test_exact_cached_verdict_recovers_after_attempt_cap_without_new_request(self):
  import time
  from email_agent.application.merge_review import SYSTEM
  from email_agent.application.semantic_mail import digest
  row=self.candidate();data,schema,ids=request(row)
  key='merge-check:'+digest([SYSTEM,row['id'],row['fingerprint'],data,schema])
  value=self.verdict(row,False);value['reason']='A detailed scope distinction. '*22
  with self.semantic.connect() as db,db:
   for i in range(2):db.execute('INSERT INTO tag_merge_validation_attempts(proposal_id,fingerprint,created_at) VALUES(?,?,?)',(row['id'],row['fingerprint'],time.time()-120))
   cursor=db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,status,usage,created_at) VALUES('personal','fixture','reader',?,'done',?,?)",(key+':model:fixture:credential:fixture',json.dumps(dict(purpose='merge_compatibility_review')),time.time()-120))
   db.execute('INSERT INTO hybrid_responses VALUES(?,?)',(cursor.lastrowid,json.dumps(value)))
  inference=Mock();result=MergeReview(self.adapter,Mock(),inference).step('personal')
  self.assertTrue(result['progress']);inference.options.assert_not_called();inference.run.assert_not_called()
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT accepted FROM tag_merge_validations WHERE proposal_id=?',(row['id'],)).fetchone()[0],0)

 def test_exhausted_unverified_preview_never_waits_forever_or_changes_mail(self):
  import time
  row=self.candidate();before=self.fixture.assignments()
  with self.semantic.connect() as db,db:
   for i in range(2):db.execute('INSERT INTO tag_merge_validation_attempts(proposal_id,fingerprint,created_at) VALUES(?,?,?)',(row['id'],row['fingerprint'],time.time()-120))
  self.assertIsNone(self.adapter.pending('personal'))
  with self.semantic.connect() as db:
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(row['id'],)).fetchone()[0],'superseded')
   self.assertTrue(db.execute("SELECT 1 FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='merge_validation_inconclusive'",(row['id'],)).fetchone())
  self.assertEqual(self.fixture.assignments(),before)

 def test_independent_merge_reader_receives_other_published_roots(self):
  from email_agent.infrastructure.database.merge_review_store import published_peers
  row=self.candidate()
  with self.semantic.connect() as db,db:
   original=db.execute('SELECT * FROM tag_concepts WHERE id=?',(self.fixture.roots[0],)).fetchone()
   names=[r[1] for r in db.execute('PRAGMA table_info(tag_concepts)')]
   values=dict(original);values.update(id='other-published-root',name='Another existing area',name_key='another existing area',scope='An already published parent boundary',category_id='other-category')
   db.execute('INSERT INTO tag_concepts('+','.join(names)+') VALUES('+','.join('?' for _ in names)+')',[values[k] for k in names])
  self.assertFalse(self.adapter.save(row,self.verdict(row),124))
  with self.semantic.connect() as db:self.assertEqual(published_peers(db,'personal',self.fixture.roots)[0]['id'],'other-published-root')
  row['existing_roots']=[dict(id='peer',name='Existing parent',scope='Actual parent membership',state='published')]
  data,_,_=request(row)
  self.assertEqual(data['existing_roots'][0]['scope'],'Actual parent membership')
 def add_peer(self):
  with self.semantic.connect() as db,db:
   original=dict(db.execute('SELECT * FROM tag_concepts WHERE id=?',(self.fixture.roots[0],)).fetchone())
   original.update(id='new-peer',name='Another domain',name_key='another domain',scope='A newly published distinct user area',category_id='peer-category')
   names=list(original);db.execute('INSERT INTO tag_concepts('+','.join(names)+') VALUES('+','.join('?' for _ in names)+')',[original[k] for k in names])
 def test_changed_peers_do_not_delay_a_verified_unchanged_folder_choice(self):
  row=self.candidate();self.assertTrue(self.adapter.save(row,self.verdict(row),124));before=self.fixture.assignments();self.add_peer()
  result=self.fixture.engine.decide('personal',row['id'],row['fingerprint'],True)
  self.assertEqual(result['status'],'applied');self.assertEqual(self.fixture.assignments(),before)
  self.assertIsNone(self.adapter.pending('personal'))
  with self.semantic.connect() as db:
   self.assertEqual(db.execute('SELECT COUNT(*) FROM tag_merge_validation_attempts WHERE proposal_id=?',(row['id'],)).fetchone()[0],0)
 def test_context_refresh_preserves_old_consent_token_but_not_a_changed_choice(self):
  row=self.candidate();self.assertTrue(self.adapter.save(row,self.verdict(row),124));self.add_peer()
  pending=self.adapter.pending('personal');self.assertEqual(pending['status'],'validation_pending')
  self.assertEqual(self.semantic.decide('personal',row['id'],row['fingerprint'],True),'approved')
  with self.semantic.connect() as db,db:
   plan=json.loads(db.execute('SELECT payload FROM semantic_taxonomy_proposals WHERE id=?',(row['id'],)).fetchone()[0]);plan['name']='Changed choice'
   from email_agent.application.semantic_mail import digest
   db.execute('UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=? WHERE id=?',(json.dumps(plan),digest(plan),row['id']))
  with self.assertRaisesRegex(ValueError,'Proposal changed'):self.semantic.decide('personal',row['id'],row['fingerprint'],True)
 def test_rejection_of_fresh_comparison_never_publishes_saved_approval(self):
  row=self.candidate();self.assertTrue(self.adapter.save(row,self.verdict(row),124));self.add_peer();before=self.fixture.assignments()
  self.semantic.decide('personal',row['id'],row['fingerprint'],True);pending=self.adapter.pending('personal')
  self.assertTrue(self.adapter.save(pending,self.verdict(pending,False),125));self.evidence.resume_root_merges('personal')
  self.assertEqual(self.fixture.assignments(),before)
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(row['id'],)).fetchone()[0],'superseded')
 def test_transport_outages_preserve_approval_and_do_not_spend_semantic_attempts(self):
  import time
  from email_agent.application.hybrid_ai import ModelFailure
  row=self.candidate();self.assertTrue(self.adapter.save(row,self.verdict(row),124));self.add_peer()
  self.semantic.decide('personal',row['id'],row['fingerprint'],True)
  inference=Mock();inference.options.return_value=[type('Model',(),dict(free=True,provider='fixture',model='reader'))()]
  count=0
  def fail(*args,**kwargs):
   nonlocal count
   count+=1
   with self.semantic.connect() as db,db:db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,status,error,created_at) VALUES('personal','fixture','reader',?,'failed','network_unavailable',?)",('merge-transport-'+str(count),time.time()))
   raise ModelFailure('no_eligible_model','Wire timed out')
  inference.run.side_effect=fail;reviewer=MergeReview(self.adapter,self.fixture.work,inference)
  for _ in range(3):
   self.assertEqual(reviewer.step('personal')['status'],'merge_review_waiting')
   with self.semantic.connect() as db,db:db.execute('UPDATE tag_merge_validation_attempts SET created_at=0')
  pending=self.adapter.pending('personal');self.assertIsNotNone(pending);self.assertEqual(pending['status'],'approved')
  with self.semantic.connect() as db:
   self.assertEqual(db.execute("SELECT COUNT(*) FROM tag_merge_validation_attempts WHERE proposal_id=? AND outcome='transport'",(row['id'],)).fetchone()[0],3)
   self.assertEqual(db.execute("SELECT COUNT(*) FROM hybrid_attempts WHERE task_key LIKE 'merge-transport-%'").fetchone()[0],3)
  self.assertTrue(self.semantic.user_approved('personal',row['id']))
 def test_changed_member_does_not_block_certified_folder_union(self):
  row=self.candidate();self.assertTrue(self.adapter.save(row,self.verdict(row),124));before=self.fixture.assignments()
  message=self.fixture.rows[0]['message_id'];self.fixture.fixture.base.base.messages.record_search_content('personal',message,'A changed current research decision requiring a new reading.',complete=True)
  result=self.fixture.engine.decide('personal',row['id'],row['fingerprint'],True)
  self.assertEqual(result['status'],'applied');self.assertEqual(self.fixture.assignments(),before)
  self.assertIsNone(self.adapter.pending('personal'))
 def test_http_approval_publishes_verified_folder_union_without_new_inference(self):
  from fastapi import FastAPI
  from fastapi.testclient import TestClient
  from email_agent.api.canonical_taxonomy import register_canonical_taxonomy
  from email_agent.application.catalog_review import CatalogReview
  from email_agent.application.tag_pipeline import TagPipeline
  from email_agent.infrastructure.database.catalog_review_store import CatalogReviewStore
  row=self.candidate();self.assertTrue(self.adapter.save(row,self.verdict(row),124));before=self.fixture.assignments()
  messages=self.fixture.fixture.base.base.messages
  messages.record_search_content('personal',self.fixture.rows[0]['message_id'],'Changed current body requiring a new reading.',complete=True)
  app=FastAPI();app.state.semantic_organizer=self.fixture.engine
  register_canonical_taxonomy(app,messages,self.semantic.categories)
  catalog=CatalogReview(CatalogReviewStore(self.evidence),self.fixture.work,Mock())
  app.state.tag_pipeline=TagPipeline(self.evidence,self.fixture.work,Mock(),catalog_review=catalog,merge_review=MergeReview(self.adapter,self.fixture.work,Mock()))
  with TestClient(app,client=('127.0.0.1',1234)) as client:
   response=client.post('/api/taxonomy/personal/proposals/decide',headers={'X-Email-Agent-Action':'message-management'},json=dict(items=[dict(id=row['id'],fingerprint=row['fingerprint'])],approved=True,confirmed=True))
   preview=next(p for p in client.get('/api/taxonomy/personal').json()['proposals'] if p['id']==row['id'])
  self.assertEqual(response.status_code,200);result=response.json()['results'][0]
  self.assertEqual(result['status'],'applied');self.assertFalse(result.get('publication_pending',False))
  self.assertEqual(preview['state'],'published')
  self.assertIsNone(catalog.store.pending_request('personal'))
  self.assertEqual(self.fixture.assignments(),before)
  with self.semantic.connect() as db:
   self.assertIsNotNone(db.execute("SELECT 1 FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='approved' AND json_extract(after_json,'$.authority')='user'",(row['id'],)).fetchone())
 def test_saved_approval_precedes_older_unapproved_published_candidates(self):
  self.candidate();fresh=self.fixture.fixture.base.base;drafts=[]
  for offset in range(2):
   ids=['priority-'+str(offset)+'-'+str(i) for i in range(3)]
   for id in ids:
    fresh.add(id,'Synthetic collaborative research');fresh.messages.record_search_content('personal',id,'A current recurring research decision and project record.',complete=True)
   rows=list(self.semantic.message_rows('personal',ids).values())
   self.evidence.save('personal',rows,[replace(self.fixture.fixture.analysis(r),new_root=dict(name='Research branch '+str(offset),scope='Recurring collaborative research resources and records')) for r in rows],'fixture','reader')
   drafts.append(next(r['root_id'] for r in self.evidence.current_records('personal') if r['message_id']==ids[0]))
  context={r['id']:r for r in self.evidence.context('personal')['roots']}
  suggestion=dict(root_ids=drafts,target_root_id=drafts[0],name='Research resources',scope='Recurring research resources and records',reason='Distinct branches of one research area',evidence_message_ids=[context[id]['members'][0]['message_id'] for id in drafts])
  id=roots.propose(self.evidence,'personal',suggestion,context,125)
  with self.semantic.connect() as db:row=dict(db.execute('SELECT * FROM semantic_taxonomy_proposals WHERE id=?',(id,)).fetchone())
  row['plan']=json.loads(row['payload']);row['roots']=[context[id] for id in drafts]
  self.assertTrue(self.adapter.save(row,self.verdict(row),126));self.add_peer()
  self.semantic.decide('personal',id,row['fingerprint'],True)
  pending=self.adapter.pending('personal');self.assertEqual(pending['id'],id);self.assertEqual(pending['status'],'approved')
 def test_waiting_category_creation_is_not_dispatched_to_the_merge_reviewer(self):
  with self.semantic.connect() as db,db:
   create=db.execute("SELECT id FROM semantic_taxonomy_proposals WHERE json_extract(payload,'$.action')='create' LIMIT 1").fetchone()[0]
   db.execute("UPDATE semantic_taxonomy_proposals SET status='approved' WHERE id=?",(create,))
  self.assertIsNone(self.adapter.pending('personal'))
  with self.semantic.connect() as db:self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(create,)).fetchone()[0],'approved')
