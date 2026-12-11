import unittest,threading
from unittest.mock import Mock,patch
from email_agent.application.semantic_organizer import SemanticOrganizer
from email_agent.application.organization_contract import PublicationBusy
class QueuedApprovalTests(unittest.TestCase):
 def service(self):
  store=Mock();store.decide.return_value='approved';service=SemanticOrganizer(store,None,None,None,None,None,None);return service,store
 def test_queue_ack_commits_exact_approval_without_running_publication(self):
  service,store=self.service();result=service.decide('personal','proposal','fingerprint',True,enqueue=True)
  store.decide.assert_called_once_with('personal','proposal','fingerprint',True);store.apply.assert_not_called();self.assertTrue(result['queued']);self.assertFalse(result['publication_verified'])
 def test_rejected_or_invalid_decision_never_enters_publication_queue(self):
  service,store=self.service();store.decide.return_value='dismissed';self.assertEqual(service.decide('university','proposal','fp',False,enqueue=True)['status'],'dismissed');store.apply.assert_not_called()
  store.decide.side_effect=ValueError('Evidence changed')
  with self.assertRaises(ValueError):service.decide('personal','proposal','fp',True,enqueue=True)
  store.apply.assert_not_called()
 def test_saved_approval_is_resumed_and_uses_original_verification(self):
  service,store=self.service();store.approved_decisions.return_value=[{'id':'proposal'}];store.apply.return_value={'status':'applied','affected':3,'category_ids':['existing']};store.proposals.return_value=[{'id':'proposal','payload':{}}]
  with patch('email_agent.application.local_organization_agent.LocalOrganizationAgent.verify',return_value={'category_ids':['existing']}) as verify:
   result=service.publish_approved('personal');store.apply.assert_called_once_with('personal','proposal');verify.assert_called_once();self.assertTrue(result['results'][0]['publication_verified'])
 def test_busy_database_preserves_queue_and_never_reports_completion(self):
  service,store=self.service();store.approved_decisions.return_value=[{'id':'proposal'}];store.apply.side_effect=PublicationBusy('Busy')
  result=service.publish_approved('university')['results'][0];self.assertTrue(result['publication_pending']);self.assertFalse(result['publication_verified'])
 def test_parallel_callbacks_for_one_account_do_not_duplicate_publication(self):
  service,store=self.service();guard=threading.Lock();guard.acquire();service._publication_guards['personal']=guard
  try:self.assertEqual(service.publish_approved('personal'),{'results':[]});store.apply.assert_not_called()
  finally:guard.release()
class ApprovalQueueStoreTests(unittest.TestCase):
 def test_queue_is_durable_account_bound_and_excludes_automatic_authority(self):
  import sqlite3,json
  from contextlib import nullcontext
  from email_agent.infrastructure.database.semantic_organizer_store import SQLiteSemanticOrganizerStore
  with sqlite3.connect(':memory:') as db:
   db.row_factory=sqlite3.Row
   db.execute('create table semantic_taxonomy_proposals(id,account_id,status,created_at)')
   db.execute('create table semantic_taxonomy_audit(id integer primary key,proposal_id,action,after_json)')
   for id,account,authority in [('personal-user','personal','user'),('uni-user','university','user'),('automatic','personal','standing_policy')]:
    db.execute("insert into semantic_taxonomy_proposals values(?,?,'approved',0)",(id,account));db.execute("insert into semantic_taxonomy_audit(proposal_id,action,after_json) values(?,'approved',?)",(id,json.dumps({'authority':authority})))
   first=object.__new__(SQLiteSemanticOrganizerStore);first.connect=lambda:nullcontext(db)
   self.assertEqual(first.approved_decisions('personal'),[{'id':'personal-user'}])
   restarted=object.__new__(SQLiteSemanticOrganizerStore);restarted.connect=lambda:nullcontext(db)
   self.assertEqual(restarted.approved_decisions('university'),[{'id':'uni-user'}])
   db.execute("update semantic_taxonomy_proposals set status='applied' where id='personal-user'")
   self.assertEqual(restarted.approved_decisions('personal'),[])

if __name__=='__main__':unittest.main()
