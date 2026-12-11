"""Bounded chat inference through the existing authorized hybrid registry."""
import hashlib
import json
import time
import uuid
from dataclasses import replace

from email_agent.application.hybrid_ai import ModelRouter, message_languages
from email_agent.application.chat import TOOLS, validate_tool
from email_agent.application.model_errors import ModelFailure, classify_error

SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "calls": {"type": "array", "maxItems": 4, "items": {
            "type": "object", "properties": {
                "tool": {"type": "string", "enum": list(TOOLS)}, "args_json": {"type": "string"}},
            "required": ["tool", "args_json"], "additionalProperties": False}},
        "continue": {"type": "boolean"}},
    "required": ["reply", "calls", "continue"], "additionalProperties": False}


class HybridChatModel:
    """One turn owns at most three provider attempts, including failovers."""
    def __init__(self, registry, providers, account, *, clock=time.monotonic):
        self.registry, self.providers, self.account = registry, providers, account
        self.clock = clock
        self.active = lambda: True
        self.remaining = 3
        self.routes = []
        self.model_name = "hybrid"
        self.turn = uuid.uuid4().hex
        self.deadline = self.clock() + 20

    def status(self):
        return {"provider_managed_chat": True}

    def reserve(self, account, purpose):
        return account == self.account and self.remaining > 0

    def close(self):
        self.active = lambda: False

    def generate_agent(self, system, data):
        system = system.replace("calls:[{tool:string,args:object}]", "calls:[{tool:string,args_json:string}]")
        system += "\nWire format: each call has tool and args_json (a JSON-encoded arguments object), not args. Return all schema fields."
        bound = len((system + json.dumps(data, ensure_ascii=False) + json.dumps(SCHEMA)).encode()) + 512
        models = ModelRouter(self.registry).select(
            self.account, message_languages(data["user_request"]), bound,
            preference=getattr(self.registry, "preference", lambda account: "auto")(self.account), include_busy=True)
        models.sort(key=lambda model: model.latency)
        deadline = self.deadline
        ids = set(data.get("selected_message_ids", []))
        for turn in [*data.get("conversation", []), {"results": data.get("tool_observations", [])}]:
            for result in turn.get("results", []):
                ids.update(row["message_id"] for row in result.get("messages", []))
                if "message_details" in result:
                    ids.add(result["message_details"]["message_id"])
        key = "chat:" + self.turn + ":" + hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        attempted = set()
        last_reason = None
        while self.remaining > 0 and self.clock() < deadline and self.active():
            eligible = [m for m in models if (m.provider, m.model) not in attempted]
            if not eligible:
                break
            selected = None
            for model in eligible:
                reason = getattr(self.registry, "capacity_reason", lambda provider: None)(model.provider)
                if reason:
                    last_reason = reason
                    continue
                try:
                    attempt = self.registry.reserve(self.account, model, key, sorted(ids), bound, min(1600, model.output_limit))
                except ValueError:
                    # A competing worker can acquire the slot after preflight.
                    reason = getattr(self.registry, "capacity_reason", lambda provider: None)(model.provider)
                    last_reason = reason or "reservation_unavailable"
                    continue
                selected = model
                break
            if selected is None:
                break
            model = selected
            attempted.add((model.provider, model.model))
            self.remaining -= 1
            self.routes.append({"provider": model.provider, "model": model.model})
            try:
                result = self.providers(model.provider).analyze(
                    replace(model, output_limit=min(1600, model.output_limit)), system, data, SCHEMA, timeout=max(.1, min(6, deadline-self.clock())))
                result.usage["purpose"] = "chat"
                self.model_name = model.provider + "/" + model.model
                try:
                    parsed = json.loads(result.text)
                    for call in parsed["calls"]:
                        call["args"] = json.loads(call.pop("args_json"))
                        validate_tool(call["tool"], call["args"])
                    self.registry.finish(attempt, "done", result)
                    return json.dumps(parsed, ensure_ascii=False)
                except (ValueError, KeyError, TypeError) as exc:
                    raise ModelFailure("malformed_output", "Invalid chat tool arguments") from exc
            except Exception as exc:
                failure = classify_error(exc)
                if failure.state == "network_unavailable" and getattr(failure, "safe_context", {}).get("transport_error") in ("ReadTimeout", "ConnectTimeout", "Timeout"):
                    failure = ModelFailure("chat_timeout", "Short interactive timeout elapsed; provider health is unchanged")
                self.registry.finish(attempt, "failed", error=failure)
                if failure.state not in ("provider_rate_limited", "provider_unavailable", "provider_budget_exhausted", "network_unavailable", "model_unavailable", "chat_timeout"):
                    raise failure
            except BaseException:
                self.registry.finish(attempt, "interrupted")
                raise
        if last_reason == "provider_busy":
            raise ModelFailure("provider_busy", "Eligible providers are busy; no provider queue wait was performed.")
        cooldowns = getattr(self.registry, "chat_cooldowns", lambda account: [])(self.account)
        if cooldowns:
            failure = ModelFailure("provider_rate_limited", "Authorized providers are in recorded rate-limit cooldown; no request was sent")
            failure.safe_context = {"providers": cooldowns}
            failure.retry_after = min(row["retry_after"] for row in cooldowns)
            raise failure
        raise ModelFailure("no_eligible_model", "No authorized hybrid model has available capacity; disabled providers remain disabled.")
