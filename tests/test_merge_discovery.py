"""Real persistence; synthetic evidence and no model/Gmail requests."""
import json,unittest
from dataclasses import replace
import test_root_consolidation as fixture
from email_agent.infrastructure.database import root_consolidation_store as reviews
from email_agent.api.canonical_taxonomy import merge_preview

class DiscoveryTests(unittest.TestCase):
 def setUp(self):
  self.case=fixture.RootConsolidationTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
  self.case.publish();self.case.enable();self.evidence=self.case.evidence;self.store=self.case.store
 def add_root(self,start,name):
  fresh=self.case.fixture.base.base;ids=[]
  for i in range(start,start+3):
   id='extra-review-'+str(i);ids.append(id);fresh.add(id,'Synthetic collaborative decision');fresh.messages.record_search_content('personal',id,'The project requires a current collaborative decision and document review.',complete=True)
  rows=list(self.store.message_rows('personal',ids).values())
  self.evidence.save('personal',rows,[replace(self.case.fixture.analysis(r),new_root=dict(name=name,scope='Recurring collaborative work and related project communication')) for r in rows],'fixture','reader')
  return next(r['root_id'] for r in self.evidence.current_records('personal') if r['message_id']==ids[0])
 def test_justified_overlap_queues_a_check_but_never_applies_a_merge(self):
  context=self.evidence.context('personal');before=self.case.assignments()
  check=self.case.check(self.case.roots[0],False,'These are supported child workflows of one enduring collaborative area',relation='overlapping',merge_justified=True,broader_name='Collaborative work',broader_scope='Recurring collaborative projects and their coordination and document purposes')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[check],root_merges=[])),context,None)
  found=[p for p in self.store.proposals('personal') if p['payload'].get('action')=='merge_roots']
  self.assertEqual(len(found),1);self.assertEqual(found[0]['status'],'validation_pending');self.assertEqual(self.case.assignments(),before)
 def test_pending_choice_does_not_hide_an_independent_new_pair(self):
  _,old,_=self.case.proposal();third=self.add_root(6,'Project planning');fourth=self.add_root(9,'Project followups')
  context=self.evidence.context('personal')
  for r in context['roots']:r['review_required']=r['id']==third
  before=self.case.assignments();check=self.case.check(third,False,'A narrower recurring activity belongs under the peer',nearest_root_id=fourth,relation='narrower')
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=[check],root_merges=[old])),context,None)
  found=[p for p in self.store.proposals('personal') if p['payload'].get('action')=='merge_roots']
  self.assertEqual(len(found),2);self.assertTrue(any(set(p['payload']['merge_roots'])=={third,fourth} for p in found));self.assertEqual(self.case.assignments(),before)
 def test_target_retains_a_published_category_when_a_draft_is_combined(self):
  draft=self.add_root(6,'Project workshops');context={r['id']:r for r in self.evidence.context('personal')['roots']};published=self.case.roots[0]
  value=dict(root_ids=[published,draft],target_root_id=draft,name='Collaborative work',scope='Collaboration across projects and recurring purposes',reason='The two memberships support one area',evidence_message_ids=[context[id]['members'][0]['message_id'] for id in (published,draft)])
  with self.assertRaisesRegex(ValueError,'existing published'):reviews.propose(self.evidence,'personal',value,context,None)
  value['target_root_id']=published;id=reviews.propose(self.evidence,'personal',value,context,None)
  self.assertEqual(next(p for p in self.store.proposals('personal') if p['id']==id)['payload']['merge_target'],published)
 def test_existing_published_roots_are_reviewed_before_unapproved_drafts(self):
  draft=self.add_root(6,'Project workshops');context=self.evidence.context('personal')
  self.assertEqual({r['id'] for r in context['roots'] if r.get('review_required')},set(self.case.roots))
  checks=[self.case.check(root,True,'Distinct recurring broad membership') for root in self.case.roots]
  self.evidence.record_root_review('personal',json.dumps(dict(root_checks=checks,root_merges=[])),context,None)
  self.assertTrue(next(r for r in self.evidence.context('personal')['roots'] if r['id']==draft)['review_required'])
 def test_stale_unapproved_preview_is_archived_without_touching_user_approval(self):
  p,_,_=self.case.proposal();before=self.case.assignments()
  with self.store.connect() as db,db:
   db.execute("UPDATE tag_concepts SET scope='Changed current membership scope' WHERE id=?",(self.case.roots[0],))
   reviews.pending_merges(db,'personal')
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(p['id'],)).fetchone()[0],'superseded')
   db.execute("UPDATE semantic_taxonomy_proposals SET status='approved' WHERE id=?",(p['id'],))
   reviews.pending_merges(db,'personal')
   self.assertEqual(db.execute('SELECT status FROM semantic_taxonomy_proposals WHERE id=?',(p['id'],)).fetchone()[0],'approved')
  self.assertEqual(self.case.assignments(),before)

 def test_the_server_rejects_a_legacy_draft_target_even_with_a_positive_verdict(self):
  import time
  from email_agent.application.semantic_mail import digest
  draft=self.add_root(6,'Project workshops');published=self.case.roots[0];context={r['id']:r for r in self.evidence.context('personal')['roots']}
  value=dict(root_ids=[published,draft],target_root_id=published,name='Collaborative work',scope='Collaboration across projects and recurring purposes',reason='One broad area',evidence_message_ids=[context[id]['members'][0]['message_id'] for id in (published,draft)])
  id=reviews.propose(self.evidence,'personal',value,context,None);row=next(p for p in self.store.proposals('personal') if p['id']==id);plan=row['payload'];plan['merge_target']=draft;fingerprint=digest(plan)
  with self.store.connect() as db,db:
   db.execute("UPDATE semantic_taxonomy_proposals SET payload=?,fingerprint=?,status='suggested' WHERE id=?",(json.dumps(plan),fingerprint,id))
   db.execute('INSERT OR REPLACE INTO tag_merge_validations VALUES(?,?,1,?,NULL,?)',(id,fingerprint,'Historical compatible membership',time.time()))
  before=self.case.assignments()
  with self.assertRaisesRegex(ValueError,'existing published'):self.store.decide('personal',id,fingerprint,True)
  self.assertEqual(self.case.assignments(),before)


