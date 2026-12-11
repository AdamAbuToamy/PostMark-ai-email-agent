"""Source handles replace fragile copying without weakening grounding checks."""
import json
import unittest
from email_agent.application.evidence_references import spans,request,resolve,SYSTEM
from email_agent.application.hybrid_ai import organization_schema,ClassificationQualityGate,ModelCapability
from email_agent.application.semantic_mail import SCHEMA,public_summary


class EvidenceReferenceTests(unittest.TestCase):
    def summary(self,alias='m0'):
        row=dict(account_id='personal',message_id='fixture',subject='Utility bill',sender='sender@example.invalid',headers={},body='Payment has NOT been received. تم إصدار الفاتورة. החשבון טרם שולם. '+('Important evidence remains available. '*30),labels=[],content_complete=True,decision={})
        return row,public_summary(row,alias,'full')

    def test_multilingual_complete_text_is_preserved_without_duplicate_body(self):
        _,summary=self.summary()
        data={'messages':[summary],'catalog':[{'id':'bills'}]}
        public,schema=request(data,organization_schema(data,SCHEMA))
        for field in ('subject','excerpt','history_context'):
            pieces=[(id,text) for id,f,text in spans(summary) if f==field]
            self.assertEqual(''.join(text for _,text in pieces),summary.get(field,''))
            self.assertEqual(public['messages'][0][field],''.join('['+id+']'+text for id,text in pieces))
            self.assertTrue(all(len(text)<=160 for _,text in pieces))
        self.assertEqual(data['messages'][0],summary)
        self.assertEqual(schema['properties']['frames']['items']['properties']['evidence']['items']['required'],['source_id'])
        self.assertIn('source_id',SYSTEM)

    def test_multiframe_classification_with_no_actions_is_safe_to_bind_twice(self):
        _,a=self.summary('m0');_,b=self.summary('m1')
        data={'messages':[a,b],'catalog':[{'id':'bills'}]}
        schema=organization_schema(data,SCHEMA)
        schema['properties']['changes'].update(maxItems=0,items={'type':'object','properties':{},'required':[],'additionalProperties':False})
        public,bound=request(data,schema)
        again=organization_schema(public,bound)
        self.assertEqual(again['properties']['changes']['maxItems'],0)
        self.assertEqual(again['properties']['frames']['minItems'],2)

    def test_handle_resolves_to_exact_current_source(self):
        _,s=self.summary();id,field,text=next((i,f,t) for i,f,t in spans(s) if f=='excerpt')
        raw=json.dumps({'frames':[{'id':'m0','evidence':[{'source_id':id}]}],'changes':[]})
        result=json.loads(resolve(raw,[s]))
        self.assertEqual(result['frames'][0]['evidence'],[{'field':field,'quote':text}])

    def test_redundant_excerpt_must_be_literal_within_the_selected_span(self):
        _,s=self.summary()
        fact={'source_id':'m0:excerpt:0','excerpt':'Payment has NOT been received.'}
        raw=lambda:json.dumps({'frames':[{'id':'m0','evidence':[fact]}],'changes':[]})
        result=json.loads(resolve(raw(),[s]))
        self.assertEqual(result['frames'][0]['evidence'][0]['quote'],fact['excerpt'])
        fact['excerpt']='Payment has been received.'
        with self.assertRaises(ValueError):resolve(raw(),[s])

    def test_unknown_cross_message_and_extra_fields_are_rejected(self):
        _,s=self.summary();_,other=self.summary('m1')
        for fact in ({'source_id':'invented'},{'source_id':'m1:excerpt:0'},{'source_id':'m0:excerpt:0','quote':'invented'}):
            with self.subTest(fact=fact),self.assertRaises(ValueError):resolve(json.dumps({'frames':[{'id':'m0','evidence':[fact]}],'changes':[]}),[s,other])

    def test_changed_source_cannot_resolve_a_removed_span(self):
        _,s=self.summary();id=list(spans(s))[-1][0]
        short={**s,'excerpt':''}
        with self.assertRaises(ValueError):resolve(json.dumps({'frames':[{'id':'m0','evidence':[{'source_id':id}]}],'changes':[]}),[short])

    def test_actual_quality_gate_and_language_threshold_remain_authoritative(self):
        row,s=self.summary()
        evidence=[{'source_id':id} for id,f,_ in spans(s) if f=='excerpt'][:1]
        frame=dict(id='m0',category_id='bills',primary_intent='Invoice',message_type='invoice',status=None,entity=None,sensitivities=['financial'],confidence=.98,evidence=evidence,attributes=[],related_ids=[])
        raw=json.dumps({'frames':[frame],'changes':[]})
        cap=ModelCapability('mistral','fixture',64000,structured=True,free=True,validated=True,quality={'en':1,'ar':1,'he':1})
        frames,_,issues=ClassificationQualityGate().accept(raw,[s],{'m0':row},[{'id':'bills'}],cap,source_references=True)
        self.assertFalse(issues);self.assertTrue(frames['m0']['quality_verified'])
        from dataclasses import replace
        frames,_,_=ClassificationQualityGate().accept(raw,[s],{'m0':row},[{'id':'bills'}],replace(cap,quality={'en':1}),source_references=True)
        self.assertFalse(frames['m0']['quality_verified'])

    def test_literal_paraphrase_still_fails_grounding(self):
        row,s=self.summary();frame=dict(id='m0',category_id='bills',primary_intent='Invoice',message_type='invoice',status=None,entity=None,sensitivities=['financial'],confidence=.98,evidence=[{'field':'excerpt','quote':'Payment has been received.'}],attributes=[],related_ids=[])
        cap=ModelCapability('mistral','fixture',64000,structured=True,free=True,validated=True,quality={'en':1,'ar':1,'he':1})
        frames,_,issues=ClassificationQualityGate().accept(json.dumps({'frames':[frame],'changes':[]}),[s],{'m0':row},[{'id':'bills'}],cap,source_references=True)
        self.assertFalse(frames);self.assertEqual(issues[0]['code'],'evidence_quote_not_in_input')

    def test_long_full_body_including_history_reaches_the_request_without_clipping(self):
        row,_=self.summary()
        row['body']='Start of current message. '+('Neutral factual context. '*2000)+'CURRENT_END_MARKER\nOn yesterday wrote:\nOLDER_END_MARKER'
        summary=public_summary(row,'m0','full')
        self.assertIn('CURRENT_END_MARKER',summary['excerpt'])
        self.assertIn('OLDER_END_MARKER',summary['history_context'])
        public,_=request({'messages':[summary],'catalog':[]},SCHEMA)
        reconstructed=''.join(text for _,field,text in spans(summary) if field=='excerpt')
        self.assertEqual(reconstructed,summary['excerpt'])
        self.assertIn('CURRENT_END_MARKER',public['messages'][0]['excerpt'])
