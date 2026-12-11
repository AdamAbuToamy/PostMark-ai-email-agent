"""Task-qualified fallback must complete without spending a turn on one provider."""
import unittest
from unittest.mock import Mock, patch

from email_agent.application.hybrid_ai import HybridInference, InferenceResult, ModelCapability
from email_agent.application.model_errors import ModelFailure
from email_agent.application.semantic_fit import SemanticFitService, SCOPE_SYSTEM, FIT_SYSTEM


class VerifierFailoverTests(unittest.TestCase):
    def build(self, errors):
        models=[ModelCapability(p,"fixture",64000,latency=1) for p in ("first","second","unqualified")]
        work=Mock();work.candidates.return_value=models
        work.semantic_scope_qualified.side_effect=lambda m,l:m.provider!="unqualified"
        work.semantic_fit_qualified.side_effect=lambda m,l:m.provider!="unqualified"
        work.saved_result.return_value=None;work.reserve.side_effect=range(1,10)
        providers={p:Mock() for p in ("first","second","unqualified")}
        providers["first"].analyze.side_effect=errors
        providers["second"].analyze.return_value=InferenceResult("{}","second","fixture",{},.01)
        inference=HybridInference(work,providers.__getitem__)
        def options(account,key,language,bound,preference="auto",complexity="routine",excluded=(),**kwargs):
            return [m for m in models if (m.provider,m.model) not in excluded]
        inference.options=options
        store=Mock();store.verification_rejections.return_value=[]
        return SemanticFitService(work,store,inference),work,providers

    def test_quota_and_service_failure_use_next_qualified_provider_for_both_roles(self):
        for system in (SCOPE_SYSTEM,FIT_SYSTEM):
            for state,status in (("provider_rate_limited",429),("provider_unavailable",503),("provider_budget_exhausted",402)):
                with self.subTest(role=system[:20],state=state):
                    service,work,providers=self.build(ModelFailure(state,"Fixture",status))
                    result,model=service._run("university","fixture",[],system,{}, {},("en",),60)
                    self.assertEqual(model.provider,"second")
                    providers["unqualified"].analyze.assert_not_called()
                    self.assertEqual([c.args[1] for c in work.finish.call_args_list],["failed","done"])

    def test_slow_first_provider_leaves_time_for_qualified_fallback(self):
        clock=[0.0]
        service,work,providers=self.build(None)
        def timeout(*args,timeout,**kwargs):
            clock[0]+=timeout
            raise TimeoutError("Fixture stalled connection")
        providers["first"].analyze.side_effect=timeout
        with patch("email_agent.application.hybrid_ai.time.monotonic",side_effect=lambda:clock[0]):
            result,model=service._run("university","fixture",[],SCOPE_SYSTEM,{}, {},("en",),60)
        self.assertEqual(model.provider,"second")
        self.assertLess(providers["first"].analyze.call_args.kwargs["timeout"],60)
        self.assertGreater(providers["second"].analyze.call_args.kwargs["timeout"],0)

    def test_single_provider_keeps_the_whole_request_deadline(self):
        service,work,providers=self.build(None)
        work.semantic_scope_qualified.side_effect=lambda m,l:m.provider=="second"
        with patch("email_agent.application.hybrid_ai.time.monotonic",return_value=0):
            service._run("university","fixture",[],SCOPE_SYSTEM,{}, {},("en",),60)
        self.assertEqual(providers["second"].analyze.call_args.kwargs["timeout"],60)
        providers["first"].analyze.assert_not_called()

    def test_payment_required_preserves_a_specific_billing_failure(self):
        from email_agent.application.model_errors import classify_error
        error=RuntimeError('Fixture provider budget exhausted');error.status_code=402
        failure=classify_error(error)
        self.assertEqual(failure.state,'provider_budget_exhausted')
        self.assertEqual(failure.http_status,402)
