"""Retries and fallback, through the SDK's public `invoke`, against a local fake server. No call leaves the machine."""

import contextlib
import json
import os
import socket
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import yaml  # noqa: E402
from dify_plugin import OAICompatLargeLanguageModel  # noqa: E402
from dify_plugin.entities.model.message import PromptMessageTool, UserPromptMessage  # noqa: E402
from dify_plugin.entities.model.provider import ProviderEntity  # noqa: E402
from dify_plugin.errors.model import (  # noqa: E402
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeConnectionError,
    InvokeError,
    InvokeRateLimitError,
    InvokeServerUnavailableError,
)

from models.llm import llm as llm_module  # noqa: E402
from models.llm import resilience  # noqa: E402

with open("provider/scrokroad.yaml") as f:
    SCHEMAS = ProviderEntity(**yaml.safe_load(f)).models

MODEL = "qwen4-35b-uncensored"
OTHER = "minimax-m3.1-flash"
KEY = "sk-test-FAKE"
PROMPT = "secret prompt text"
BODY = "text from the response body"
USAGE = {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}


def ok(text="hello"):
    return {"kind": "ok", "text": text}


def err(status, code=None, **headers):
    return {"kind": "error", "status": status, "code": code, "headers": headers}


class FakeServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, script):
        self.script = list(script)
        self.bodies = []
        self.release = threading.Event()
        super().__init__(("127.0.0.1", 0), Handler)

    def handle_error(self, request, client_address):
        pass  # clients that hang up are part of the tests


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, payload, content_type, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for name, value in (headers or {}).items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.bodies.append(body)
        n = len(self.server.bodies)
        step = self.server.script[n - 1] if n <= len(self.server.script) else err(418)
        kind = step["kind"]
        if kind == "error":
            error = {"message": step.get("message", BODY), "code": step["code"], **({"details": step["details"]} if "details" in step else {})}
            payload = json.dumps({"error": error}).encode()
            self._send(step["status"], payload, "application/json", {"x_request_id": f"req_{n}", **step["headers"]})
        elif kind == "drop":
            self.connection.shutdown(socket.SHUT_RDWR)
        elif kind == "hang":
            self.server.release.wait(10)
        elif kind == "partial":
            # Some output, then an error event inside the 200 stream.
            events = [_chunk(body["model"], {"content": t}) for t in step["texts"]]
            code = step.get("code", "upstream_error")
            # The shape the gateway sends (seen in Dify Cloud on 2026-12-21, after ~40 s of keep-alives).
            events.append({"error": {"message": f"{body['model']} is temporarily unavailable.", "type": "service_unavailable_error", "code": code}})
            self._send(200, b": keep-alive\n\n" + _sse(events), "text/event-stream", {"x_request_id": f"req_{n}"})
        elif body["stream"]:
            events = [
                _chunk(body["model"], {"content": step["text"]}),
                _chunk(body["model"], {}, "stop"),
                {"choices": [], "usage": USAGE},
            ]
            self._send(200, _sse(events) + b"data: [DONE]\n\n", "text/event-stream")
        else:
            message = {"role": "assistant", "content": step["text"]}
            reply = {"model": body["model"], "choices": [{"message": message, "finish_reason": "stop"}], "usage": USAGE}
            self._send(200, json.dumps(reply).encode(), "application/json")


def _chunk(model, delta, finish=None):
    return {"model": model, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def _sse(events):
    return b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)


class Result:
    def __init__(self):
        self.text, self.models, self.error, self.usage = "", set(), None, None


