"""Every checked auxiliary result has an owned receipt, without mail changes."""
import json,unittest
from types import SimpleNamespace
from unittest.mock import Mock
from email_agent.application.tag_pipeline import TagPipeline
from email_agent.application.merge_review import MergeReview

class ReceiptTests(unittest.TestCase):
 def setUp(self):
  self.work=Mock();self.work.preference.return_value='auto';self.work.rebuild.return_value='run'
  self.evidence=Mock();self.evidence.contract_exclusions.return_value=[]
  self.context=dict(roots=[dict(id='r',name='Research',scope='Recurring studies',state='published',support=3,review_required=True,members=[dict(message_id='m',intent='A research update')])],tags=[])
  self.evidence.idle_root_review.return_value=(self.context,'revision');self.evidence.context.return_value=self.context
  self.model=SimpleNamespace(provider='groq',model='fixture',free=True)
  self.inference=Mock();self.inference.options.return_value=[self.model]
  self.pipeline=TagPipeline(self.evidence,self.work,self.inference);self.pipeline.organize=Mock(return_value=dict(proposed=0,assigned=0))
 def reply(self,text):self.inference.run.return_value=(SimpleNamespace(text=text,usage={'attempt_id':41}),self.model)
 def receipt(self,accepted,scope):
  args,kw=self.work.record_organization_result.call_args
  self.assertEqual(args[3],accepted);self.assertEqual(args[4],0)
  self.assertEqual(kw['validation_scope'],scope);self.assertEqual(kw['attempt_id'],41);self.assertEqual(kw['newly_organized'],0)
 def test_invalid_scope_reply_is_recorded_as_rejected_not_missing(self):
  self.reply('{broken');self.pipeline.review_idle('personal',45,None)
  self.receipt(False,'taxonomy_scope');self.evidence.record_root_review.assert_not_called()
 def test_missing_requested_scope_check_cannot_be_counted_as_validated(self):
  self.reply('{"root_checks":[],"root_merges":[]}');self.pipeline.review_idle('personal',45,None)
  self.receipt(False,'taxonomy_scope')
 def test_completed_scope_review_has_a_zero_effect_receipt(self):
  self.reply('{"root_checks":[],"root_merges":[]}')
  self.evidence.context.return_value={'roots':[dict(self.context['roots'][0],review_required=False)],'tags':[]}
  self.pipeline.review_idle('personal',45,None);self.receipt(True,'taxonomy_scope')
 def test_review_completion_checks_only_the_requested_targets(self):
  self.context['roots'] += [dict(self.context['roots'][0],id='second'),dict(self.context['roots'][0],id='later')]
  self.reply('{"root_checks":[],"root_merges":[]}')
  self.evidence.context.return_value={'roots':[dict(r,review_required=r['id']=='later') for r in self.context['roots']],'tags':[]}
  self.pipeline.review_idle('personal',45,None);self.receipt(True,'taxonomy_scope')
 def test_invalid_icon_reply_is_recorded_without_applying_icons(self):
  self.reply('{"icon_choices":[]}');self.evidence.finish_icon_review.return_value=1
  self.pipeline.review_icons('personal',45,None,self.context)
  self.receipt(False,'icons');self.evidence.record_icons.assert_not_called()
 def merge(self,compatible):
  row=dict(id='proposal',fingerprint='input',plan={'merge_scope':'Shared work'},roots=[dict(id='r',name='Research',scope='Studies',members=[dict(message_id='m',intent='Research')])])
  store=Mock();store.pending.return_value=row;store.reserve.return_value=True;store.save.return_value=True
  self.reply(json.dumps(dict(compatible=compatible,boundary_basis='shared_user_area' if compatible else 'scope_omission',child_sections=[dict(root_id='r',name='Research')] if compatible else [],reason='An independent membership decision',evidence_message_ids=['m'])))
  return MergeReview(store,self.work,self.inference),store
 def test_valid_negative_merge_decision_is_a_validated_review_not_a_model_failure(self):
  review,store=self.merge(False);review.step('personal');self.receipt(True,'merge_review')
  self.assertFalse(store.save.call_args.args[1]['compatible'])
 def test_invalid_merge_evidence_is_recorded_and_cannot_reach_save(self):
  review,store=self.merge(True);self.reply('{"compatible":true,"boundary_basis":"shared_user_area","child_sections":[{"root_id":"r","name":"Research"}],"reason":"Invalid proof","evidence_message_ids":["foreign"]}')
  review.step('personal');self.receipt(False,'merge_review');store.save.assert_not_called()
