import json,unittest
from copy import deepcopy
from email_agent.application.tag_analysis import request,validate

class AnalysisTests(unittest.TestCase):
 def setUp(self):
  self.rows=[dict(account_id='personal',message_id=str(i),subject='Fixture',sender='fixture',body='Project Beacon requests a decision now. The current document is ready for review.',headers={},decision={},content_complete=True) for i in range(3)]
  self.context=dict(roots=[dict(id='r',name='Collaboration',scope='Shared recurring work',state='published')],tags=[])
  self.summaries,_,_=request('personal',self.rows,self.context)
  self.e=lambda i:[dict(source_id=f'm{i}:excerpt:0')]
  self.value=dict(analyses=[dict(relationship_name='Project Beacon',id=f'm{i}',root_id='r',new_root=None,rename_root=None,intent='Request for a project decision',confidence=.8,uncertain=False,evidence=self.e(i),tags=[dict(id=None,kind='relationship',label='Project Beacon',definition='Recurring collaboration on the named project',primary=True,evidence=self.e(i)),dict(id=None,kind='purpose',label='Decision requested',definition='A current request for a decision',primary=True,evidence=self.e(i))]) for i in range(3)])
 def check(self,value=None):return validate(json.dumps(value or self.value),self.rows,self.summaries,self.context)
 def test_one_analysis_carries_root_and_tags_for_each_current_message(self):
  result=self.check();self.assertEqual(len(result),3);self.assertEqual(result[0].confidence,.8)
  self.assertEqual(result[0].tags[0]['kind'],'relationship')
 def test_forged_quote_history_reference_and_cross_message_reference_are_rejected(self):
  for evidence in [dict(source_id='m0:excerpt:0',quote='An invented commitment'),dict(source_id='m0:history_context:0',quote='Project Beacon'),dict(source_id='m1:excerpt:0',quote='Project Beacon')]:
   value=deepcopy(self.value);value['analyses'][0]['tags'][0]['evidence']=[evidence]
   with self.assertRaises(ValueError):self.check(value)
 def test_missing_message_duplicate_result_and_unknown_root_fail_without_partial_acceptance(self):
  for value in [dict(analyses=self.value['analyses'][:2]),dict(analyses=[self.value['analyses'][0]]*3)]:
   with self.assertRaises(ValueError):self.check(value)
  value=deepcopy(self.value);value['analyses'][0]['root_id']='foreign'
  with self.assertRaises(ValueError):self.check(value)
 def test_existing_tag_identity_cannot_be_borrowed_from_another_root(self):
  self.context['tags']=[dict(id='t',root_id='another',kind='relationship',name='Project Beacon',scope='Another matter')]
  value=deepcopy(self.value);value['analyses'][0]['tags'][0].update(id='t',label=None,definition=None)
  with self.assertRaises(ValueError):self.check(value)
 def test_same_supported_meaning_can_be_proposed_in_a_different_root_without_borrowing_identity(self):
  self.context['tags']=[dict(id='foreign-tag',root_id='another',kind='relationship',name='Project Beacon',scope='Recurring collaboration on the named project')]
  before=deepcopy(self.context)
  result=self.check()
  self.assertIsNone(result[0].tags[0]['id']);self.assertEqual(self.context,before)
 def test_cross_root_retry_guidance_is_bound_only_to_the_failed_message(self):
  self.rows[0]['previous_validation_issue']=dict(code='tag_root_mismatch',failed_attempts=2)
  before=deepcopy(self.rows)
  _,data,_=request('personal',self.rows,self.context)
  self.assertIn('correction',data['messages'][0]['previous_validation_issue'])
  self.assertTrue(all('previous_validation_issue' not in m for m in data['messages'][1:]))
  self.assertEqual(self.rows,before)
 def test_named_entity_without_its_primary_tag_is_rejected_with_actionable_feedback_only_for_that_message(self):
  from email_agent.application.tag_analysis import validate_members
  value=deepcopy(self.value);value['analyses'][0]['tags']=value['analyses'][0]['tags'][1:]
  accepted,rejected=validate_members(json.dumps(value),self.rows,self.summaries,self.context)
  self.assertEqual(len(accepted),2);self.assertEqual(rejected[0]['code'],'missing_primary_relationship')
  self.rows[0]['previous_validation_issue']=dict(code=rejected[0]['code'],failed_attempts=1)
  _,data,_=request('personal',self.rows,self.context)
  self.assertIn('correction',data['messages'][0]['previous_validation_issue'])
  self.assertNotIn('previous_validation_issue',data['messages'][1])
 def test_primary_entity_name_is_compiled_once_and_wrong_id_remains_only_a_hint(self):
  self.context['tags']=[dict(id='other-project',root_id='r',kind='relationship',name='Other actual project',scope='Another actual entity')]
  value=deepcopy(self.value);tag=value['analyses'][0]['tags'][0];tag.update(id='other-project',label=None)
  result=self.check(value)[0]
  self.assertEqual(result.relationship_name,'Project Beacon');self.assertEqual(result.tags[0]['label'],'Project Beacon');self.assertIsNone(result.tags[0]['id'])
  self.assertEqual(result.reference_repairs[0]['provided_id'],'other-project');self.assertEqual(self.context['tags'][0]['name'],'Other actual project')
 def test_primary_name_without_independent_definition_cannot_repair_a_wrong_id(self):
  self.context['tags']=[dict(id='other-project',root_id='r',kind='relationship',name='Other actual project',scope='Another actual entity')]
  value=deepcopy(self.value);value['analyses'][0]['tags'][0].update(id='other-project',label=None,definition=None)
  with self.assertRaises(ValueError):self.check(value)
 def test_uncertainty_never_carries_assignment_authority(self):
  value=deepcopy(self.value);value['analyses'][0]['uncertain']=True
  with self.assertRaises(ValueError):self.check(value)
  value['analyses'][0].update(root_id=None,new_root=None,rename_root=None,tags=[],relationship_name=None)
  self.assertTrue(self.check(value)[0].uncertain)
 def test_prompt_has_no_application_taxonomy_examples_or_historical_alias_evidence(self):
  from email_agent.application.tag_analysis import SYSTEM
  for text in ['AliExpress','Shipped','Orders','Education']:self.assertNotIn(text,SYSTEM)
  _,data,_=request('personal',self.rows,self.context)
  self.assertEqual(len(data['messages']),3)
  self.assertNotIn('previous_internal_candidates',data)

 def test_a_clear_message_cannot_omit_its_primary_purpose(self):
  value=deepcopy(self.value);value['analyses'][0]['tags']=value['analyses'][0]['tags'][:1]
  with self.assertRaises(ValueError):self.check(value)
 def test_duplicate_tag_meanings_are_rejected_before_persistence(self):
  value=deepcopy(self.value);extra=deepcopy(value['analyses'][0]['tags'][0]);extra['primary']=False
  value['analyses'][0]['tags'].append(extra)
  with self.assertRaises(ValueError):self.check(value)

 def test_references_resolve_to_original_text_without_model_copying_or_translating(self):
  result=self.check()
  self.assertEqual(result[0].evidence[0]['quote'],self.rows[0]['body'])
  self.assertEqual(result[0].tags[0]['evidence'][0]['quote'],self.rows[0]['body'])
 def test_bare_cross_message_or_history_handles_have_no_assignment_authority(self):
  for source in ['m1:excerpt:0','m0:history_context:0','m0:subject:0','m0:excerpt:9999']:
   value=deepcopy(self.value);value['analyses'][0]['evidence']=[dict(source_id=source)]
   with self.assertRaises(ValueError):self.check(value)

 def test_extra_current_body_references_are_valid_but_every_reference_is_checked(self):
  from email_agent.application.evidence_references import spans
  self.rows[0]['body']='\n\n'.join(('Current project evidence sentence '+str(i)+'. ')*5 for i in range(12))
  self.summaries,_,_=request('personal',self.rows,self.context)
  references=[dict(source_id=id) for id,field,text in spans(self.summaries[0]) if field=='excerpt' and text.strip()]
  self.assertGreater(len(references),3)
  self.value['analyses'][0]['evidence']=references
  result=self.check()
  self.assertEqual(len(result[0].evidence),len(references))
  self.value['analyses'][0]['evidence'].append(dict(source_id='m1:excerpt:0'))
  with self.assertRaisesRegex(ValueError,'this current message'):self.check()
 def test_evidence_lists_remain_bounded(self):
  from email_agent.application.tag_analysis import MAX_EVIDENCE_REFERENCES
  self.value['analyses'][0]['evidence']=self.e(0)*(MAX_EVIDENCE_REFERENCES+1)
  with self.assertRaises(ValueError):self.check()

 def test_existing_tag_can_echo_only_its_exact_canonical_metadata(self):
  tag=self.value['analyses'][0]['tags'][0]
  self.context['tags']=[dict(id='t',root_id='r',kind=tag['kind'],name=tag['label'],scope=tag['definition'])]
  for analysis in self.value['analyses']:analysis['tags'][0]['id']='t'
  self.assertEqual(self.check()[0].tags[0]['id'],'t')
  tag['definition']='A changed and unrelated scope'
  with self.assertRaisesRegex(ValueError,'cannot be changed'):self.check()

 def test_scope_review_schema_targets_only_the_roots_due_for_review(self):
  from email_agent.application.tag_analysis import root_review_properties
  context=dict(roots=[dict(id='already-reviewed',support=5,review_required=False,members=[]),dict(id='pending-root',support=3,review_required=True,members=[dict(message_id='proof')])])
  schema=root_review_properties(context)
  self.assertEqual(schema['root_checks']['items']['properties']['root_id']['enum'],['pending-root'])
  self.assertEqual(schema['root_checks']['minItems'],1)
  self.assertEqual(schema['root_checks']['maxItems'],1)
  context['roots'][1]['review_required']=False
  self.assertEqual(root_review_properties(context)['root_checks']['maxItems'],0)

 def test_batch_retains_independently_verified_peer_without_accepting_bad_evidence(self):
  from email_agent.application.tag_analysis import validate_members
  self.value['analyses'][1]['evidence']=[dict(source_id='m0:excerpt:0')]
  accepted,rejected=validate_members(json.dumps(self.value),self.rows,self.summaries,self.context)
  self.assertEqual([a.message_id for a in accepted],['0','2'])
  self.assertEqual([i['message_id'] for i in rejected],['1'])
  self.assertEqual(rejected[0]['code'],'invalid_source_reference')
 def test_partial_validation_never_guesses_missing_or_duplicate_message_identity(self):
  from email_agent.application.tag_analysis import validate_members
  for values in [self.value['analyses'][:2],[self.value['analyses'][0]]*3]:
   with self.assertRaises(ValueError):validate_members(json.dumps(dict(analyses=values)),self.rows,self.summaries,self.context)
 def test_message_schema_and_prompt_use_exact_owned_current_body_handles(self):
  _,data,schema=request('personal',self.rows,self.context)
  for i,(message,branch) in enumerate(zip(data['messages'],schema['properties']['analyses']['items']['anyOf'])):
   self.assertEqual(branch['properties']['id']['enum'],[f'm{i}'])
   refs=branch['properties']['evidence']['items']['properties']['source_id']['enum']
   self.assertEqual(refs,message['current_body_source_ids'])
   self.assertTrue(all(ref.startswith(f'm{i}:excerpt:') for ref in refs))

 def test_icon_metadata_is_independent_of_message_classification_validation(self):
  self.value['icon_choices']=[dict(concept_id='r',icon_key='book-open')]
  self.assertEqual(len(self.check()),3)

 def test_wire_catalog_omits_storage_metadata_without_removing_definitions_or_local_guards(self):
  self.context['roots'][0].update(category_id='local-category',icon_key=None,review_required=True,members=[dict(message_id='proof',intent='Current project decision',input_fingerprint='local-lock-fingerprint')])
  _,data,_=request('personal',self.rows,self.context)
  self.assertEqual(data['roots'][0]['id'],'r0')
  self.assertEqual(data['roots'][0]['scope'],self.context['roots'][0]['scope'])
  self.assertEqual(data['roots'][0]['members'][0]['intent'],'Current project decision')
  self.assertNotIn('category_id',data['roots'][0])
  self.assertNotIn('input_fingerprint',data['roots'][0]['members'][0])
  self.assertEqual(self.context['roots'][0]['members'][0]['input_fingerprint'],'local-lock-fingerprint')

 def test_existing_relationship_id_must_match_independently_resolved_entity(self):
  self.context['tags']=[dict(id='other-project',root_id='r',kind='relationship',name='Project Meridian',scope='A separate actual collaboration')]
  value=deepcopy(self.value);value['analyses'][0]['tags'][0].update(id='other-project',label=None,definition=None)
  with self.assertRaisesRegex(ValueError,'independently resolved entity'):self.check(value)
 def test_correct_existing_relationship_identity_is_reused_without_new_section(self):
  self.context['tags']=[dict(id='same-project',root_id='r',kind='relationship',name='Project Beacon',scope='The same actual collaboration')]
  value=deepcopy(self.value)
  for item in value['analyses']:item['tags'][0].update(id='same-project',label=None,definition=None)
  result=self.check(value);self.assertEqual(result[0].relationship_name,'Project Beacon');self.assertEqual(result[0].tags[0]['id'],'same-project')
 def test_relationship_identity_contract_does_not_hardcode_entities(self):
  _,data,schema=request('personal',self.rows,self.context)
  self.assertTrue(all('relationship_name' in branch['required'] for branch in schema['properties']['analyses']['items']['anyOf']))
  from email_agent.application.tag_analysis import SYSTEM
  for fixed in ('SAP','Qualcomm','NVIDIA','AliExpress'):self.assertNotIn(fixed,SYSTEM)

 def test_large_tag_catalog_packs_losslessly_without_dropping_definitions(self):
  context=deepcopy(self.context)
  context['tags']=[dict(id='tag-'+str(i),root_id='r',kind='relationship' if i%2 else 'purpose',name='Synthetic meaning '+str(i),scope='Complete specific definition for independently distinguishable meaning '+str(i)) for i in range(40)]
  before=deepcopy(context)
  _,data,_=request('personal',self.rows,context)
  self.assertIn('tag_columns',data)
  decoded=[dict(zip(data['tag_columns'],row),root_id=group['root_id']) for group in data['tag_groups'] for row in group['tags']]
  from email_agent.application.tag_wire_ids import identifiers
  inverse={v:k for k,v in identifiers(context).items()}
  for tag in decoded:
   tag['id']=inverse[tag['id']];tag['root_id']=inverse[tag['root_id']]
  self.assertEqual(decoded,context['tags']);self.assertEqual(context,before)
  self.assertEqual(len(data['messages']),len(self.rows))
 def test_unknown_catalog_metadata_is_preserved_instead_of_silently_packed_away(self):
  context=deepcopy(self.context)
  context['tags']=[dict(id='tag-'+str(i),root_id='r',kind='purpose',name='Meaning '+str(i),scope='Full definition',additional_context='Preserve this evidence') for i in range(20)]
  _,data,_=request('personal',self.rows,context)
  from email_agent.application.tag_wire_ids import expand_response
  expanded=json.loads(expand_response(json.dumps(data),context))
  self.assertEqual(expanded['tags'],context['tags']);self.assertNotIn('tag_columns',data)

 def test_complete_new_meaning_discards_wrong_id_without_rewriting_that_concept(self):
  context=deepcopy(self.context);context['tags']=[dict(id='wrong-id',root_id='r',kind='relationship',name='Project Meridian',scope='A different actual project')]
  value=deepcopy(self.value['analyses'][0]);value['tags'][0]['id']='wrong-id'
  result=validate(json.dumps(dict(analyses=[value])),self.rows[:1],self.summaries[:1],context)[0]
  self.assertEqual(result.tags[0]['label'],'Project Beacon');self.assertIsNone(result.tags[0]['id'])
  self.assertEqual(result.relationship_name,'Project Beacon');self.assertEqual(context['tags'][0]['name'],'Project Meridian')
  self.assertEqual(result.reference_repairs[0]['provided_id'],'wrong-id')
 def test_partial_metadata_cannot_create_a_meaning_from_a_wrong_reference(self):
  context=deepcopy(self.context);context['tags']=[dict(id='wrong-id',root_id='r',kind='relationship',name='Project Meridian',scope='A different actual project')]
  value=deepcopy(self.value['analyses'][0]);value['tags'][0].update(id='wrong-id',definition=None)
  with self.assertRaises(ValueError):validate(json.dumps(dict(analyses=[value])),self.rows[:1],self.summaries[:1],context)
 def test_exact_foreign_definition_does_not_authorize_borrowing_its_identity(self):
  original=self.value['analyses'][0]['tags'][0]
  context=deepcopy(self.context);context['tags']=[dict(id='foreign-id',root_id='other-root',kind='relationship',name=original['label'],scope=original['definition'])]
  value=deepcopy(self.value['analyses'][0]);value['tags'][0]['id']='foreign-id'
  with self.assertRaises(ValueError):validate(json.dumps(dict(analyses=[value])),self.rows[:1],self.summaries[:1],context)
 def test_same_name_changed_definition_is_still_rejected(self):
  original=self.value['analyses'][0]['tags'][0]
  context=deepcopy(self.context);context['tags']=[dict(id='existing',root_id='r',kind='relationship',name=original['label'],scope='The preserved actual scope')]
  value=deepcopy(self.value['analyses'][0]);value['tags'][0]['id']='existing'
  with self.assertRaisesRegex(ValueError,'definition cannot be changed'):validate(json.dumps(dict(analyses=[value])),self.rows[:1],self.summaries[:1],context)

 def test_reference_repair_still_requires_evidence_owned_by_the_current_message(self):
  context=deepcopy(self.context);context['tags']=[dict(id='wrong-id',root_id='r',kind='relationship',name='Project Meridian',scope='A different actual project')]
  value=deepcopy(self.value['analyses'][0]);value['tags'][0].update(id='wrong-id',evidence=self.e(1))
  with self.assertRaisesRegex(ValueError,'this current message'):validate(json.dumps(dict(analyses=[value])),self.rows[:1],self.summaries[:1],context)
 def test_unknown_optional_reference_uses_only_its_complete_local_model_meaning(self):
  value=deepcopy(self.value['analyses'][0])
  value['tags'].append(dict(id='invented-id',kind='context',label='Decision document',definition='The current document under discussion',primary=False,evidence=self.e(0)))
  result=validate(json.dumps(dict(analyses=[value])),self.rows[:1],self.summaries[:1],self.context)[0]
  self.assertIsNone(result.tags[-1]['id']);self.assertEqual(result.tags[-1]['label'],'Decision document')

