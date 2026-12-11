"""Restart exited workers, never duplicate or cancel live Gmail/AI operations."""
import asyncio
import time

async def supervise(name,factory,health,retry_seconds=5):
 if retry_seconds<=0:raise ValueError('A positive retry delay is required')
 record=health.setdefault(name,dict(restarts=0,last_error_type=None))
 try:
  while True:
   record.update(state='running',started_at=time.time(),heartbeat_at=time.time())
   try:
    await factory()
    record['last_error_type']='UnexpectedExit'
   except asyncio.CancelledError:raise
   except Exception as exc:record['last_error_type']=type(exc).__name__
   record.update(state='retrying',heartbeat_at=time.time(),restarts=record['restarts']+1)
   await asyncio.sleep(retry_seconds)
 finally:record.update(state='stopped',heartbeat_at=time.time())

async def maintain_accounts(accounts,operations,on_error):
 """An account or diagnostic failure never suppresses another Gmail action."""
 for account in accounts:
  for name,operation in operations:
   try:await asyncio.to_thread(operation,account)
   except asyncio.CancelledError:raise
   except Exception as exc:on_error(account,name,type(exc).__name__)
