import asyncio,json,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from fastapi import FastAPI
from email_agent.api.canonical_taxonomy import register_canonical_taxonomy
class ApprovalResponseTests(unittest.IsolatedAsyncioTestCase):
 async def test_saved_approval_response_precedes_slow_background_publication(self):
  app=FastAPI();entered=threading.Event();release=threading.Event()
  def publish(account):entered.set();release.wait(3);return {'results':[]}
  organizer=SimpleNamespace(store=Mock(),decide=Mock(return_value={'status':'approved','queued':True,'publication_pending':True,'publication_verified':False}),publish_approved=publish)
  app.state.semantic_organizer=organizer
  with patch('email_agent.api.canonical_taxonomy.SQLiteCanonicalTaxonomyStore'),patch('email_agent.infrastructure.database.domain_record_store.SQLiteDomainRecords'):
   register_canonical_taxonomy(app,SimpleNamespace(database_path=Path('unused-fixture.db')),Path('unused-categories.db'))
  body=json.dumps({'items':[{'id':'fixture','fingerprint':'a'*64}],'approved':True,'confirmed':True,'enqueue':True}).encode();sent=[];delivered=asyncio.Event();received=False
  async def receive():
   nonlocal received
   if not received:received=True;return {'type':'http.request','body':body,'more_body':False}
   await asyncio.sleep(10);return {'type':'http.disconnect'}
  async def send(message):
   sent.append(message)
   if message['type']=='http.response.body':delivered.set()
  scope={'type':'http','asgi':{'version':'3.0'},'http_version':'1.1','method':'POST','scheme':'http','path':'/api/taxonomy/personal/proposals/decide','raw_path':b'/api/taxonomy/personal/proposals/decide','query_string':b'','root_path':'','headers':[(b'content-type',b'application/json'),(b'x-email-agent-action',b'message-management')],'client':('127.0.0.1',55555),'server':('127.0.0.1',8000)}
  task=asyncio.create_task(app(scope,receive,send))
  try:
   await asyncio.wait_for(delivered.wait(),2)
   self.assertEqual(next(x['status'] for x in sent if x['type']=='http.response.start'),200)
   self.assertTrue(json.loads(next(x['body'] for x in sent if x['type']=='http.response.body'))['results'][0]['queued'])
   self.assertTrue(await asyncio.to_thread(entered.wait,1));self.assertFalse(task.done())
  finally:release.set();await task
  organizer.decide.assert_called_once_with('personal','fixture','a'*64,True,enqueue=True)
if __name__=='__main__':unittest.main()
