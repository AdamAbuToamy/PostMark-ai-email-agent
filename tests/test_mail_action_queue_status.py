import time,unittest
from unittest.mock import Mock
from email_agent.infrastructure.database.mail_action_queue_status import MailActionQueueStatus
from email_agent.infrastructure.database.cleanup_store import SQLiteCleanupStore
from email_agent.infrastructure.database.continuous_store import ContinuousStore
from email_agent.application.hybrid_ai import ModelCapability
import test_mail_recovery as fixture

class MailQueueTests(unittest.TestCase):
 def setUp(self):
  self.f=fixture.MailRecoveryTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  semantic=self.f.f.semantic
  SQLiteCleanupStore(semantic.path,semantic.path.parent/'events.db')
  work=ContinuousStore(semantic.path,self.f.f.messages);work.initialize();work.configure('personal',True)
  self.registry=Mock();self.models=[ModelCapability('zai','model-a',128000,free=True,validated=True,structured=True),ModelCapability('groq','model-b',128000,free=True,validated=True,structured=True)]
  self.registry.candidates.return_value=self.models;self.registry.healthy.return_value=True;self.registry.capacity.return_value=True
  self.reader=MailActionQueueStatus(semantic,self.f.store,self.registry)
 def test_ready_recovery_does_not_wait_for_ai_quota_and_status_never_moves_mail(self):
  self.registry.healthy.return_value=False
  result=self.reader.read('personal')
  self.assertEqual(result['review']['state'],'waiting_provider');self.assertIsNone(result['review']['next_attempt_at'])
  self.assertEqual(result['restore']['queued'],1);self.assertEqual(result['restore']['state'],'queued')
  self.assertIsNone(result['daily_review_cap']);self.f.remote.apply.assert_not_called()
 def test_earliest_real_eligible_provider_cooldown_is_used(self):
  now=time.time();self.registry.healthy.return_value=False
  with self.f.f.semantic.connect() as db,db:
   for model,delay in zip(self.models,[600,300]):db.execute('INSERT OR REPLACE INTO hybrid_health VALUES(?,?,1,?,0,?)',(model.provider,model.model,now+delay,'provider_rate_limited'))
  value=self.reader.read('personal')['review']
  self.assertEqual(value['state'],'waiting_provider');self.assertEqual(value['next_attempt_at'],now+300)
 def test_paid_or_unauthorized_gemini_is_not_a_free_fallback(self):
  self.registry.candidates.return_value=[ModelCapability('gemini','not-for-safety-review',128000,free=True,validated=True,structured=True)]
  self.assertEqual(self.reader.read('personal')['review']['state'],'waiting_provider')
 def test_busy_provider_does_not_invent_a_quota_reset_time(self):
  self.registry.capacity.return_value=False
  value=self.reader.read('personal')['review'];self.assertEqual(value['state'],'busy');self.assertIsNone(value['next_attempt_at'])