class RetryFeedbackTests(unittest.TestCase):
 def test_rejected_reading_exposes_a_correctable_issue_without_weakening_validation(self):
  from email_agent.application.tag_analysis import validate_members
  case=AnalysisTests();case.setUp()
  bad_text=deepcopy(case.value['analyses'][0]);bad_text['intent']='Two\nlines'
  missing=deepcopy(case.value['analyses'][0]);missing['tags']=[t for t in missing['tags'] if t['kind']!='purpose']
  changed=deepcopy(case.value['analyses'][0]);changed['tags'][0]['id']='existing'
  context=deepcopy(case.context);context['tags']=[dict(id='existing',root_id='r',kind='relationship',name='Project Beacon',scope='The original recorded definition')]
  for value,ctx,code in [(bad_text,case.context,'invalid_text_field'),(missing,case.context,'missing_primary_purpose'),(changed,context,'existing_tag_definition_changed')]:
   with self.subTest(code=code):
    accepted,rejected=validate_members(json.dumps(dict(analyses=[value])),case.rows[:1],case.summaries[:1],ctx)
    self.assertEqual(accepted,[]);self.assertEqual(rejected[0]['code'],code)


class ClassificationContextSizeTests(unittest.TestCase):
 def test_ordinary_reading_preserves_scopes_without_unrelated_historical_examples(self):
  case=AnalysisTests();case.setUp()
  context=deepcopy(case.context)
  context['roots'][0].update(support=10,members=[dict(message_id='old',intent='x'*20000)],review_required=False)
  _,data,schema=request('personal',case.rows[:1],context)
  self.assertNotIn('members',data['roots'][0])
  self.assertEqual(data['roots'][0]['scope'],context['roots'][0]['scope'])
  self.assertEqual(context['roots'][0]['members'][0]['intent'],'x'*20000)
  self.assertEqual(schema['properties']['root_merges']['maxItems'],0)