class Base(unittest.TestCase):
    def run_call(self, script, params=None, stream=True, tools=None, timeout=5, base=None):
        server = FakeServer(script)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.sleeps = []
        result = Result()
        config = mock.Mock(MAX_REQUEST_TIMEOUT=timeout)
        url = base or f"http://127.0.0.1:{server.server_port}/v1"
        try:
            with (
                mock.patch.object(llm_module, "SCROKROAD_API_BASE", url),
                mock.patch.object(llm_module, "DifyPluginEnv", return_value=config),
                mock.patch.object(resilience.time, "sleep", self.sleeps.append),
                self.captured_logs() as logs,
            ):
                model = llm_module.ScrokroadLargeLanguageModel(SCHEMAS)
                try:
                    for chunk in model.invoke(
                        MODEL,
                        {"scrokroad_api_key": KEY},
                        [UserPromptMessage(content=PROMPT)],
                        {"max_tokens": 64, **(params or {})},
                        tools,
                        None,
                        stream,
                    ):
                        result.text += chunk.delta.message.content or ""
                        result.models.add(chunk.model)
                        result.usage = chunk.delta.usage or result.usage
                except InvokeError as error:
                    result.error = error
                except ValueError as error:  # the SDK raises this for an error event inside a stream
                    result.error = error
            self.logs = list(logs)
        finally:
            server.release.set()
            server.shutdown()
            server.server_close()
        self.sent = server.bodies
        return result

    @contextlib.contextmanager
    def captured_logs(self):
        lines = []
        import logging

        handler = logging.Handler()
        handler.emit = lambda record: lines.append(record.getMessage())
        loggers = [llm_module.logger, resilience.logger]
        for item in loggers:
            item.addHandler(handler)
        try:
            yield lines
        finally:
            for item in loggers:
                item.removeHandler(handler)


class DefaultsTest(Base):
    def test_everything_is_off_by_default(self):
        for schema in SCHEMAS:
            rules = {rule.name: rule for rule in schema.parameter_rules}
            self.assertEqual((rules["retries"].default, rules["retries"].min, rules["retries"].max), (0, 0, 3))
            self.assertFalse(rules["retries"].required)
            self.assertIsNone(rules["fallback_model"].default)
            self.assertFalse(rules["fallback_model"].required)
            self.assertEqual(
                set(rules["fallback_model"].options), {s.model for s in SCHEMAS} - {schema.model}, schema.model
            )

    def test_reasoning_effort_defaults_to_low(self):
        for schema in SCHEMAS:
            rule = {rule.name: rule for rule in schema.parameter_rules}["reasoning_effort"]
            self.assertEqual(rule.default, "low", schema.model)
            self.assertIn("low", rule.options, schema.model)

    def test_one_request_without_settings(self):
        for status in (429, 500, 503):
            with self.subTest(status=status):
                result = self.run_call([err(status, "capacity_exceeded"), ok()])
                self.assertEqual(len(self.sent), 1)
                self.assertIn(str(status), str(result.error))
                self.assertEqual((self.sleeps, self.logs), ([], []))

    def test_plugin_settings_are_not_sent_to_the_api(self):
        result = self.run_call([ok()], {"retries": 3, "fallback_model": OTHER})
        self.assertEqual(result.text, "hello")
        self.assertNotIn("retries", self.sent[0])
        self.assertNotIn("fallback_model", self.sent[0])

    def test_request_body_is_the_same_as_the_sdk(self):
        tool = PromptMessageTool(name="t", description="d", parameters={"type": "object", "properties": {}})
        for stream in (True, False):
            with self.subTest(stream=stream):
                args = {"params": {"reasoning_effort": "none"}, "stream": stream, "tools": [tool]}
                self.run_call([ok()], **args)
                ours = self.sent[0]

                def sdk(instance, model, credentials, messages, parameters, *rest):
                    if stream:
                        parameters = {**parameters, "stream_options": {"include_usage": True}}
                    return OAICompatLargeLanguageModel._generate(
                        instance, model, credentials, messages, parameters, *rest
                    )

                with mock.patch.object(llm_module.ScrokroadLargeLanguageModel, "_generate", sdk):
                    self.run_call([ok()], **args)
                self.assertEqual(ours, self.sent[0])


