"""Synthetic scope and timeout contracts: no live Gmail, LLM or website calls."""
import base64
import io
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from email_agent.infrastructure.http.website_browser import (
    PlaywrightUnsubscribeBrowser, _Session, form_scope)
from email_agent.infrastructure.gmail.client import GmailClient

FIXTURE = json.loads((Path(__file__).parent / "fixtures/website_action_scope.json").read_text())


def body(case):
    return (case.get("raw") or json.dumps(case["payload"])).encode()


class WebsiteScopeGoldenTests(unittest.TestCase):
    def test_independent_allow_deny_oracle(self):
        for case in FIXTURE["cases"]:
            with self.subTest(case=case["id"], allowed=case["allowed"]):
                args = ("/preferences", {"content-type":"application/json"}, body(case))
                if case["allowed"]:
                    form_scope(*args, recipient_email=FIXTURE["recipient"])
                else:
                    with self.assertRaises(ValueError):
                        form_scope(*args, recipient_email=FIXTURE["recipient"])

    def test_malformed_json_and_nonfinite_values_fail_closed(self):
        for raw in (b"{", b"[]", b"null", b'{"x":Infinity}',
                    b'{"x":-Infinity}', b'{"x":null}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                form_scope("/preferences", {"content-type":"application/json"}, raw)

    def test_urlencoded_recipient_and_all_scope_stay_protected(self):
        headers={"content-type":"application/x-www-form-urlencoded"}
        for raw in (b"email=other%40example.test", b"email=personal%40example.test&email=other%40example.test", b"list=all"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                form_scope("/preferences",headers,raw,recipient_email=FIXTURE["recipient"])
        form_scope("/preferences",headers,b"email=personal%40example.test&action=unsubscribe",
                   recipient_email=FIXTURE["recipient"])

    def _broker(self, case):
        transport=Mock()
        transport.fetch.return_value={"status":200,"headers":{},"body":""}
        runner=PlaywrightUnsubscribeBrowser(Path(__file__).parents[1],transport)
        process=Mock()
        process.stdin=io.BytesIO()
        process.stdout.fileno.return_value=123
        selector=Mock()
        selector.select.return_value=[True]
        session=_Session(process,selector,dict(
            url="https://letters.example.test/preferences",
            recipient_email=FIXTURE["recipient"]))
        request=dict(type="request",seq=1,url=session.scope["url"],
            method="POST",approved_action=True,
            headers={"content-type":"application/json"},
            body=base64.b64encode(body(case)).decode())
        events=[]
        with patch("email_agent.infrastructure.http.website_browser.os.read",
                   side_effect=[(json.dumps(request)+chr(10)).encode(), b""]), \
             patch.object(runner,"_close"):
            runner._drive(session,{"type":"start"},lambda event,detail:events.append(event))
        reply=json.loads(process.stdin.getvalue().splitlines()[-1])
        return transport,session,events,reply

    def test_broker_blocks_every_unsafe_form_before_transport_dispatch(self):
        for case in FIXTURE["cases"]:
            if case["allowed"]: continue
            with self.subTest(case=case["id"]):
                transport,session,events,reply=self._broker(case)
                transport.fetch.assert_not_called()
                self.assertFalse(session.final_attempted)
                self.assertNotIn("website_final_request_started",events)
                self.assertFalse(reply["cancellation_attempted"])

    def test_broker_preserves_valid_flat_forms_and_observed_response(self):
        for case in FIXTURE["cases"]:
            if not case["allowed"]: continue
            with self.subTest(case=case["id"]):
                transport,session,events,reply=self._broker(case)
                transport.fetch.assert_called_once()
                self.assertEqual(transport.fetch.call_args.args[1],"POST")
                self.assertTrue(session.final_attempted)
                self.assertIn("website_final_response_observed",events)
                self.assertTrue(reply["cancellation_attempted"])


class GmailTimeoutContractTests(unittest.TestCase):
    def test_configured_timeout_reaches_ordinary_http_transport(self):
        with patch("email_agent.infrastructure.gmail.client.httplib2.Http") as http, \
             patch("email_agent.infrastructure.gmail.client.AuthorizedHttp"), \
             patch("email_agent.infrastructure.gmail.client.build"):
            GmailClient(Mock(),timeout=7)
        http.assert_called_once_with(timeout=7)

    def test_counted_transport_retains_timeout_and_wire_budget(self):
        credentials=Mock()
        credentials.token="synthetic-token"
        credentials.scopes=["readonly-fixture"]
        reserve=Mock()
        with patch("email_agent.infrastructure.gmail.bounded_http.BudgetHTTP") as http, \
             patch("email_agent.infrastructure.gmail.client.Credentials"), \
             patch("email_agent.infrastructure.gmail.client.AuthorizedHttp"), \
             patch("email_agent.infrastructure.gmail.client.build"):
            GmailClient(credentials,before_attempt=reserve,timeout=9)
        http.assert_called_once_with(reserve,timeout=9)


    def test_invalid_timeout_never_constructs_network_transport(self):
        for timeout in (None,True,0,-1,float("nan"),float("inf")):
            with self.subTest(timeout=timeout), \
                 patch("email_agent.infrastructure.gmail.client.httplib2.Http") as http:
                with self.assertRaises(ValueError):
                    GmailClient(Mock(),timeout=timeout)
                http.assert_not_called()