class PreviewTests(unittest.TestCase):
 def plan(self):
  return dict(action='merge_roots',name='Combined broad name',merge_target='r1',expected_roots=[dict(id='r0',name='New proposal',state='collecting',category_id=None),dict(id='r1',name='Existing work',state='published',category_id='existing')])
 def test_draft_and_proposed_rename_are_not_presented_as_existing_categories(self):
  value=merge_preview(self.plan(),[dict(id='existing',name='Existing work')])
  self.assertEqual(value['merge_kind'],'expand_category');self.assertEqual(value['merge_sources'][0]['state'],'proposed');self.assertEqual(value['merge_target']['name'],'Existing work');self.assertTrue(value['merge_preview_ready'])
 def test_two_published_sources_are_a_real_category_merge(self):
  plan=self.plan();plan['expected_roots'][0].update(state='published',category_id='second')
  value=merge_preview(plan,[dict(id='existing',name='Existing work'),dict(id='second',name='New proposal')])
  self.assertEqual(value['merge_kind'],'existing_categories');self.assertTrue(value['merge_preview_ready'])
 def test_missing_or_renamed_current_target_cannot_offer_an_approval(self):
  for catalog in ([],[dict(id='existing',name='Renamed after preview')]):self.assertFalse(merge_preview(self.plan(),catalog)['merge_preview_ready'])
 def test_a_draft_target_cannot_replace_an_existing_published_identity(self):
  plan=self.plan();plan['merge_target']='r0'
  self.assertFalse(merge_preview(plan,[dict(id='existing',name='Existing work')])['merge_preview_ready'])
