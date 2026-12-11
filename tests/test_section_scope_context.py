"""Contextual section coherence is independently qualified and cannot approve roots."""
import json,unittest
from copy import deepcopy
from unittest.mock import Mock
from email_agent.application.section_scope_review import CHECKS,request,validate,contract as child_contract
from email_agent.application.semantic_fit import scope_audit_current,scope_contract,scope_hash,SemanticFitService,FitPending

class SectionScopeContextTests(unittest.TestCase):
 def setUp(self):
  self.root=dict(id='root',name='Observed area',purpose='Actual approved recipient area',kind='root',parent_id=None)
  self.node=dict(name='Observed relationship',purpose='Recurring recipient responsibilities involving an evidenced entity across independent instances',kind='section',parent_id='root')
  self.item=dict(id='s0',membership_meaning='Recurring recipient responsibility',parent_relation='A narrower relationship within the approved area',checks={k:True for k in CHECKS},reason='Every required condition is independently established')
 def audit(self):
  a=validate(json.dumps(dict(audits=[self.item])),{'s0':self.node})['s0']
  return dict(a,contract=child_contract(),ancestor_scopes=[scope_hash(self.root)],qualified=True)
 def test_any_false_or_uncertain_semantic_check_prevents_approval(self):
  for field in CHECKS:
   for value in (False,None):
    item=deepcopy(self.item);item['checks'][field]=value
    self.assertFalse(validate(json.dumps(dict(audits=[item])),{'s0':self.node})['s0']['coherent'])
 def test_contextual_proof_cannot_authorize_a_root_or_a_changed_parent(self):
  a=self.audit();self.assertTrue(scope_audit_current(a,self.node,[self.root]))
  self.assertFalse(scope_audit_current(a,dict(self.node,kind='root')))
  self.assertFalse(scope_audit_current(a,self.node,[dict(self.root,purpose='Changed approved meaning')]))
  self.assertFalse(scope_audit_current(dict(a,ancestor_scopes=[]),self.node))
 def test_legacy_positive_sections_remain_valid_but_negative_blind_audits_can_be_revisited(self):
  old=dict(contract=scope_contract(),coherent=True,navigation_level='section',qualified=True)
  self.assertTrue(scope_audit_current(old,self.node))
  self.assertFalse(scope_audit_current(dict(old,coherent=False),self.node))
 def test_missing_checks_unknown_ids_and_non_boolean_values_fail_closed(self):
  for transform in (lambda i:i['checks'].pop(CHECKS[0]),lambda i:i.update(id='unknown'),lambda i:i['checks'].update({CHECKS[0]:'true'})):
   item=deepcopy(self.item);transform(item)
   with self.assertRaises(ValueError):validate(json.dumps(dict(audits=[item])),{'s0':self.node})
 def test_verbose_diagnostics_do_not_change_immutable_scope_or_semantic_checks(self):
  self.item['parent_relation']='A'*500;self.item['reason']='B'*900
  before=deepcopy(self.node)
  self.assertTrue(self.audit()['coherent']);self.assertEqual(self.node,before)
  self.item['reason']='B'*1601
  with self.assertRaises(ValueError):self.audit()
 def test_wire_request_includes_only_definition_and_published_ancestor_context(self):
  data,schema=request({'s0':self.node},[self.root])
  self.assertEqual(data['parent_path'],[{k:self.root[k] for k in ('name','purpose','kind')}])
  self.assertEqual(data['scopes'][0]['purpose'],self.node['purpose'])
  self.assertNotIn('messages',data)
 def test_scope_service_uses_contextual_qualification_and_persists_ancestor_binding(self):
  store=Mock();store.scope_audit.return_value=None;store.model_catalog.return_value=[self.root]
  work=Mock();work.evaluation_only=False
  service=SemanticFitService(work,store,Mock());model=Mock(provider='fixture',model='qualified')
  service._run=Mock(return_value=(Mock(text=json.dumps(dict(audits=[self.item]))),model))
  a=service.scope('personal',self.node)
  self.assertEqual(a['contract'],child_contract());self.assertEqual(a['ancestor_scopes'],[scope_hash(self.root)])
  self.assertTrue(service._run.call_args.kwargs['section_scope'])
  store.save_scope_audit.assert_called_once()
