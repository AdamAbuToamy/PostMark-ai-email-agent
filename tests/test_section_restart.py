import json,time,unittest
import test_section_layout as fixture
from email_agent.infrastructure.database.section_restart_store import SectionRestartStore

class SectionRestartTests(unittest.TestCase):
    def setUp(self):
        self.case=fixture.SectionLayoutTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
        self.store=self.case.store;self.restart=SectionRestartStore(self.store)
    def state(self):
        with self.store.connect() as d:
            return dict(messages=[tuple(r) for r in d.execute('SELECT * FROM messages ORDER BY account_id,message_id')],local=[tuple(r) for r in d.execute('SELECT * FROM local_message_state ORDER BY account_id,message_id')],review=self.store.rebuild('personal'))
    def test_restart_preserves_roots_mail_new_done_and_current_root_proofs(self):
        before=self.state();result=self.restart.start('personal','test-request')
        self.assertEqual(result['messages'],4);self.assertEqual(set(result['archived_sections']),{self.case.old,self.case.leaf})
        self.assertEqual(before,self.state())
        self.assertEqual({r['decision']['category_id'] for r in self.store.snapshot('personal')},{self.case.root})
        self.assertTrue(all(self.store.frame_fit_verified(r,r['semantic']) for r in self.store.snapshot('personal')))
        catalog=self.store.model_catalog('personal',include_observed=False)
        self.assertFalse(any(c.get('kind')=='section' for c in catalog))
        self.assertEqual(self.store.section_planning_batch('personal')[0],self.case.root)
        self.assertTrue(self.restart.start('personal','test-request')['already_started'])
        self.assertEqual(self.store.cache('section-restart-epoch:personal'),'test-request')
        self.restart.start('personal','another-explicit-request')
        self.assertEqual(self.store.cache('section-restart-epoch:personal'),'another-explicit-request')
        self.assertEqual(next(c for c in self.store.section_planning_catalog('personal') if c['id']==self.case.root)['planning_epoch'],'another-explicit-request')
        self.assertEqual({r['decision']['category_id'] for r in self.store.snapshot('personal')},{self.case.root})
    def test_busy_work_prevents_any_reset(self):
        with self.store.connect() as d,d:d.execute("UPDATE hybrid_tasks SET lease=? WHERE account_id='personal'",(time.time()+120,))
        before=[r['decision'] for r in self.store.snapshot('personal')]
        with self.assertRaisesRegex(ValueError,'Active work'):self.restart.start('personal','busy')
        self.assertEqual(before,[r['decision'] for r in self.store.snapshot('personal')])
        self.assertIn(self.case.leaf,{c['id'] for c in self.store.catalog('personal')})
    def test_manual_assignments_keep_their_section_and_ancestors(self):
        with self.store.connect() as d,d:d.execute("UPDATE message_category_assignments SET source='manual' WHERE message_id='personal-0'")
        result=self.restart.start('personal','manual')
        self.assertEqual(result['messages'],0);self.assertEqual(result['archived_sections'],[])
        self.assertEqual(self.store.message_row('personal','personal-0')['decision']['source'],'manual')
        self.assertIn(self.case.leaf,{c['id'] for c in self.store.catalog('personal')})
    def test_missing_root_evidence_aborts_and_preserves_history(self):
        with self.store.connect() as d,d:
            r=d.execute("SELECT payload FROM semantic_frames WHERE message_id='personal-0'").fetchone();v=json.loads(r[0]);v['semantic_fit']={};v['navigation_fits']={}
            d.execute("UPDATE semantic_frames SET payload=? WHERE message_id='personal-0'",(json.dumps(v),))
        with self.assertRaisesRegex(ValueError,'root evidence'):self.restart.start('personal','unverified')
        self.assertIn(self.case.leaf,{c['id'] for c in self.store.catalog('personal')})
