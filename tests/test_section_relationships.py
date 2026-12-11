"""AI aliases select cohorts, never supply membership or change action evidence."""
import json,unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
from email_agent.application.section_relationships import RelationshipLabels,load_aliases,apply_aliases
from email_agent.application.hybrid_ai import ModelCapability,InferenceResult
from email_agent.application.semantic_fit import FitPending

class RelationshipLabelTests(unittest.TestCase):
 def setUp(self):
  self.values={};self.review='review-a'
  self.store=Mock()
  def cache(key,value=None):
   if value is not None:self.values[key]=value;return value
   return self.values.get(key)
  self.store.cache.side_effect=cache
  self.store.rebuild.side_effect=lambda _:self.review
  self.model=ModelCapability('fixture','model',64000,free=True,validated=True,structured=True)
  self.work=Mock();self.work.candidates.return_value=[self.model];self.work.preference.return_value='auto'
  self.inference=Mock();self.inference.options.return_value=[self.model];self.store.verification_rejections.return_value=set()
  self.rows=[dict(account_id='personal',message_id=str(i),subject='Fixture',sender='fixture@example.invalid',body='Current synthetic evidence '+str(i),headers={},content_complete=True,decision=dict(category_id='parent',source='automatic')) for i in range(4)]
  labels=['Observed Project','Observed Project task','Observed Project updates','Different Project']
  self.observations=[dict(id='m'+str(i),relationship=label,current_action='Distinct action '+str(i),assertion='Synthetic exact current evidence',evidence='m'+str(i)+':excerpt:0') for i,label in enumerate(labels)]
  self.reply=dict(mappings=[dict(id='m'+str(i),relationship='Observed Project' if i<3 else 'Different Project') for i in range(4)])
  self.inference.run.side_effect=lambda *a,**k:(InferenceResult(json.dumps(self.reply),'fixture','model',{},.01),self.model)
  self.service=RelationshipLabels(self.work,self.store,self.inference)
 def run_review(self,root='root',observations=None):return self.service.reconcile('personal',root,'Approved area',self.rows,observations or self.observations,30)
 def test_ai_can_join_aliases_without_changing_actions_evidence_or_input(self):
  before=deepcopy(self.observations);normalized,key=self.run_review()
  self.assertEqual([o['relationship'] for o in normalized],['Observed Project']*3+['Different Project'])
  self.assertEqual(self.observations,before)
  for old,new in zip(before,normalized):self.assertEqual({k:v for k,v in old.items() if k!='relationship'},{k:v for k,v in new.items() if k!='relationship'})
  aliases=load_aliases(self.store,'personal','root','Approved area',self.review)
  self.assertEqual(apply_aliases([self.observations[1]],aliases)[0]['relationship'],'Observed Project')
  self.store.record_section_observations.assert_not_called()
 def test_same_evidence_is_cached_and_scoped_to_review_root_and_body(self):
  first=self.run_review();self.assertEqual(first,self.run_review());self.assertEqual(self.inference.run.call_count,1)
  self.run_review('another-root');self.assertEqual(self.inference.run.call_count,2)
  self.review='review-b';self.run_review();self.assertEqual(self.inference.run.call_count,3)
  self.rows[0]['body']+=' Changed evidence';self.run_review();self.assertEqual(self.inference.run.call_count,4)
 def test_ambiguous_source_label_does_not_become_a_reusable_alias(self):
  self.observations[1]['relationship']='Observed Project';self.reply['mappings'][1]['relationship']='Different Project'
  self.run_review();aliases=load_aliases(self.store,'personal','root','Approved area',self.review)
  self.assertNotIn('observed project',aliases)
 def test_incomplete_mapping_or_invented_relationship_is_rejected(self):
  self.reply['mappings'].pop()
  with self.assertRaises(FitPending):self.run_review()
  self.assertFalse(load_aliases(self.store,'personal','root','Approved area',self.review))
 def test_missing_relationship_cannot_be_fabricated(self):
  self.observations[0]['relationship']=None
  with self.assertRaises(FitPending):self.run_review()
 def test_no_free_eligible_model_preserves_evidence(self):
  self.inference.options.return_value=[];before=deepcopy(self.observations)
  with self.assertRaises(FitPending):self.run_review()
  self.assertEqual(before,self.observations);self.inference.run.assert_not_called()

 def test_broad_collection_records_canonical_names_only_after_grounded_chunk_reads(self):
  from email_agent.application.section_structure import SectionStructureReview,OBSERVE_SYSTEM
  from email_agent.application.semantic_mail import public_summary
  from email_agent.application.evidence_references import spans
  from email_agent.application.section_relationships import SYSTEM as LABEL_SYSTEM
  rows=self.rows+[dict(self.rows[0],message_id='4',body='Current synthetic evidence 4'),dict(self.rows[0],message_id='5',body='Current synthetic evidence 5')]
  self.work.semantic_fit_qualified.return_value=True
  def response(account,key,ids,system,data,schema,*args,**kwargs):
   if system==LABEL_SYSTEM:
    value=dict(mappings=[dict(id=o['id'],relationship='Observed Project') for o in data['observations']])
   else:
    self.assertEqual(system,OBSERVE_SYSTEM);obs=[]
    for i,id in enumerate(ids):
     row=next(r for r in rows if r['message_id']==id);alias='m'+str(i);summary=public_summary(row,alias,'full')
     source,text=next((id,text) for id,f,text in spans(summary) if f=='excerpt' and text.strip())
     obs.append(dict(id=alias,relationship='Observed Project tasks' if int(id)<3 else 'Observed Project',current_action='Action '+str(id),assertion=text.strip(),evidence=source))
    value=dict(observations=obs)
   return InferenceResult(json.dumps(value),'fixture','model',{},.01),self.model
  self.inference.run.side_effect=response
  data=dict(messages=[],selected_members=['m'+str(i) for i in range(6)],root_id='root',root_boundary='Approved area')
  facts=SectionStructureReview(self.work,self.store,self.inference).observe('personal',data,rows,60)
  self.assertEqual(facts['relationships'],[dict(label='Observed Project',members=['m'+str(i) for i in range(6)])])
  stored=self.store.record_section_observations.call_args.args[4]
  self.assertEqual(len(stored),6);self.assertTrue(all(o['relationship']=='Observed Project' for o in stored))
  self.assertEqual(stored[4]['evidence'].split(':')[0],'m4')
