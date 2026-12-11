"""Primary, metadata and taxonomy use the same provider-bound candidate selector."""
import time,unittest
from dataclasses import replace
from unittest.mock import Mock
import test_hybrid_ai as fixture
from email_agent.application.hybrid_ai import HybridInference

class ProviderOptionsTests(unittest.TestCase):
    setUp=fixture.HybridTests.setUp
    cap=fixture.HybridTests.cap
    def test_provider_lane_cannot_be_starved_by_higher_ranked_foreign_model(self):
        self.cap('gemini',.99);second=self.cap('mistral',.95)
        for row in self.hybrid.models():
            from email_agent.application.hybrid_ai import ModelCapability
            model=ModelCapability(**row['payload'])
            self.hybrid.register(replace(model,workflow_quality={'en':1},task_quality={'en':{'document':1,'taxonomy':1}}),time.time()+86400)
        inference=HybridInference(self.hybrid,Mock())
        for task in ['routine','document','workflow','taxonomy']:
            with self.subTest(task=task):
                self.assertEqual(inference.options('personal','fixture','en',100,complexity=task)[0].provider,'gemini')
                self.assertEqual([m.provider for m in inference.options('personal','fixture','en',100,complexity=task,provider='mistral')],['mistral'])
                self.assertEqual(inference.options('university','fixture','en',100,complexity=task,provider='mistral'),[])
                self.assertEqual(inference.options('personal','fixture','en',100,complexity=task,provider='mistral',excluded=[('mistral',second.model)]),[])
