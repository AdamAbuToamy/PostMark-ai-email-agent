"""The replacement primary path: explicit model choice, provisional domain, review."""
import json,time,unittest
from unittest.mock import Mock
from email_agent.application.hybrid_ai import ModelCapability,InferenceResult
from email_agent.application.hybrid_organizer import HybridOrganizer
from email_agent.application.direct_review import VERSION,expand
from email_agent.infrastructure.database.control_center_store import SQLiteControlCenterStore
from email_agent.infrastructure.database.continuous_store import ContinuousStore
import test_fresh_organization as fixture

class DirectReviewTests(unittest.TestCase):
 def setUp(self):
  self.base=fixture.FreshInboxTests();self.base.setUp();self.addCleanup(self.base.doCleanups);self.base.start()
  self.work=self.base.hybrid;self.store=self.base.store;self.engine=self.base.engine
  self.cap=ModelCapability('mistral','direct-fixture',64000,structured=True,free=True,validated=True,quality={'en':1},workflow_quality={'en':0},task_quality={'en':{'document':0,'section_proposal':0}},fingerprint='direct-fixture')
  self.work.register(self.cap,time.time()+86400);self.work.configure('mistral',True);self.work.record_model_check('personal',self.cap,{'passed':True},'fixture');self.work.grant('personal','mistral',[self.cap.model],30,900000,100000,50,'Synthetic local test')
  self.domain='shopping';self.section=None;self.provider=Mock();self.choice=(None,'Orders','Purchases and their delivery correspondence',False)
  def answer(model,system,data,schema,**kwargs):
   category,name,scope,review=self.choice
   alternatives=[c['name'] for c in data['catalog']]+[c['name'] for c in data.get('pending_categories',[])]
   compared=name if name in alternatives else next(iter(alternatives),None)
   relation='equivalent' if compared==name else 'unrelated'
   value=dict(frames=[dict(compared_category=compared,category_relation=relation,category_reason='Synthetic evidence supports this broad purpose and excludes the nearest existing scope',id='m0',category_id=category,category_name=name,category_scope=scope,needs_review=review,category_domain=None if review else self.domain,section_name=self.section,primary_intent='Order shipment' if not review else 'Purpose ambiguous between supplied alternatives',confidence=.99 if not review else .55,evidence=[dict(source_id='m0:excerpt:0')])],changes=[])
   return InferenceResult(json.dumps(value),model.provider,model.model,{},.01)
  self.provider.analyze.side_effect=answer;self.agent=HybridOrganizer(self.work,self.engine,lambda _:self.provider)
 def step(self):return self.agent.step('personal',provider='mistral',preflight=False)
 def test_first_mail_proposes_then_second_joins_and_approval_assigns_both(self):
  self.step();p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  self.assertEqual(p['payload']['name'],'Orders');self.assertEqual(p['payload']['affected'],1)
  self.assertEqual(self.store.catalog('personal')[0]['id'],'other')
  self.step();p=next(saved for saved in self.store.proposals('personal') if saved['id']==p['id'] and saved['status']=='suggested');self.assertEqual(p['payload']['affected'],2)
  result=self.engine.decide('personal',p['id'],p['fingerprint'],True);target=result['category_ids'][0]
  self.assertEqual(result['affected'],2)
  self.choice=(target,'Orders','Purchases and their delivery correspondence',False)
  self.assertEqual(self.step()['status'],'classified');self.assertEqual(self.provider.analyze.call_count,3)
 def test_internal_failure_logs_static_location_without_private_exception_text(self):
  from unittest.mock import patch
  with patch.object(self.agent,'_publish_primary',side_effect=RuntimeError('PRIVATE-MAIL-BODY-FIXTURE')):
   with self.assertLogs('email_agent.application.hybrid_organizer',level='ERROR') as output:self.step()
  text=' '.join(output.output)
  self.assertIn('RuntimeError',text)
  self.assertIn('hybrid_organizer.py',text)
  self.assertNotIn('PRIVATE-MAIL-BODY-FIXTURE',text)

 def test_unknown_policy_cannot_override_an_explicit_no_existing_target(self):
  self.step();p=next(p for p in self.store.proposals('personal') if p['status']=='suggested');target=self.engine.decide('personal',p['id'],p['fingerprint'],True)['category_ids'][0]
  with self.store.connect() as db,db:db.execute("INSERT INTO semantic_policies VALUES('bad','personal',?,? ,1,'bad')",(target,json.dumps({'message_type':'unknown'})))
  self.domain='people';self.choice=(None,'Personal correspondence','Direct conversations with individuals',False);self.step()
  rows=self.store.snapshot('personal');pending=next(r for r in rows if (r.get('semantic') or {}).get('attributes',{}).get('category_name')=='Personal correspondence')
  self.base.classifier.classify(self.base.messages.get('personal',pending['message_id']))
  self.assertEqual(self.store.message_row('personal',pending['message_id'])['decision']['category_id'],'other')
 def test_needs_review_is_exceptional_and_other_unread_mail_is_not_in_review_queue(self):
  self.choice=(None,None,None,True);self.assertEqual(self.step()['status'],'blocked')
  queue=self.base.classifier.assignments.classification_queue('personal');self.assertEqual(len(queue),1)
  progress=SQLiteControlCenterStore(ContinuousStore(self.base.path,self.base.messages)).progress('personal')['review']
  self.assertEqual(progress['needs_review'],1);self.assertEqual(progress['analyzed'],1);self.assertEqual(progress['assigned'],0)
 def test_missing_category_label_is_invalid_rather_than_silently_routed(self):
  raw=dict(frames=[dict(id='m0',category_id=None,category_name=None,category_scope=None,needs_review=False,category_domain='shopping',primary_intent='order',confidence=.99,evidence=[])],changes=[])
  with self.assertRaises(ValueError):expand(json.dumps(raw),[])
 def test_one_growing_proposal_has_paginated_evidence_and_rejects_all_members(self):
  for i in range(8):
   self.base.add(f'extra-{i}','Synthetic order update')
   self.base.messages.record_search_content('personal',f'extra-{i}','Your synthetic order has shipped with tracking provided.',complete=True)
  self.work.reconcile_other('personal')
  for _ in range(12):self.step()
  proposals=[p for p in self.store.proposals('personal') if p['status']=='suggested'];self.assertEqual(len(proposals),1)
  p=proposals[0];self.assertEqual(p['payload']['supporting_count'],12)
  first=self.engine.proposal_evidence('personal',p['id']);self.assertEqual(first['total'],12)
  second=self.engine.proposal_evidence('personal',p['id'],first['next_offset']);ids={m['id'] for m in first['messages']+second['messages']};self.assertEqual(len(ids),12)
  self.engine.decide('personal',p['id'],p['fingerprint'],False)
  for id in ids:
   row=self.store.message_row('personal',id);self.assertFalse(row['semantic']['understood']);self.assertTrue(row['rejected_categories'])
  self.choice=(None,'Purchases and services','Purchase and customer service correspondence',False);self.step()
  self.assertTrue(self.provider.analyze.call_args.args[2]['rejected_categories'])
 def test_approved_group_binds_remaining_saved_members_without_another_inference(self):
  for i in range(8):
   self.base.add(f'additional-{i}','Synthetic order update')
   self.base.messages.record_search_content('personal',f'additional-{i}','Your synthetic order has shipped.',complete=True)
  self.work.reconcile_other('personal')
  for _ in range(12):self.step()
  p=next(p for p in self.store.proposals('personal') if p['status']=='suggested');self.assertEqual(p['payload']['supporting_count'],12)
  self.engine.decide('personal',p['id'],p['fingerprint'],True)
  self.engine.propose_categories('personal')
  self.assertEqual(self.provider.analyze.call_count,12)
  progress=SQLiteControlCenterStore(ContinuousStore(self.base.path,self.base.messages)).progress('personal')['review']
  self.assertEqual(progress['analyzed'],12);self.assertEqual(progress['assigned'],12)
  with self.work.connect() as db:self.assertEqual(db.execute("SELECT count(*) FROM hybrid_tasks WHERE account_id='personal' AND status='awaiting_category_approval'").fetchone()[0],0)
 def test_group_growth_does_not_make_the_same_approval_impossible(self):
  self.step();original=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  self.step();current=next(p for p in self.store.proposals('personal') if p['id']==original['id'])
  self.assertNotEqual(current['fingerprint'],original['fingerprint'])
  result=self.engine.decide('personal',original['id'],original['fingerprint'],True)
  self.assertEqual(result['affected'],2)
 def test_scope_edit_is_not_treated_as_harmless_membership_growth(self):
  self.step();original=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  self.store.revise_proposal('personal',original['id'],original['fingerprint'],'Purchase records','__root__')
  with self.assertRaises(ValueError):self.engine.decide('personal',original['id'],original['fingerprint'],True)

 def test_long_purpose_and_empty_nested_action_normalize_without_losing_evidence(self):
  raw=dict(frames=[dict(compared_category=None,category_relation='unrelated',category_reason='A broad reusable purchase purpose',id='m0',category_id=None,category_name='Orders',category_scope='Purchases and delivery correspondence',needs_review=False,category_domain='shopping',primary_intent='A purchase confirmation explaining the purchased item and its expected delivery arrangements.',confidence=.99,evidence=[dict(source_id='m0:excerpt:0')],changes=[])])
  expanded,choices=expand(json.dumps(raw),[])
  self.assertEqual(json.loads(expanded)['frames'][0]['primary_intent'],raw['frames'][0]['primary_intent'])
  self.assertEqual(choices['m0']['category_name'],'Orders')
 def test_explanation_bound_does_not_discard_an_otherwise_valid_decision(self):
  from email_agent.application.direct_review import request,prior_reason_request_key,SYSTEM,VERSION
  from email_agent.application.semantic_mail import digest
  from copy import deepcopy
  raw=dict(frames=[dict(id='m0',category_id=None,category_name='Research',
    category_scope='Independent research collaboration and administration',needs_review=False,
    category_domain=None,section_name=None,primary_intent='Research collaboration',confidence=.99,evidence=[],
    compared_category=None,category_relation='unrelated',category_reason='Grounded purpose. '*30)],changes=[])
  expanded,choices=expand(json.dumps(raw),[])
  self.assertEqual(choices['m0']['taxonomy_comparison']['category_reason'],raw['frames'][0]['category_reason'])
  public,schema=request(dict(messages=[],catalog=[],pending_categories=[]))
  previous=deepcopy(schema);previous['properties']['frames']['items']['properties']['category_reason']['maxLength']=240
  self.assertEqual(prior_reason_request_key(public,schema,'input'),digest([VERSION,SYSTEM,'input',public,previous]))
  raw['frames'][0]['category_reason']='x'*4097
  with self.assertRaises(ValueError):expand(json.dumps(raw),[])
 def test_saved_long_explanation_recovers_with_full_context_and_no_new_request(self):
  from email_agent.application.direct_review import prior_reason_request_key
  from email_agent.application.semantic_organizer import row_fingerprint
  message="personal-0";row=self.store.message_row("personal",message);catalog=self.store.model_catalog("personal")
  summary,public,schema,_,bound=self.agent.inputs("personal",row,catalog)
  response=self.provider.analyze.side_effect(self.cap,"synthetic",public,schema)
  value=json.loads(response.text);value["frames"][0]["category_reason"]="Purpose is grounded in this message. "*12
  from dataclasses import replace
  response=replace(response,text=json.dumps(value))
  old_key=prior_reason_request_key(public,schema,row_fingerprint(row))
  attempt=self.work.reserve("personal",self.cap,old_key,[message],bound,self.cap.output_limit)
  self.work.finish(attempt,"done",response)
  self.assertNotEqual(self.agent.evidence_key(row,catalog),self.agent.evidence_key(row,catalog,legacy_reason_bound=True))
  self.work.escalate("personal",message,self.agent.evidence_key(row,catalog,legacy_reason_bound=True),self.cap,"Old explanation bound rejected")
  self.work.select=Mock(return_value=[message])
  result=self.agent.step("personal",provider="mistral",preflight=False)
  self.assertEqual(result["status"],"awaiting_category_approval")
  self.provider.analyze.assert_not_called()
  self.assertTrue(self.store.message_row("personal",message)["semantic"]["understood"])
  self.assertEqual(len([p for p in self.store.proposals("personal") if p["status"]=="suggested"]),1)
 def test_other_is_not_offered_as_an_approved_choice(self):
  row=self.store.message_row('personal',self.store.snapshot('personal')[0]['message_id'])
  summary,public,schema,key,bound=self.agent.inputs('personal',row,self.store.catalog('personal'))
  self.assertEqual(public['catalog'],[])
  self.assertEqual(schema['properties']['frames']['items']['properties']['category_id']['enum'],[None])

 def test_current_review_saved_response_can_recover_without_another_request(self):
  from email_agent.application.hybrid_ai import ClassificationQualityGate
  self.agent.gate=Mock();self.agent.gate.accept.side_effect=ValueError('Synthetic validator interruption')
  self.step();self.assertEqual(self.provider.analyze.call_count,1)
  with self.work.connect() as db:message=db.execute("SELECT message_id FROM hybrid_tasks WHERE status='failed' AND account_id='personal'").fetchone()[0]
  self.agent.gate=ClassificationQualityGate();row=self.store.message_row('personal',message)
  recovered=self.agent._recover_saved('personal',row,self.store.catalog('personal'),[('mistral',self.cap.model)],[self.cap])
  self.assertIsNotNone(recovered);self.assertEqual(self.provider.analyze.call_count,1)
  changed=dict(row,body='Changed meaning and evidence after the saved request',content_digest='changed-input')
  self.assertIsNone(self.agent._recover_saved('personal',changed,self.store.catalog('personal'),[('mistral',self.cap.model)],[self.cap]))
  row['rebuild_id']='a-different-review';self.assertIsNone(self.agent._recover_saved('personal',row,self.store.catalog('personal'),[('mistral',self.cap.model)],[self.cap]))

 def test_orders_keeps_receipts_inside_one_approved_root(self):
  from dataclasses import replace
  self.cap=replace(self.cap,task_quality={'en':{'section_proposal':1}});self.work.register(self.cap,time.time()+86400)
  from email_agent.application.semantic_mail import semantic_sections
  self.section='Receipts'
  self.step();self.section='receipts';self.step();self.step()
  proposals=[p for p in self.store.proposals('personal') if p['status']=='suggested']
  self.assertEqual(len(proposals),1);self.assertEqual(proposals[0]['payload']['name'],'Orders')
  target=self.engine.decide('personal',proposals[0]['id'],proposals[0]['fingerprint'],True)['category_ids'][0]
  rows=[r for r in self.store.snapshot('personal') if r['decision']['category_id']==target]
  groups=semantic_sections(rows)
  self.assertEqual(groups['dimension'],'published_section')
  self.assertEqual(set(groups['names'].values()),{'Unsectioned'})
  self.assertEqual(len(groups['assignments']),3)
  self.assertEqual({c['name'] for c in self.store.catalog('personal')},{'Orders','Other'})
 def test_internal_groups_are_bounded_and_keep_all_messages(self):
  from email_agent.application.semantic_mail import semantic_sections
  rows=[dict(message_id=str(i),semantic=dict(review_decision_version=VERSION,quality_verified=True,understood=True,confidence=.99,attributes={'section_name':'Group '+str(i//2)})) for i in range(24)]
  groups=semantic_sections(rows)
  self.assertEqual(len(groups['assignments']),24)
  self.assertLessEqual(len(set(groups['names'])-{'other'}),8)
  self.assertEqual(sum(v=='other' for v in groups['assignments'].values()),24)
 def test_unsupported_section_value_is_rejected(self):
  raw=dict(frames=[dict(id='m0',category_id=None,category_name='Orders',category_scope='Purchases and delivery correspondence',needs_review=False,category_domain='shopping',section_name={'bad':'not text'},primary_intent='Purchase receipt',confidence=.99,evidence=[])],changes=[])
  with self.assertRaises(ValueError):expand(json.dumps(raw),[])

 def test_broad_regroup_only_requeues_unapproved_evidence_once(self):
  from email_agent.infrastructure.database.fresh_organization_store import FreshOrganizationStore
  self.step();self.step()
  before=self.store.catalog('personal')
  university_before=[r['decision'] for r in self.store.snapshot('university')]
  changes=FreshOrganizationStore(self.store).regroup_pending('personal')
  self.assertEqual(changes,dict(messages=2,proposals=1))
  self.assertEqual(self.store.catalog('personal'),before)
  self.assertEqual([r['decision'] for r in self.store.snapshot('university')],university_before)
  self.assertFalse(any(p['status']=='suggested' for p in self.store.proposals('personal')))
  self.assertEqual(FreshOrganizationStore(self.store).regroup_pending('personal'),dict(messages=0,proposals=0))
  self.step()
  self.assertTrue(any(p['status']=='suggested' and p['payload']['name']=='Orders' for p in self.store.proposals('personal')))

 def test_hidden_legacy_hint_cannot_remove_a_current_root_proposal(self):
  self.step()
  p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  self.store.supersede_redundant_local_proposals('personal')
  self.assertEqual(next(q for q in self.store.proposals('personal') if q['id']==p['id'])['status'],'suggested')
 def test_a_superseded_key_does_not_strand_a_reconsidered_proposal(self):
  self.step();p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  with self.store.connect() as db,db:db.execute("UPDATE semantic_taxonomy_proposals SET status='superseded' WHERE id=?",(p['id'],))
  new=self.store.propose('personal',p['proposal_key'],p['payload'])
  self.assertNotEqual(new,p['id'])
  self.assertEqual(next(q for q in self.store.proposals('personal') if q['id']==new)['status'],'suggested')

 def test_user_can_publish_a_proposed_root_as_a_child_section(self):
  self.step();root=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  parent=self.engine.decide('personal',root['id'],root['fingerprint'],True)['category_ids'][0]
  self.domain='finance';self.choice=(None,'Transaction Receipt Confirmation','Receipts confirming transactions',False)
  self.step();proposal=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  revised=self.store.revise_proposal('personal',proposal['id'],proposal['fingerprint'],'Receipts',parent)
  applied=self.engine.decide('personal',proposal['id'],revised['fingerprint'],True)
  child=applied['category_ids'][0]
  with self.store.connect() as db:
   row=db.execute('SELECT kind,parent_id FROM taxonomy.category_hierarchy WHERE category_id=?',(child,)).fetchone()
   self.assertEqual(tuple(row),('section',parent))
  message=proposal['payload']['assignments'][0]['message_id']
  self.assertEqual(self.store.message_row('personal',message)['decision']['category_id'],child)
  self.base.classifier.classify(self.base.messages.get('personal',message))
  self.assertEqual(self.store.message_row('personal',message)['decision']['category_id'],child)
  self.assertEqual(self.engine.decide('personal',proposal['id'],revised['fingerprint'],True)['status'],'applied')
  self.assertEqual(self.provider.analyze.call_count,2)

 def test_model_category_names_are_not_replaced_by_legacy_domains(self):
  self.choice=(None,'Travel','Trips, reservations and related correspondence',False)
  self.domain='shopping'
  self.step()
  pending=[p for p in self.store.proposals('personal') if p['status']=='suggested']
  self.assertEqual(len(pending),1)
  self.assertEqual(pending[0]['payload']['name'],'Travel')
  self.assertEqual(pending[0]['payload']['reason'],'Trips, reservations and related correspondence')
 def test_existing_parent_reuse_is_an_explicit_model_decision(self):
  self.step();p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  root=self.engine.decide('personal',p['id'],p['fingerprint'],True)['category_ids'][0]
  self.choice=(root,'Orders','Purchases and their delivery correspondence',False);self.section='Delivery Updates'
  result=self.step();self.assertEqual(result['status'],'classified')
  self.assertFalse(any(p['status']=='suggested' for p in self.store.proposals('personal')))
  rows=self.store.snapshot('personal')
  self.assertTrue(any((r.get('semantic') or {}).get('proposed_section_name')=='Delivery Updates' for r in rows))
  self.assertFalse(any((r.get('semantic') or {}).get('attributes',{}).get('section_name')=='Delivery Updates' for r in rows))
 def test_converted_section_does_not_reserve_a_future_broad_root_identity(self):
  self.test_user_can_publish_a_proposed_root_as_a_child_section()
  self.choice=(None,'Billing','Invoices and payments',False);self.domain='finance';self.step()
  p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  result=self.engine.decide('personal',p['id'],p['fingerprint'],True)
  with self.store.connect() as db:self.assertEqual(db.execute('SELECT kind FROM taxonomy.category_hierarchy WHERE category_id=?',(result['category_ids'][0],)).fetchone()[0],'root')

 def test_section_conversion_api_persists_and_stays_account_scoped(self):
  from fastapi import FastAPI
  from fastapi.testclient import TestClient
  from email_agent.api.canonical_taxonomy import register_canonical_taxonomy
  self.step();p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  parent=self.engine.decide('personal',p['id'],p['fingerprint'],True)['category_ids'][0]
  self.domain='finance';self.choice=(None,'Receipt Notice','Financial receipt',False);self.step()
  p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  app=FastAPI();app.state.semantic_organizer=self.engine
  register_canonical_taxonomy(app,self.base.messages,self.store.categories)
  headers={'X-Email-Agent-Action':'message-management'}
  with TestClient(app,client=('127.0.0.1',12345)) as api:
   url=f"/api/taxonomy/personal/proposals/{p['id']}/revise"
   body=dict(fingerprint=p['fingerprint'],name='Receipts',parent_id=parent)
   self.assertEqual(api.post(url,json=body).status_code,403)
   self.assertEqual(api.post(url.replace('/personal/','/university/'),headers=headers,json=body).status_code,409)
   revised=api.post(url,headers=headers,json=body);self.assertEqual(revised.status_code,200)
   summary=api.get('/api/taxonomy/personal?summary_only=true').json()
   self.assertEqual(summary['count'],0)
   self.assertEqual(set(summary),{'count','ids'})
   snapshot=api.get('/api/taxonomy/personal').json()
   record=next(q for q in snapshot['proposals'] if q['id']==p['id'])
   self.assertTrue(record['converted_from_category']);self.assertEqual(record['parent_id'],parent)
   result=api.post('/api/taxonomy/personal/proposals/decide',headers=headers,json=dict(items=[dict(id=p['id'],fingerprint=revised.json()['fingerprint'])],approved=True,confirmed=True))
   self.assertEqual(result.status_code,200);self.assertEqual(result.json()['results'][0]['status'],'applied')
   snapshot=api.get('/api/taxonomy/personal').json()
   self.assertEqual({q['name'] for q in snapshot['roots']},{'Orders'})
   self.assertTrue(any(q['name']=='Receipts' and q['parent_id']==parent for q in snapshot['sections']))
   self.assertFalse(any(q['name']=='Receipts' for q in api.get('/api/taxonomy/university').json()['sections']))
  self.assertEqual(self.provider.analyze.call_count,2)

 def test_notification_summary_counts_only_pending_roots_and_is_read_only(self):
  self.step();before=self.provider.analyze.call_count
  summary=self.store.proposal_notifications('personal')
  self.assertEqual(summary['count'],1);self.assertEqual(len(summary['ids']),1)
  self.assertEqual(self.store.proposal_notifications('university'),dict(count=0,ids=[]))
  self.assertEqual(self.provider.analyze.call_count,before)
 def test_model_internal_groups_are_filterable_and_unsectioned_is_exact(self):
  from dataclasses import replace
  self.cap=replace(self.cap,task_quality={'en':{'section_proposal':1}});self.work.register(self.cap,time.time()+86400)
  self.section='Receipts';self.step();self.step()
  p=next(p for p in self.store.proposals('personal') if p['status']=='suggested');root=self.engine.decide('personal',p['id'],p['fingerprint'],True)['category_ids'][0]
  self.section='Receipts';self.choice=(root,'Orders','Purchase correspondence',False);self.step()
  result=self.base.management.mailbox('personal',root,'all')
  self.assertEqual(result['total'],3)
  self.assertEqual(result['sections'],[dict(id='unresolved',name='Unsectioned',count=3)])
  self.assertEqual(self.base.management.mailbox('personal',root,'all',section='unresolved')['total'],3)

 def test_manual_section_create_and_assign_api_persists_without_inference(self):
  from fastapi import FastAPI
  from fastapi.testclient import TestClient
  from email_agent.api.manual_categories import register_manual_categories
  from email_agent.api.message_management import register_message_management_routes
  self.step();p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  root=self.engine.decide('personal',p['id'],p['fingerprint'],True)['category_ids'][0];message=p['payload']['assignments'][0]['message_id']
  app=FastAPI();register_manual_categories(app,self.base.messages,self.store.categories);register_message_management_routes(app,self.base.messages,self.store.categories)
  headers={'X-Email-Agent-Action':'message-management'}
  with TestClient(app,client=('127.0.0.1',12345)) as api:
   body=dict(name='My receipts',icon_key='receipt',parent_id=root,confirmed=True,request_id='manual-section-request-001')
   created=api.post('/api/taxonomy/personal/categories',headers=headers,json=body);self.assertEqual(created.status_code,200);child=created.json()['id']
   self.assertEqual(api.post('/api/taxonomy/personal/categories',headers=headers,json=body).json()['id'],child)
   path=f'/api/local-messages/personal/{message}/category'
   self.assertEqual(api.patch(path,headers=headers,json={'category_id':child}).status_code,200)
   self.assertEqual(api.patch(path.replace('/personal/','/university/'),headers=headers,json={'category_id':child}).status_code,404)
   result=api.get(f'/api/category-mailbox/personal/{root}?state=all&section={child}').json()
   self.assertEqual(result['total'],1);self.assertEqual(result['items'][0]['message_id'],message)
   self.assertEqual(api.get(f'/api/category-mailbox/personal/{root}?state=all&section=unresolved').json()['total'],0)
  self.base.classifier.classify(self.base.messages.get('personal',message))
  self.assertEqual(self.store.message_row('personal',message)['decision']['source'],'manual')
  self.assertEqual(self.provider.analyze.call_count,1)

 def test_approve_rebases_only_direct_review_operational_metadata(self):
  self.step();p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  message=p['payload']['assignments'][0]['message_id']
  self.store.decide('personal',p['id'],p['fingerprint'],True)
  with self.store.connect() as db,db:
   db.execute("UPDATE message_category_assignments SET reason='Operational refresh',rule_version='new-worker-version' WHERE account_id='personal' AND message_id=?",(message,))
  result=self.store.apply('personal',p['id'])
  self.assertEqual(result['status'],'applied')
  self.assertIn(self.store.message_row('personal',message)['decision']['category_id'],result['category_ids'])
  self.assertEqual(self.store.apply('personal',p['id'])['status'],'applied')
  with self.store.connect() as db,db:
   self.assertEqual(db.execute("SELECT COUNT(*) FROM semantic_taxonomy_audit WHERE proposal_id=? AND action='automatic_snapshot_refresh'",(p['id'],)).fetchone()[0],1)

 def test_operational_refresh_does_not_bypass_manual_decision(self):
  self.step();p=next(p for p in self.store.proposals('personal') if p['status']=='suggested')
  message=p['payload']['assignments'][0]['message_id']
  self.store.decide('personal',p['id'],p['fingerprint'],True)
  with self.store.connect() as db,db:
   db.execute("UPDATE message_category_assignments SET source='manual',reason='User decision' WHERE account_id='personal' AND message_id=?",(message,))
  with self.assertRaises(ValueError):self.store.apply('personal',p['id'])
  self.assertEqual(self.store.message_row('personal',message)['decision']['source'],'manual')
  self.assertFalse(any(c['name']=='Orders' for c in self.store.catalog('personal')))

class ModelOnlyReviewTests(unittest.TestCase):
 setUp=DirectReviewTests.setUp
 def test_legacy_keyword_classifier_never_assigns_during_model_review(self):
  from unittest.mock import patch
  self.base.add('invoice-keyword','Invoice bill payment due')
  self.base.messages.record_search_content('personal','invoice-keyword','A synthetic message requiring model interpretation.',complete=True)
  with patch('email_agent.application.classify_messages.decide',side_effect=AssertionError('Legacy classifier called')):
   self.base.classifier.classify(self.base.messages.get('personal','invoice-keyword'))
  self.assertEqual(self.store.message_row('personal','invoice-keyword')['decision']['category_id'],'other')

class LargeReviewEvidenceTests(unittest.TestCase):
 setUp=DirectReviewTests.setUp
 def test_thousand_saved_model_decisions_share_one_proposal_and_rejection_requeues_all(self):
  from copy import deepcopy
  from email_agent.application.semantic_mail import SEMANTIC_VERSION
  seed=self.store.message_row('personal','personal-0')
  # These are synthetic stored model outputs; no external inference is made.
  for i in range(1000):
   id='volume-'+str(i)
   self.base.add(id,'Synthetic shipment')
   self.base.messages.record_search_content('personal',id,'Your synthetic order has shipped.',complete=True)
   row=self.store.message_row('personal',id)
   frame=deepcopy(seed['semantic'])
   frame.update(review_decision_version=VERSION,understood=True,analysis_reason=None,
    quality_verified=True,confidence=.99,suggested_category_id=None,proposed_primary_missing=True,
    rebuild_id=row['rebuild_id'],input_coverage={'body_complete':True},
    attributes=dict(category_domain='shopping',category_kind='domain',category_name='Orders',category_scope='Actual orders and fulfillment'),
    evidence=[dict(field='excerpt',quote='Your synthetic order has shipped.')])
   self.store.put_frame(row,frame,SEMANTIC_VERSION)
  self.engine.propose_categories('personal')
  pending=[p for p in self.store.proposals('personal') if p['status']=='suggested']
  self.assertEqual(len(pending),1)
  proposal=pending[0]
  self.assertEqual(proposal['payload']['supporting_count'],1000)
  progress=SQLiteControlCenterStore(ContinuousStore(self.base.path,self.base.messages)).progress('personal')['review']
  self.assertEqual(progress['analyzed'],1000)
  self.assertEqual(progress['assigned'],0)
  self.assertEqual(self.engine.proposal_evidence('personal',proposal['id'])['total'],1000)
  self.engine.decide('personal',proposal['id'],proposal['fingerprint'],False)
  with self.store.connect() as db:
   self.assertEqual(db.execute("SELECT COUNT(*) FROM hybrid_tasks WHERE account_id='personal' AND message_id LIKE 'volume-%' AND status='waiting_cloud'").fetchone()[0],1000)
  progress=SQLiteControlCenterStore(ContinuousStore(self.base.path,self.base.messages)).progress('personal')['review']
  self.assertEqual(progress['analyzed'],0)
  self.assertEqual(progress['assigned'],0)
