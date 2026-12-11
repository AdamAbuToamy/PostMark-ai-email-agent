import json,unittest
from copy import deepcopy
from email_agent.application.tag_wire_ids import encode,expand_response
from email_agent.application.tag_analysis import request,validate
import test_tag_analysis as fixture

class WireIdentityTests(unittest.TestCase):
 def setUp(self):
  case=fixture.AnalysisTests();case.setUp();self.case=case
 def test_short_ids_round_trip_every_id_field_without_touching_text(self):
  context=dict(roots=[dict(id='root-long-identity')],tags=[dict(id='tag-long-identity',root_id='root-long-identity')])
  data=dict(roots=[dict(id='root-long-identity',name='root-long-identity')],tags=[],messages=[dict(id='m0',excerpt='tag-long-identity',current_body_source_ids=['m0:excerpt:0'])])
  before=deepcopy(data);wire,schema=encode(data,dict(enum=['root-long-identity',None]),context)
  self.assertEqual(wire['roots'][0]['id'],'r0');self.assertEqual(schema['enum'],['r0',None])
  self.assertEqual(wire['roots'][0]['name'],'root-long-identity');self.assertEqual(wire['messages'],before['messages']);self.assertEqual(data,before)
  response=dict(analyses=[dict(id='m0',root_id='r0',tags=[dict(id='t0_0',label='t0')])],root_checks=[dict(root_id='r0',reanalyse_purpose_ids=['t0_0'])],root_merges=[dict(root_ids=['r0'])],icon_choices=[dict(concept_id='t0_0')])
  expanded=json.loads(expand_response(json.dumps(response),context))
  self.assertEqual(expanded['analyses'][0]['tags'][0],dict(id='tag-long-identity',label='t0'))
  self.assertEqual(expanded['icon_choices'][0]['concept_id'],'tag-long-identity');self.assertEqual(expanded['root_checks'][0]['reanalyse_purpose_ids'],['tag-long-identity'])
 def test_wire_reply_is_validated_against_original_message_ownership(self):
  case=self.case;value=deepcopy(case.value);value['analyses'][0]['root_id']='r0'
  expanded=expand_response(json.dumps(value),case.context)
  self.assertEqual(validate(expanded,case.rows,case.summaries,case.context)[0].root_id,'r')
  value['analyses'][0]['evidence']=[dict(source_id='m1:excerpt:0')]
  with self.assertRaisesRegex(ValueError,'this current message'):validate(expand_response(json.dumps(value),case.context),case.rows,case.summaries,case.context)
 def test_unknown_alias_is_never_guessed(self):
  case=self.case;value=deepcopy(case.value);value['analyses'][0]['root_id']='r999'
  with self.assertRaises(ValueError):validate(expand_response(json.dumps(value),case.context),case.rows,case.summaries,case.context)
 def test_packed_catalog_preserves_full_definitions_with_a_smaller_wire(self):
  case=self.case;case.context['tags']=[dict(id='tag_very_long_identity_'+str(i)*20,root_id='r',kind='purpose',name='Meaning '+str(i),scope='Full independent semantic definition '+str(i)) for i in range(50)]
  _,wire,_=request('personal',case.rows,case.context)
  self.assertTrue(all(row[0].startswith('t') for group in wire['tag_groups'] for row in group['tags']))
  self.assertEqual([row[-1] for group in wire['tag_groups'] for row in group['tags']],[r['scope'] for r in case.context['tags']])
 def test_grouped_catalog_keeps_each_tag_under_its_explicit_owner_without_losing_meanings(self):
  case=self.case;case.context['roots'].append(dict(id='second-long-root',name='Separate synthetic area',scope='An independent scope',state='published'))
  case.context['tags']=[dict(id='tag-'+str(i),root_id='r' if i%2 else 'second-long-root',kind='purpose',name='Meaning '+str(i),scope='Complete definition '+str(i)) for i in range(40)]
  original=deepcopy(case.context)
  _,wire,_=request('personal',case.rows,case.context)
  from email_agent.application.tag_wire_ids import identifiers
  inverse={v:k for k,v in identifiers(case.context).items()}
  decoded=[]
  for group in wire['tag_groups']:
   for row in group['tags']:
    tag=dict(zip(wire['tag_columns'],row));tag['id']=inverse[tag['id']];tag['root_id']=inverse[group['root_id']];decoded.append(tag)
  self.assertEqual(sorted(decoded,key=lambda t:t['id']),sorted(original['tags'],key=lambda t:t['id']))
  self.assertEqual(case.context,original);self.assertNotIn('tag_root_ids',wire)
 def test_tag_alias_owner_matches_its_root_and_old_unowned_alias_is_not_guessed(self):
  from email_agent.application.tag_wire_ids import identifiers
  context=dict(roots=[dict(id='root-a'),dict(id='root-b')],tags=[dict(id='tag-a',root_id='root-a'),dict(id='tag-b',root_id='root-b')])
  self.assertEqual(identifiers(context),{'root-a':'r0','root-b':'r1','tag-a':'t0_0','tag-b':'t1_1'})
  old=json.loads(expand_response(json.dumps(dict(tags=[dict(id='t0')])),context))
  self.assertEqual(old['tags'][0]['id'],'t0')

 def test_uniform_tag_object_has_exact_aliases_and_owned_evidence_without_nested_unions(self):
  case=self.case;case.context['tags']=[dict(id='owned-tag',root_id='r',kind='purpose',name='Current decision',scope='A supported current request')]
  _,wire,schema=request('personal',case.rows[:1],case.context)
  tag=schema['properties']['analyses']['items']['properties']['tags']['items']
  self.assertNotIn('anyOf',tag)
  self.assertEqual(tag['properties']['id']['enum'],[None,'t0_0'])
  self.assertEqual(tag['properties']['kind']['enum'],['relationship','purpose','context'])
  self.assertEqual(tag['properties']['primary']['type'],'boolean')
  self.assertEqual(tag['properties']['label']['type'],['string','null'])
  self.assertEqual(tag['properties']['definition']['type'],['string','null'])
  self.assertEqual(tag['properties']['evidence']['items']['properties']['source_id']['enum'],wire['messages'][0]['current_body_source_ids'])
  self.assertEqual(wire['identity_encoding'],'request-local-root-tags-2')
 def test_uniform_wire_still_rejects_wrong_entity_behind_reused_id(self):
  case=self.case;case.context['tags']=[dict(id='other-entity',root_id='r',kind='relationship',name='Different project',scope='A separate actual project')]
  value=deepcopy(case.value);value['analyses'][0]['tags'][0].update(id='other-entity',label=None,definition=None)
  with self.assertRaisesRegex(ValueError,'independently resolved entity'):validate(json.dumps(value),case.rows,case.summaries,case.context)

class CatalogIdentityTests(unittest.TestCase):
 def test_reserved_and_rejected_root_lists_use_the_same_request_local_namespace(self):
  from email_agent.application.tag_wire_ids import encode,expand_response
  context={'roots':[{'id':'root-a'},{'id':'root-b'}],'tags':[]}
  data,schema=encode({'reserved_root_ids':['root-a'],'rejected_root_merges':[['root-a','root-b']]},{},context)
  self.assertEqual(data['reserved_root_ids'],['r0']);self.assertEqual(data['rejected_root_merges'],[['r0','r1']])
  restored=json.loads(expand_response(json.dumps({'reserved_root_ids':['r0'],'root_ids':['r1']}),context))
  self.assertEqual(restored['root_ids'],['root-b'])
