"""Clean history and provisional-protection regressions; no real Gmail or AI."""
import json,sqlite3,time,unittest
from contextlib import closing
import test_mail_management as fixtures
from email_agent.application.mail_management import assess
from email_agent.infrastructure.database.mail_recovery_store import MailRecoveryStore

class CleanMovementTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.MailManagementTests('test_historical_and_new_mail_visible_without_mutation_or_ai');self.f.setUp();self.addCleanup(self.f.tearDown)
 def recovery_schema(self):
  path=self.f.messages.database_path
  class Semantic:
   def connect(self):
    c=sqlite3.connect(path);c.row_factory=sqlite3.Row;return c
  store=MailRecoveryStore(Semantic());store.initialize();return store
 def add_recovery(self,id,account='personal',before=('TRASH',),status='restored',legacy=False):
  self.f.add_mail(id,account=account)
  with closing(sqlite3.connect(self.f.messages.database_path)) as db,db:
   db.execute('INSERT INTO mail_recovery_attempts VALUES(?,?,?,?,?,?,?,?,?,?)',(account,id,'fingerprint',1,'approved',status,json.dumps({'labels_after':['INBOX'],**({} if legacy else {'labels_before':list(before)})}),time.time()-10,time.time(),0))
   db.execute('INSERT INTO mail_recovery_audit(account_id,message_id,event,detail,created_at) VALUES(?,?,?,?,?)',(account,id,'claimed',json.dumps({'labels':list(before)}),time.time()-10))
 def test_automatic_recovery_and_legacy_audit_origin_are_visible_without_inferring_current_labels(self):
  self.recovery_schema();self.add_recovery('spam',before=('SPAM',));self.add_recovery('trash',legacy=True);self.add_recovery('uni',account='university')
  result=self.f.manager.movements('personal')
  self.assertEqual(result['total'],2);self.assertEqual(result['movement_counts'],{'from_spam':1,'from_trash':1})
  self.assertEqual({r['message_id']:r['movement'] for r in result['items']},{'spam':'from_spam','trash':'from_trash'})
  self.assertEqual(self.f.manager.movements('personal','from_trash')['items'][0]['message_id'],'trash')
  self.assertEqual(self.f.manager.movements('university')['total'],1);self.assertEqual(self.f.calls,[])
 def test_unverified_and_failed_operations_never_count_as_completed_moves(self):
  self.recovery_schema();self.add_recovery('unknown',status='uncertain')
  self.assertEqual(self.f.manager.movements('personal')['items'],[])
  self.assertEqual(self.f.manager.movements('personal')['movement_counts'],{})
  self.assertEqual(self.f.manager.movements('personal','pending')['total'],1)
 def test_history_is_compatible_before_recovery_schema_and_filters_search_pages(self):
  self.assertEqual(self.f.manager.movements('personal')['items'],[])
  self.recovery_schema()
  for i in range(3):self.add_recovery('m'+str(i))
  page=self.f.manager.movements('personal',limit=2)
  self.assertEqual(page['total'],3);self.assertEqual(page['next_offset'],2)
  self.assertEqual(len(self.f.manager.movements('personal',offset=2,limit=2)['items']),1)
  self.assertEqual(self.f.manager.movements('personal',search='missing')['total'],0)
  with self.assertRaises(ValueError):self.f.manager.movements('personal','invalid')
 def test_recovery_finish_preserves_original_location_evidence(self):
  store=self.recovery_schema();self.add_recovery('proof',before=('SPAM',),status='uncertain')
  store.finish('personal','proof','uncertain',{'reason':'Readback pending'})
  with closing(sqlite3.connect(self.f.messages.database_path)) as db:
   detail=json.loads(db.execute("SELECT detail FROM mail_recovery_attempts WHERE message_id='proof'").fetchone()[0])
  self.assertEqual(detail['labels_before'],['SPAM'])
 def test_semantic_hold_defers_without_evidence_but_cannot_block_fresh_verified_disposable_ad(self):
  msg=self.f.add_mail('ad');hold='Full semantic organization; cleanup requires independent verification';body='Special discount sale on shoes. Shop now.'
  decision={'source':'automatic','status':'classified','category_id':'promotions'}
  self.assertEqual(assess(msg,decision,[],hold,body)['verdict'],'needs_review')
  decision['retention']={'action':'trash','confidence':1.,'verified_at':time.time(),'evidence':[{'quote':'Special discount sale'}],'reason':'Disposable advertisement'}
  self.assertEqual(assess(msg,decision,[],hold,body)['verdict'],'eligible')
  self.assertEqual(assess(msg,decision,[],'Kept by user; never automatically clean this message',body)['verdict'],'protected')
  self.assertEqual(self.f.calls,[])
 def test_pending_analysis_is_not_listed_as_permanent_protection(self):
  self.f.add_mail('pending');self.f.cs.management.record('personal',[dict(message_id='pending',verdict='needs_review',reason='Awaiting content',confidence='Needs review')])
  self.assertNotIn('pending',[v['message_id'] for v in self.f.cs.management.assessments('personal','protected','',0,25)['items']])
  self.assertIn('pending',[v['message_id'] for v in self.f.cs.management.assessments('personal','needs_review','',0,25)['items']])
 def test_successful_noop_is_not_reported_as_a_move(self):
  self.f.add_mail('noop')
  with closing(sqlite3.connect(self.f.messages.database_path)) as db,db:
   db.execute("INSERT INTO cleanup_items(account_id,message_id,revision,status,detail) VALUES('personal','noop','r','succeeded',?)",(json.dumps({'operation':'trash','changed':False}),))
  self.assertEqual(self.f.manager.movements('personal')['total'],0)
  self.assertEqual(self.f.manager.movements('personal')['movement_counts'],{})
 def test_bulk_receipts_are_included_and_permanent_deletion_is_excluded(self):
  self.f.add_mail('bulk-trash');self.f.add_mail('bulk-delete')
  with closing(sqlite3.connect(self.f.messages.database_path)) as db,db:
   db.execute('CREATE TABLE bulk_mail_items(action_id TEXT,message_id TEXT,snapshot TEXT,state TEXT,result TEXT)')
   for operation,id in [('trash','bulk-trash'),('delete','bulk-delete')]:
    db.execute("INSERT INTO action_previews(id,account_id,kind,payload,status,expires) VALUES(?,?,'gmail:bulk',?,'succeeded',?)",(id,'personal',json.dumps({'operation':operation}),time.time()+10))
    db.execute("INSERT INTO bulk_mail_items VALUES(?,?,?,'succeeded',?)",(id,id,json.dumps({'label_ids':['INBOX']}),json.dumps({'verification':'authoritative_gmail_readback'})))
    db.execute("INSERT INTO action_audit(action_id,event,detail) VALUES(?,'bulk_succeeded',?)",(id,json.dumps({'message_id':id})))
  result=self.f.manager.movements('personal')
  self.assertEqual([r['message_id'] for r in result['items']],['bulk-trash'])
  self.assertEqual(result['movement_counts'],{'to_trash':1});self.assertEqual(self.f.calls,[])
 def test_old_semantic_hold_is_reassessed_without_new_classification_or_remote_call(self):
  self.f.add_mail('legacy');store=self.f.cs.management
  before,after,_=store.changed_page('personal');store.commit_changed('personal',before,after,[])
  hold='Full semantic organization; cleanup requires independent verification'
  store.record('personal',[dict(message_id='legacy',verdict='protected',reason=hold,confidence='Protected')])
  store.protect('personal','message','legacy',hold)
  result=self.f.manager.refresh_changed('personal');self.assertEqual(result['processed'],1)
  with closing(sqlite3.connect(self.f.messages.database_path)) as db:
   row=db.execute("SELECT verdict,reason FROM cleanup_assessments WHERE message_id='legacy'").fetchone()
  self.assertEqual(row,('needs_review','Semantic evidence needs review'))
  self.assertEqual(self.f.manager.refresh_changed('personal')['processed'],0)
  self.assertEqual(self.f.calls,[])