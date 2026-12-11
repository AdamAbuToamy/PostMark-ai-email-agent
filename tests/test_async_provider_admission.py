import asyncio,threading,unittest
from types import SimpleNamespace
from email_agent.application.worker_scheduling import provider_account_ready
class AsyncAdmissionTests(unittest.IsolatedAsyncioTestCase):
 async def test_slow_sqlite_gate_does_not_block_http_loop_and_preserves_result(self):
  entered=threading.Event();release=threading.Event();seen=[]
  def enabled(account):seen.append(account);entered.set();release.wait(3);return True
  automation=SimpleNamespace(enabled=enabled);registry=SimpleNamespace(candidates=lambda account:[SimpleNamespace(provider='fixture',model='model')],healthy=lambda *args:True)
  task=asyncio.create_task(provider_account_ready(automation,registry,'personal','fixture'))
  try:
   for _ in range(100):
    if entered.is_set():break
    await asyncio.sleep(.005)
   self.assertTrue(entered.is_set());self.assertFalse(task.done())
   async def health():return 'healthy'
   self.assertEqual(await asyncio.wait_for(health(),.2),'healthy')
  finally:release.set()
  self.assertTrue(await task);self.assertEqual(seen,['personal'])
 async def test_disabled_account_never_checks_or_runs_provider(self):
  def unexpected(*args):raise AssertionError('No provider work without account consent')
  self.assertFalse(await provider_account_ready(SimpleNamespace(enabled=lambda _:False),SimpleNamespace(candidates=unexpected),'university','fixture'))
if __name__=='__main__':unittest.main()