class RetryTest(Base):
    def test_retries_connection_429_and_5xx(self):
        for status in (429, 500, 502, 503):
            for stream in (True, False):
                with self.subTest(status=status, stream=stream):
                    result = self.run_call([err(status), ok()], {"retries": 1}, stream)
                    self.assertIsNone(result.error)
                    self.assertEqual((result.text, len(self.sent)), ("hello", 2))
                    self.assertEqual(self.sent[0], self.sent[1])
                    self.assertEqual(result.usage.total_tokens, 7)

    def test_retry_limit(self):
        for retries in (1, 2, 3):
            with self.subTest(retries=retries):
                result = self.run_call([err(500)] * 10, {"retries": retries})
                self.assertEqual(len(self.sent), retries + 1)
                self.assertEqual(self.sleeps, [1.0, 2.0, 4.0][:retries])
                self.assertIn(f"{retries + 1} attempts", str(result.error))

    def test_setting_above_the_limit_is_rejected_by_the_sdk(self):
        with self.assertRaises(ValueError):
            llm_module.ScrokroadLargeLanguageModel(SCHEMAS)._validate_and_filter_model_parameters(
                MODEL, {"retries": 4}, {}
            )
        self.assertEqual([resilience.parse_retries(v) for v in (99, -1, None, "2", True)], [3, 0, 0, 0, 0])

    def test_no_retry_on_client_errors(self):
        for status in (400, 401, 402, 403, 404, 413):
            with self.subTest(status=status):
                result = self.run_call([err(status), ok()], {"retries": 3, "fallback_model": OTHER})
                self.assertEqual(len(self.sent), 1)
                self.assertIn(str(status), str(result.error))

    def test_no_retry_after_partial_output(self):
        result = self.run_call([{"kind": "partial", "texts": ["some "]}, ok()], {"retries": 3, "fallback_model": OTHER})
        self.assertEqual((len(self.sent), result.text), (1, "some "))
        self.assertIsNotNone(result.error)

    def test_error_event_before_any_output_is_retried(self):
        # Nothing was delivered, so the gateway charges nothing for the first request.
        result = self.run_call([{"kind": "partial", "texts": []}, ok()], {"retries": 3})
        self.assertEqual((len(self.sent), result.text, result.error), (2, "hello", None))
        self.assertEqual(self.sleeps, [1.0])
        self.assertEqual(self.logs, ["Scrokroad: retry 1 of 3 in 1 s after HTTP 200 stream error, request id req_1"])

    def test_error_event_before_any_output_uses_the_fallback(self):
        result = self.run_call([{"kind": "partial", "texts": [], "code": "upstream_unavailable"}, ok()], {"fallback_model": OTHER})
        self.assertEqual((result.text, result.models, [b["model"] for b in self.sent]), ("hello", {OTHER}, [MODEL, OTHER]))

    def test_timeout_event_is_not_retried(self):
        result = self.run_call([{"kind": "partial", "texts": [], "code": "upstream_timeout"}, ok()], {"retries": 3, "fallback_model": OTHER})
        self.assertEqual(len(self.sent), 1)
        self.assertIs(type(result.error), InvokeServerUnavailableError)
        self.assertIn("took too long", str(result.error))

    def test_no_retry_when_the_outcome_is_unknown(self):
        settings = {"retries": 3, "fallback_model": OTHER}
        for name, step in (("read timeout", {"kind": "hang"}), ("dropped", {"kind": "drop"}), ("504", err(504))):
            with self.subTest(name):
                result = self.run_call([step, ok()], settings, timeout=0.3)
                self.assertEqual(len(self.sent), 1)
                self.assertIsNotNone(result.error)

    def test_connection_never_opened_is_retried(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            closed = s.getsockname()[1]
        result = self.run_call([], {"retries": 2, "fallback_model": OTHER}, base=f"http://127.0.0.1:{closed}/v1")
        self.assertEqual(self.sleeps, [1.0, 2.0])
        self.assertIn("3 attempts", str(result.error))

    def test_x_should_retry_false_is_respected(self):
        self.run_call([err(503, x_should_retry="false"), ok()], {"retries": 3, "fallback_model": OTHER})
        self.assertEqual(len(self.sent), 1)


class StreamErrorMessageTest(Base):
    """An error event inside the stream reaches Dify as one of the SDK's error types, with a short message.
    Any other exception type (the SDK raises ValueError) is shown to the Dify user as a Python traceback."""

    def test_before_output_without_settings(self):
        result = self.run_call([{"kind": "partial", "texts": [], "code": "upstream_unavailable"}, ok()])
        self.assertEqual(len(self.sent), 1)
        self.assertIs(type(result.error), InvokeServerUnavailableError)
        message = str(result.error)
        self.assertIn(f"Scrokroad: {MODEL} is temporarily unavailable. Try again or pick another model (request id req_1).", message)
        self.assertNotIn("Traceback", message)
        self.assertNotIn("service_unavailable_error", message)

    def test_capacity_event_is_a_rate_limit_error(self):
        result = self.run_call([{"kind": "partial", "texts": [], "code": "rate_limited"}])
        self.assertIs(type(result.error), InvokeRateLimitError)
        self.assertIn("at capacity", str(result.error))

    def test_after_output(self):
        result = self.run_call([{"kind": "partial", "texts": ["some "], "code": "upstream_unavailable"}, ok()], {"retries": 3})
        self.assertEqual((len(self.sent), result.text), (1, "some "))
        self.assertIs(type(result.error), InvokeServerUnavailableError)
        self.assertIn("the answer above is incomplete (request id req_1)", str(result.error))

    def test_every_attempt_is_listed(self):
        script = [{"kind": "partial", "texts": [], "code": "upstream_unavailable"}] * 2
        result = self.run_call(script, {"retries": 1})
        self.assertIs(type(result.error), InvokeServerUnavailableError)
        self.assertIn("[2 attempts: HTTP 200 stream error, request id req_1; HTTP 200 stream error, request id req_2]", str(result.error))


# The 429 seen in Dify Cloud on 2026-12-21: the model's shared capacity, not the account's limit.
CAPACITY_429 = {
    "kind": "error", "status": 429, "code": "rate_limited", "headers": {"retry_after": "15"},
    "message": "The model is at capacity right now. Retry shortly.",
    "details": {"retry_after_seconds": 15, "reason": "upstream_capacity"},
}


class HTTPErrorMessageTest(Base):
    """A non-200 reply also reaches Dify as one of the SDK's error types, with a short message and no response body."""

    def test_model_at_capacity(self):
        result = self.run_call([CAPACITY_429, ok()])
        self.assertEqual(len(self.sent), 1)
        self.assertIs(type(result.error), InvokeRateLimitError)
        self.assertIn(
            f"Scrokroad: {MODEL} is at capacity right now. Try again shortly or pick another model (HTTP 429, request id req_1).",
            str(result.error),
        )
        self.assertNotIn("rate_limit_error", str(result.error))
        self.assertNotIn("upstream_capacity", str(result.error))

    def test_model_at_capacity_uses_the_fallback(self):
        result = self.run_call([CAPACITY_429, ok()], {"fallback_model": OTHER})
        self.assertEqual((result.text, [b["model"] for b in self.sent]), ("hello", [MODEL, OTHER]))

    def test_account_limit_is_not_called_capacity(self):
        result = self.run_call([err(429, "rate_limited")])
        self.assertIs(type(result.error), InvokeRateLimitError)
        self.assertIn("this API key reached its request rate or concurrency limit", str(result.error))

    def test_unavailable(self):
        result = self.run_call([err(503, "upstream_unavailable")])
        self.assertIs(type(result.error), InvokeServerUnavailableError)
        self.assertIn(f"Scrokroad: {MODEL} is temporarily unavailable. Try again or pick another model (HTTP 503, request id req_1).", str(result.error))

    def test_key_and_balance(self):
        self.assertIs(type(self.run_call([err(401, "invalid_api_key")]).error), InvokeAuthorizationError)
        result = self.run_call([{**err(402, "insufficient_credits"), "message": "Insufficient credits. Add credits at https://scrokroad.com/billing."}])
        self.assertIs(type(result.error), InvokeBadRequestError)
        self.assertIn("Scrokroad: Insufficient credits. Add credits at https://scrokroad.com/billing. (HTTP 402, request id req_1).", str(result.error))


class RetryAfterTest(Base):
    def test_waits_as_long_as_asked(self):
        self.run_call([err(429, retry_after="7"), err(503, retry_after="0"), ok()], {"retries": 2})
        self.assertEqual((self.sleeps, len(self.sent)), ([7.0, 2.0], 3))

    def test_http_date(self):
        when = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=20), usegmt=True)
        self.run_call([err(429, retry_after=when), ok()], {"retries": 1})
        self.assertEqual(len(self.sleeps), 1)
        self.assertTrue(17 < self.sleeps[0] <= 20, self.sleeps)

    def test_gives_up_instead_of_retrying_early(self):
        result = self.run_call([err(429, retry_after="61"), ok()], {"retries": 3})
        self.assertEqual((len(self.sent), self.sleeps), (1, []))
        self.assertIn("429", str(result.error))

    def test_total_wait_is_limited(self):
        self.run_call([err(429, retry_after="40")] * 4, {"retries": 3})
        self.assertEqual((self.sleeps, len(self.sent)), ([40.0], 2))

    def test_unreadable_header_uses_the_normal_pause(self):
        self.assertIsNone(resilience.parse_retry_after("soon"))
        self.run_call([err(429, retry_after="soon"), ok()], {"retries": 1})
        self.assertEqual(self.sleeps, [1.0])


