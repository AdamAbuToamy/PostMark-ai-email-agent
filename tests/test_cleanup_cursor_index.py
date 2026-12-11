import unittest,sqlite3
from contextlib import closing
from test_batch3 import Base
from email_agent.infrastructure.database.cleanup_store import SQLiteCleanupStore
class CleanupCursorIndexTests(Base):
 def test_incremental_cleanup_uses_account_cursor_without_sorting_entire_history(self):
  SQLiteCleanupStore(self.messages.database_path,self.root/'data/worker_state.db')
  with closing(sqlite3.connect(self.messages.database_path)) as db:
   plan=db.execute('explain query plan select id,message_id from classification_audit where account_id=? and id>? order by id limit ?',('personal',0,100)).fetchall()
   text=' '.join(str(r) for r in plan)
   self.assertIn('classification_cleanup_cursor',text);self.assertNotIn('TEMP B-TREE',text)
if __name__=='__main__':unittest.main()
