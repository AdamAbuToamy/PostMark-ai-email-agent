"""Resume only a persisted, user-authorized storage-migration drain at startup."""
import json,sqlite3,os
from pathlib import Path
from contextlib import closing

def resume_storage_drain(root:Path)->bool:
 marker=root/'.runtime/storage-drain.json'
 if not marker.exists():return False
 value=json.loads(marker.read_text(encoding='utf-8'));accounts=value.get('account_enabled')
 if value.get('kind')!='storage-relocation-v1' or not isinstance(accounts,dict) or set(accounts)-{'personal','university'} or any(type(v)is not bool for v in accounts.values()) or not isinstance(value.get('operation'),str):raise ValueError('Invalid storage migration drain')
 with closing(sqlite3.connect(root/'data/email_agent.db',timeout=10)) as d,d:
  d.execute('BEGIN IMMEDIATE')
  for account,enabled in accounts.items():
   d.execute('UPDATE automation_accounts SET enabled=? WHERE account_id=?',(int(enabled),account))
   d.execute("INSERT INTO automation_events(account_id,stage,status,reason) VALUES(?,'storage_migration','resumed',?)",(account,value['operation']))
  d.execute('DELETE FROM tag_batch_leases WHERE owner=?',(value['operation'],))
 os.replace(marker,marker.with_name('storage-drain.completed.json'))
 return True