class FallbackTest(Base):
    def test_used_once_after_the_retries(self):
        result = self.run_call([err(503), err(503), ok("from other")], {"retries": 1, "fallback_model": OTHER})
        self.assertEqual([b["model"] for b in self.sent], [MODEL, MODEL, OTHER])
        self.assertEqual((result.text, result.models), ("from other", {OTHER}))

    def test_works_without_retries(self):
        self.run_call([err(429, "capacity_exceeded"), ok()], {"fallback_model": OTHER})
        self.assertEqual([b["model"] for b in self.sent], [MODEL, OTHER])
        self.assertEqual(self.sleeps, [])

    def test_fallback_is_not_repeated_and_both_failures_are_shown(self):
        result = self.run_call([err(500), err(502), ok()], {"fallback_model": OTHER})
        self.assertEqual(len(self.sent), 2)
        for part in ("2 attempts", "req_1", "req_2", OTHER):
            self.assertIn(part, str(result.error))

    def test_fallback_timeout_still_shows_the_first_attempt(self):
        result = self.run_call([err(500), {"kind": "hang"}], {"fallback_model": OTHER}, timeout=0.3)
        self.assertIsInstance(result.error, InvokeConnectionError)
        self.assertIn("req_1", str(result.error))

    def test_not_used_for_account_limits(self):
        for code in ("rate_limited", "concurrency_limit_exceeded"):
            with self.subTest(code):
                self.run_call([err(429, code), ok()], {"fallback_model": OTHER})
                self.assertEqual(len(self.sent), 1)

    def test_price_follows_the_model_that_answered(self):
        direct = self.run_call([ok()])
        other = self.run_call([err(500), ok()], {"fallback_model": OTHER})
        self.assertNotEqual(direct.usage.prompt_unit_price, other.usage.prompt_unit_price)
        self.assertEqual(str(other.usage.prompt_unit_price), "0.045")

    def test_only_parameters_the_fallback_accepts(self):
        model = llm_module.ScrokroadLargeLanguageModel(SCHEMAS)
        accept = lambda target, **p: model._fallback_parameters(target, {}, p, None)  # noqa: E731
        self.assertEqual(accept(MODEL, max_tokens=512000, reasoning_effort="high")["max_tokens"], 131072)
        self.assertEqual(accept(MODEL, max_tokens=1), {"max_tokens": 16})
        self.assertEqual(accept(OTHER, reasoning_effort="none"), {})
        self.assertEqual(accept(OTHER, reasoning_effort="high"), {"reasoning_effort": "high"})
        self.assertIsNone(accept("not-a-model"))


