"""Real SQLite publication comparisons without network, SDKs or live data."""
import json,sqlite3,unittest
from email_agent.infrastructure.database import root_consolidation_store as policy
from email_agent.infrastructure.database import merge_review_store as merges
from email_agent.application.merge_review import request
from email_agent.application.tag_analysis import VERSION

class ComparativePublicationTests(unittest.TestCase):
 def setUp(self):
  self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
  self.db.executescript("""
   CREATE TABLE organization_rebuilds(id TEXT,account_id TEXT,status TEXT);
   INSERT INTO organization_rebuilds VALUES('review','personal','active');
   CREATE TABLE tag_root_scope_policy(account_id TEXT,reference TEXT);
   INSERT INTO tag_root_scope_policy VALUES('personal','Explicit fixture policy');
   CREATE TABLE tag_concepts(id TEXT,account_id TEXT,kind TEXT,name TEXT,scope TEXT,state TEXT,category_id TEXT);
   CREATE TABLE tag_analyses(root_id TEXT,purpose_id TEXT,account_id TEXT,message_id TEXT,review_id TEXT,version TEXT,uncertain INT,content_digest TEXT,subject TEXT,sender TEXT,headers_json TEXT);
   CREATE TABLE messages(account_id TEXT,message_id TEXT,subject TEXT,sender TEXT,label_ids TEXT);
   CREATE TABLE message_content_state(account_id TEXT,message_id TEXT,status TEXT,digest TEXT);
   CREATE TABLE message_category_assignments(account_id TEXT,message_id TEXT,source TEXT);
   CREATE TABLE message_list_headers(account_id TEXT,message_id TEXT,headers TEXT);
   CREATE TABLE tag_root_scope_checks(account_id TEXT,review_id TEXT,root_id TEXT,broad INT,definition TEXT,peer_revision TEXT,purpose_revision TEXT);
  """)
  self.add_root('root','An account area')
  self.check()
 def add_root(self,id,name,state='collecting',account='personal'):
  self.db.execute('INSERT INTO tag_concepts VALUES(?,?,?,?,?,?,?)',(id,account,'root',name,'A durable membership boundary',state,id+'-category' if state=='published' else None))
  for n in range(3):
   msg=id+str(n)
   self.db.execute('INSERT INTO messages VALUES(?,?,?,?,?)',(account,msg,'Current subject','Sender','["INBOX"]'))
   self.db.execute('INSERT INTO message_content_state VALUES(?,?,?,?)',(account,msg,'complete','body'))
   self.db.execute('INSERT INTO message_category_assignments VALUES(?,?,?)',(account,msg,'automatic'))
   self.db.execute('INSERT INTO tag_analyses VALUES(?,?,?,?,?,?,?,?,?,?,?)',(id,None,account,msg,'review',VERSION,0,'body','Current subject','Sender','{}'))
 def root(self):return self.db.execute("SELECT * FROM tag_concepts WHERE id='root'").fetchone()
 def check(self):
  context=policy.comparison_context(self.db,'personal');root=next(r for r in context['roots'] if r['id']=='root')
  self.db.execute("DELETE FROM tag_root_scope_checks WHERE root_id='root'")
  self.db.execute('INSERT INTO tag_root_scope_checks VALUES(?,?,?,?,?,?,?)',('personal','review','root',1,policy.definition(root),policy.peer_revision(context,'root'),policy.purpose_revision(root)))
 def test_current_comparison_allows_publication(self):self.assertTrue(policy.reviewed(self.db,'personal',self.root()))
 def test_new_supported_peer_blocks_old_positive_check_until_fresh_comparison(self):
  self.add_root('peer','Another area')
  self.assertFalse(policy.reviewed(self.db,'personal',self.root()))
  self.check();self.assertTrue(policy.reviewed(self.db,'personal',self.root()))
 def test_changed_member_purpose_blocks_old_positive_check(self):
  self.db.execute("UPDATE tag_analyses SET purpose_id='another-purpose' WHERE message_id='root0'")
  self.assertFalse(policy.reviewed(self.db,'personal',self.root()))
 def test_foreign_account_peer_does_not_invalidate_this_account(self):
  self.add_root('foreign','Another area',account='university')
  self.assertTrue(policy.reviewed(self.db,'personal',self.root()))
 def test_changed_published_definition_blocks_old_positive_check(self):
  self.add_root('peer','Another area',state='published');self.check()
  self.db.execute("UPDATE tag_concepts SET scope='Changed boundary' WHERE id='peer'")
  self.assertFalse(policy.reviewed(self.db,'personal',self.root()))
 def test_merge_reader_sees_published_parent_outside_sources(self):
  self.add_root('parent','Existing broad parent',state='published')
  peers=merges.published_peers(self.db,'personal',['root'])
  row={'roots':[{'id':'root','name':'Draft','scope':'A child purpose','members':[{'message_id':'root0','intent':'Current purpose'}]}],'plan':{'merge_scope':'Combined child purposes'},'existing_roots':peers}
  data,_,_=request(row)
  self.assertEqual(data['existing_roots'][0]['id'],'parent')
  self.assertEqual(data['existing_roots'][0]['scope'],'A durable membership boundary')

if __name__=='__main__':unittest.main()
