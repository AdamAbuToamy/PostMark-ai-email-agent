"""Novel scope is required; transport success never grants taxonomy authority."""
import json,unittest
from dataclasses import replace
import test_connected_qualification as fixture
from email_agent.application.provider_qualification import request_data,evaluate_batch
from email_agent.application.hybrid_ai import InferenceResult,ClassificationQualityGate
class ScopedTaxonomyTests(unittest.TestCase):
 setUp=fixture.QualificationTests.setUp
 seed=fixture.QualificationTests.seed
 add=fixture.QualificationTests.add
 setup_engine=fixture.QualificationTests.setup_engine
 def test_same_gold_cluster_requires_reusable_scope_not_only_a_category_name(self):
  self.setup_engine();cases=[c for c in fixture.CASES if c['language']=='en' and c.get('cluster')]
  rows,summaries,data,schema,_=request_data(cases)
  response=self.adapter.analyze(self.cap,'',data,schema)
  self.assertTrue(evaluate_batch(cases,response)['taxonomy'])
  value=json.loads(response.text)
  for f in value['frames']:f['attributes']=[a for a in f['attributes'] if a['key']!='category_scope']
  self.assertFalse(evaluate_batch(cases,InferenceResult(json.dumps(value),'groq',self.cap.model,{},.01))['taxonomy'])
 def test_missing_task_quality_cannot_claim_taxonomy_authority(self):
  self.setup_engine();cases=[c for c in fixture.CASES if c['language']=='en' and c.get('cluster')]
  rows,summaries,data,schema,_=request_data(cases);response=self.adapter.analyze(self.cap,'',data,schema)
  cap=replace(self.cap,validated=True,structured=True,quality={'en':1})
  frames,changes,_=ClassificationQualityGate().accept(response.text,summaries,rows,data['catalog'],cap)
  self.assertTrue(frames);self.assertEqual(changes,[]);self.assertTrue(all(not f['taxonomy_quality_verified'] for f in frames.values()))
 def test_explicit_change_scope_is_normalized_without_inventing_evidence(self):
  self.setup_engine();cases=[c for c in fixture.CASES if c['language']=='en' and c.get('cluster')]
  rows,summaries,data,schema,_=request_data(cases)
  self.assertIn('category_scope',schema['properties']['changes']['items']['required'])
  response=self.adapter.analyze(self.cap,'',data,schema);value=json.loads(response.text)
  scope=next(a['value'] for a in value['frames'][0]['attributes'] if a['key']=='category_scope')
  for f in value['frames']:f['attributes']=[a for a in f['attributes'] if a['key'] not in ('category_name','category_scope')]
  value['changes'][0]['category_scope']=scope
  from email_agent.application.semantic_mail import validate_batch,local_frame
  _,changes,issues=validate_batch(json.dumps(value),summaries,{id:local_frame(row) for id,row in rows.items()},[c['id'] for c in data['catalog']])
  self.assertFalse(issues)
  self.assertEqual(changes[0]['category_scope'],scope)
  self.assertTrue(evaluate_batch(cases,InferenceResult(json.dumps(value),'groq',self.cap.model,{},.01))['taxonomy'])
  value['changes'][0]['category_scope']=None
  self.assertFalse(evaluate_batch(cases,InferenceResult(json.dumps(value),'groq',self.cap.model,{},.01))['taxonomy'])
 def test_conflicting_scope_does_not_repair_or_overwrite_model_claims(self):
  self.setup_engine();cases=[c for c in fixture.CASES if c['language']=='en' and c.get('cluster')]
  rows,summaries,data,schema,_=request_data(cases);response=self.adapter.analyze(self.cap,'',data,schema);value=json.loads(response.text)
  value['changes'][0]['category_scope']='A conflicting different purpose'
  result=evaluate_batch(cases,InferenceResult(json.dumps(value),'groq',self.cap.model,{},.01))
  self.assertFalse(result['taxonomy']);self.assertIn('conflicting_category_scope',result['issues'])
 def test_json_object_provider_scope_is_description_not_a_short_label(self):
  self.setup_engine();cases=[c for c in fixture.CASES if c['language']=='en' and c.get('cluster')]
  rows,summaries,data,schema,_=request_data(cases);value=json.loads(self.adapter.analyze(self.cap,'',data,schema).text)
  scope='Environmental field survey reports describing water quality, habitat observations and sampling results across independent sites.'
  for f in value['frames']:
   f['attributes']=[a for a in f['attributes'] if a['key'] not in ('category_name','category_scope')]
   f.update(category_name=None,category_scope=None)
  value['changes'][0]['category_scope']=scope
  from email_agent.application.semantic_mail import validate_batch,local_frame
  _,changes,issues=validate_batch(json.dumps(value),summaries,{id:local_frame(row) for id,row in rows.items()},[c['id'] for c in data['catalog']])
  self.assertFalse(issues)
  self.assertEqual(changes[0]['category_scope'],scope)
  self.assertTrue(evaluate_batch(cases,InferenceResult(json.dumps(value),'groq',self.cap.model,{},.01))['taxonomy'])
  value['frames'][0]['untrusted_extra']='must not be discarded'
  self.assertFalse(evaluate_batch(cases,InferenceResult(json.dumps(value),'groq',self.cap.model,{},.01))['taxonomy'])
