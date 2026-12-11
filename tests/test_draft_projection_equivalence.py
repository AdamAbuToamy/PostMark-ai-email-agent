import ast,json,sqlite3,unittest
from pathlib import Path
ROOT=next(p for p in Path(__file__).resolve().parents if (p/'src/email_agent').is_dir())
class DraftProjectionTests(unittest.TestCase):
 def test_projected_draft_metadata_matches_original_across_accounts_reviews_and_statuses(self):
  source=(ROOT/'src/email_agent/infrastructure/database/root_consolidation_store.py').read_text();strings=[n.value for n in ast.walk(ast.parse(source)) if isinstance(n,ast.Constant) and isinstance(n.value,str)]
  ddl=next(s for s in strings if s.startswith('CREATE INDEX IF NOT EXISTS root_creation_draft_lookup'))
  query=next(s for s in strings if s.startswith("SELECT json_extract(payload,'$.tag_path') tag_path"))
  with sqlite3.connect(':memory:') as d:
   d.execute('create table semantic_taxonomy_proposals(account_id,status,payload)')
   for a in ('personal','university'):
    for status in ('applied','approved','suggested','dismissed'):
     for review in ('current','previous',None):
      for path in ([],['root'],['root','section']):
       p={'action':'create','source':'tag_pipeline','review_id':review,'tag_path':path,'unrelated_assignments':[{'message_id':str(i)} for i in range(20)]}
       d.execute('insert into semantic_taxonomy_proposals values(?,?,?)',(a,status,json.dumps(p)))
   d.execute(ddl)
   for a in ('personal','university'):
    for review in ('current','previous',None):
     original=[p['tag_path'] for (raw,) in d.execute("select payload from semantic_taxonomy_proposals where account_id=? and status in ('approved','applied') and json_extract(payload,'$.action')='create' and json_extract(payload,'$.source')='tag_pipeline'",(a,)) if (p:=json.loads(raw)).get('review_id')==review]
     actual=[json.loads(raw or '[]') for (raw,) in d.execute(query,(a,review))]
     self.assertEqual(sorted(original),sorted(actual))
     plan=str(d.execute('explain query plan '+query,(a,review)).fetchall());self.assertIn('root_creation_draft_lookup',plan)
if __name__=='__main__':unittest.main()
