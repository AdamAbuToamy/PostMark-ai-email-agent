"""Shared desktop/web populations and truthful account-scoped execution states."""
import json,time,unittest
import test_control_center as fixture
from email_agent.application.control_center import organization_state

class DesktopContractTests(unittest.TestCase):
    setUp=fixture.ControlCenterTests.setUp
    api=fixture.ControlCenterTests.api
    add=fixture.ControlCenterTests.add
    def test_other_and_ai_wait_are_not_inbox_counts_or_discovery(self):
        api=self.api();base=api.get('/api/control/personal').json()
        self.add('other-body','Synthetic independent purpose')
        self.messages.record_search_content('personal','other-body','Independent complete message.',complete=True)
        self.add('other-missing','Synthetic missing content')
        with self.app.state.hybrid_store.connect() as db:
            db.execute("UPDATE message_category_assignments SET category_id='other' WHERE account_id='personal' AND message_id IN ('other-body','other-missing')")
            db.execute("INSERT INTO history_observations VALUES('personal','discovered-not-indexed',0)")
        d=api.get('/api/control/personal').json();p=d['progress']
        self.assertEqual(p['total'],base['progress']['total']+3)
        self.assertEqual(p['remaining_other'],base['progress']['remaining_other']+2)
        self.assertEqual(p['waiting_ai'],base['progress']['waiting_ai']+1)
        self.assertEqual(p['waiting_gmail'],base['progress']['waiting_gmail']+2)
        self.assertEqual(sum(p[k] for k in ['organized','waiting_ai','waiting_gmail','failed_blocked']),p['total'])
        self.assertNotEqual(p['remaining_other'],p['total'])
        self.assertIsNone(d['latest_verified_classification'])
    def test_processing_is_account_scoped_and_lease_expiry_clears_it(self):
        api=self.api();store=self.app.state.hybrid_store
        with store.connect() as db:
            id=db.execute("INSERT INTO hybrid_attempts(account_id,provider,model,task_key,created_at,lease_until) VALUES('university','gemini','fixture','mail',?,?)",(time.time(),time.time()+120)).lastrowid
        self.assertEqual(api.get('/api/control/personal?activity_only=true').json()['active'],[])
        active=api.get('/api/control/university?activity_only=true').json()
        self.assertEqual(active['state'],'Processing');self.assertEqual(len(active['active']),1)
        with store.connect() as db:db.execute('UPDATE hybrid_attempts SET lease_until=? WHERE id=?',(time.time()-1,id))
        self.assertEqual(api.get('/api/control/university?activity_only=true').json()['active'],[])
    def test_states_distinguish_capacity_memory_pause_idle_and_real_execution(self):
        cases=[(True,[],5,{'ready':2},'Queued'),(True,[],5,{'provider_cooldown':5},'Rate limited'),(True,[],5,{'local_resource_pressure':5},'Memory constrained'),(False,[],5,{},'Paused'),(True,[],0,{},'Idle'),(True,[{}],5,{'provider_cooldown':5},'Processing')]
        for enabled,active,n,reasons,expected in cases:
            with self.subTest(expected=expected):self.assertEqual(organization_state(enabled,active,n,reasons),expected)
    def test_desktop_provider_toggle_preserves_endpoint_trust_and_refreshes_shared_status(self):
        api=self.api();store=self.app.state.hybrid_store
        store.configure('ollama',True,'http://127.0.0.1:11434',True)
        self.assertTrue(api.get('/api/control/personal').json()['engine']['local_enabled'])
        response=api.post('/api/hybrid/personal/providers/ollama',headers=self.headers,json={'enabled':False})
        self.assertEqual(response.status_code,200,response.text)
        self.assertFalse(api.get('/api/control/personal').json()['engine']['local_enabled'])
        self.assertTrue(store.provider('ollama')['trust_lan']);self.assertEqual(store.provider('ollama')['endpoint'],'http://127.0.0.1:11434')
        self.assertEqual(api.post('/api/hybrid/personal/providers/ollama',json={'enabled':True}).status_code,403)
    def test_desktop_account_pause_is_immediate_and_does_not_expand_other_account(self):
        api=self.api();before=api.get('/api/control/university').json()['engine']['local_policy']['enabled']
        api.get('/api/control/personal')
        r=api.post('/api/organizer/personal/local-policy',headers=self.headers,json={'enabled':False,'approved':False});self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(api.get('/api/control/personal').json()['engine']['local_policy']['enabled'])
        self.assertEqual(api.get('/api/control/university').json()['engine']['local_policy']['enabled'],before)
