import unittest
from unittest.mock import Mock,patch
from email_agent.infrastructure.ai.hybrid_providers import LocalModelProvider
from email_agent.application.hybrid_ai import ModelCapability
from email_agent.application.semantic_mail import SYSTEM,SCHEMA

class LocalCPUBudgetTests(unittest.TestCase):
    def test_local_cpu_threads_are_bounded_without_shrinking_context_or_output(self):
        provider=LocalModelProvider();provider.http=Mock();provider.http.request.side_effect=[{'model_info':{'general.architecture':'qwen'}},{'done':True,'model':'fixture','message':{'content':'{}'}}]
        with patch('email_agent.infrastructure.ai.resource_monitor.resources.snapshot',return_value={'linux_available_bytes':6*1024**3}):
            provider.analyze(ModelCapability('ollama','fixture',16384),SYSTEM,{'messages':[{'id':'m0'}],'catalog':[]},SCHEMA)
        options=provider.http.request.call_args.args[1]['options'];self.assertEqual(options['num_thread'],2);self.assertEqual(options['num_ctx'],16384);self.assertEqual(options['num_predict'],2048)