class DisclosureTest(Base):
    def test_log_has_the_request_id_but_no_prompt_or_key(self):
        self.run_call([err(500), err(500), ok()], {"retries": 1, "fallback_model": OTHER})
        text = "\n".join(self.logs)
        self.assertIn("req_1", text)
        self.assertIn("req_2", text)
        self.assertNotIn(PROMPT, text)
        self.assertNotIn(KEY, text)

    def test_log_lines_match_the_privacy_policy(self):
        """PRIVACY.md lists what a log line has. Both kinds of line are pinned here, word for word."""
        result = self.run_call([err(500), err(503), ok("the reply")], {"retries": 1, "fallback_model": OTHER})
        self.assertEqual(result.text, "the reply")
        self.assertEqual(
            self.logs,
            [
                "Scrokroad: retry 1 of 1 in 1 s after HTTP 500, request id req_1",
                f"Scrokroad: using fallback model {OTHER} after HTTP 503, request id req_2",
            ],
        )
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            closed = s.getsockname()[1]
        lines = list(self.logs)
        self.run_call([], {"retries": 1}, base=f"http://127.0.0.1:{closed}/v1")
        self.assertEqual(self.logs, ["Scrokroad: retry 1 of 1 in 1 s after ConnectionError"])
        for private in (PROMPT, KEY, BODY, "the reply"):
            self.assertNotIn(private, "\n".join(lines + self.logs))

    def test_help_text_says_the_first_call_may_have_been_billed(self):
        for schema in SCHEMAS:
            for rule in schema.parameter_rules:
                if rule.name in ("retries", "fallback_model"):
                    self.assertIn("may have been billed", rule.help.en_us)


if __name__ == "__main__":
    unittest.main()
