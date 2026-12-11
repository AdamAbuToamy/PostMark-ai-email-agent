import asyncio,unittest
from email_agent.application.worker_supervision import supervise,maintain_accounts

class SupervisionTests(unittest.IsolatedAsyncioTestCase):
 async def test_worker_exception_recovers_and_cancellation_stops_without_duplicate(self):
  health={};ready=asyncio.Event();calls=0
  async def work():
   nonlocal calls
   calls+=1
   if calls==1:raise RuntimeError('private detail must not be logged')
   ready.set();await asyncio.Event().wait()
  task=asyncio.create_task(supervise('fixture',work,health,.01))
  await asyncio.wait_for(ready.wait(),1);await asyncio.sleep(.03)
  self.assertEqual(calls,2);self.assertEqual(health['fixture']['restarts'],1)
  self.assertEqual(health['fixture']['last_error_type'],'RuntimeError')
  task.cancel()
  with self.assertRaises(asyncio.CancelledError):await task
  self.assertEqual(health['fixture']['state'],'stopped')
 async def test_unexpected_exit_restarts_but_a_slow_live_worker_is_not_restarted(self):
  health={};ready=asyncio.Event();calls=0
  async def work():
   nonlocal calls
   calls+=1
   if calls==1:return
   ready.set();await asyncio.Event().wait()
  task=asyncio.create_task(supervise('fixture',work,health,.01))
  await asyncio.wait_for(ready.wait(),1);await asyncio.sleep(.03)
  self.assertEqual(calls,2);self.assertEqual(health['fixture']['last_error_type'],'UnexpectedExit')
  task.cancel()
  with self.assertRaises(asyncio.CancelledError):await task
 async def test_one_account_failure_does_not_suppress_other_actions_or_accounts(self):
  calls=[];errors=[]
  def recover(account):
   calls.append((account,'restore'))
   if account=='personal':raise RuntimeError('synthetic quota read failure')
  def cleanup(account):calls.append((account,'trash'))
  await maintain_accounts(['personal','university'],[('restore',recover),('trash',cleanup)],lambda *error:errors.append(error))
  self.assertEqual(calls,[('personal','restore'),('personal','trash'),('university','restore'),('university','trash')])
  self.assertEqual(errors,[('personal','restore','RuntimeError')])
