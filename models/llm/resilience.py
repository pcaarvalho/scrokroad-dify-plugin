"""Optional retries and fallback for Scrokroad chat calls.

Nothing here runs unless the user sets `retries` or `fallback_model` on a model. A call is only repeated when the API
answered with an error status, when the connection was never opened, or when a 200 stream carried an error event
(model unavailable or at capacity) before any output: then nothing was delivered and the request is not charged. Once
output has started, or when the outcome is unknown (a timeout, or a connection dropped after the request was sent), the
call is never repeated: the first request may have been processed and charged.
"""

import json
import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Optional, TypeVar

import requests
from dify_plugin.errors.model import InvokeError
from urllib3.exceptions import MaxRetryError, NameResolutionError, NewConnectionError

logger = logging.getLogger(__name__)

T = TypeVar("T")

MAX_RETRIES = 3
BACKOFF_SECONDS = (1.0, 2.0, 4.0)
# Longest total time one call may spend waiting between attempts. If the API asks for more, the error is returned.
MAX_TOTAL_WAIT_SECONDS = 60.0
# 5xx codes that mean "no answer in time": the request may still have run.
TIMEOUT_STATUSES = frozenset({504, 522, 524, 598, 599})


# Error codes of an error event inside a 200 stream that may be sent again, or to the fallback model, when the event
# came before any output: the model never started answering, so nothing was delivered and the request is not charged.
# Timeouts are not in the list: like HTTP 504, a repeat would wait just as long.
STREAM_RETRY_CODES = frozenset({"upstream_unavailable", "upstream_error", "rate_limited", "capacity_exceeded"})


class ScrokroadStreamError(InvokeError):
    """An error event inside a 200 stream, with a short message for the person using Dify."""

    def __init__(self, model: str, event: object, request_id: Optional[str], started: bool) -> None:
        error = event if isinstance(event, dict) else {}
        code = error.get("code")
        self.code = code if isinstance(code, str) else None
        self.request_id = request_id
        self.started = started
        reference = f" (request id {request_id})" if request_id else ""
        if self.code in ("upstream_unavailable", "upstream_error"):
            what = f"{model} is temporarily unavailable. Try again or pick another model"
        elif self.code in ("rate_limited", "capacity_exceeded"):
            what = f"{model} is at capacity right now. Try again shortly or pick another model"
        elif self.code == "upstream_timeout":
            what = f"{model} took too long to answer. Try again or pick another model"
        else:
            what = f"the request to {model} failed ({self.code or 'unknown error'})"
        if started:
            what += "; the answer above is incomplete"
        super().__init__(f"Scrokroad: {what}{reference}.")


class ScrokroadStreamUnavailable(ScrokroadStreamError):
    """Reported to Dify as InvokeServerUnavailableError."""


class ScrokroadStreamRateLimited(ScrokroadStreamError):
    """Reported to Dify as InvokeRateLimitError."""


def stream_error(model: str, event: object, request_id: Optional[str], started: bool) -> ScrokroadStreamError:
    code = event.get("code") if isinstance(event, dict) else None
    if code in ("rate_limited", "capacity_exceeded"):
        return ScrokroadStreamRateLimited(model, event, request_id, started)
    return ScrokroadStreamUnavailable(model, event, request_id, started)


class ScrokroadAPIError(InvokeError):
    """A non-200 reply, with a short message for the person using Dify and what the retry rules need."""

    def __init__(self, response: requests.Response, model: str = "the model") -> None:
        self.status = response.status_code
        self.request_id = response.headers.get("x-request-id")
        self.retry_after = parse_retry_after(response.headers.get("retry-after"))
        self.should_retry = response.headers.get("x-should-retry", "").strip().lower() != "false"
        error = _error_object(response.text)
        code, message, details = error.get("code"), error.get("message"), error.get("details")
        self.code = code if isinstance(code, str) else None
        reason = details.get("reason") if isinstance(details, dict) else None
        self.reason = reason if isinstance(reason, str) else None
        api_message = " ".join(message.split())[:300] if isinstance(message, str) else ""
        super().__init__(_api_error_text(self, model, api_message))

    @property
    def model_at_capacity(self) -> bool:
        """A 429 about the model's shared capacity, not about this account's own limits."""
        return self.status == 429 and (self.code == "capacity_exceeded" or self.reason == "upstream_capacity")


def _error_object(text: str) -> dict:
    try:
        error = json.loads(text).get("error")
    except (ValueError, AttributeError):
        return {}
    return error if isinstance(error, dict) else {}


def _api_error_text(error: "ScrokroadAPIError", model: str, api_message: str) -> str:
    reference = f"HTTP {error.status}, request id {error.request_id or 'unknown'}"
    if error.model_at_capacity:
        what = f"{model} is at capacity right now. Try again shortly or pick another model"
    elif error.status == 429:
        what = "this API key reached its request rate or concurrency limit. Try again shortly"
    elif error.status in TIMEOUT_STATUSES:
        what = f"{model} took too long to answer. Try again or pick another model"
    elif error.status >= 500:
        what = f"{model} is temporarily unavailable. Try again or pick another model"
    elif error.status in (401, 403):
        what = "the API key was not accepted. Check it in Settings → Model Provider → Scrokroad"
    else:
        what = api_message or "the API refused the request"
    return f"Scrokroad: {what} ({reference})."


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Seconds to wait, from either form of the header (a number or an HTTP date)."""
    if not value:
        return None
    value = value.strip()
    if value.isascii() and value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def parse_retries(value: object) -> int:
    """The `retries` setting, 0 when unset or not a whole number."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, min(value, MAX_RETRIES))


def never_connected(error: BaseException) -> bool:
    """True only when the connection was not opened, so the API cannot have received the request."""
    if isinstance(error, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(error, requests.exceptions.ConnectionError):
        return False
    reason = error.args[0] if error.args else None
    if isinstance(reason, MaxRetryError):
        reason = reason.reason
    return isinstance(reason, (NewConnectionError, NameResolutionError))


def is_retryable(error: BaseException) -> bool:
    if isinstance(error, ScrokroadStreamError):
        return not error.started and error.code in STREAM_RETRY_CODES
    if isinstance(error, ScrokroadAPIError):
        if not error.should_retry:
            return False
        return error.status == 429 or (500 <= error.status <= 599 and error.status not in TIMEOUT_STATUSES)
    return never_connected(error)


def can_fall_back(error: BaseException) -> bool:
    """True when another model could succeed where this one failed.

    Account limits (rate or concurrency) and connection failures would hit the fallback model as well.
    """
    if isinstance(error, ScrokroadStreamError):
        # An error event comes from the model, not from the account: another model can answer.
        return is_retryable(error)
    if not isinstance(error, ScrokroadAPIError) or not is_retryable(error):
        return False
    return error.status != 429 or error.model_at_capacity


def describe(error: BaseException) -> str:
    """A short label for logs and messages: status and request id, never the prompt, the key or the response body."""
    if isinstance(error, ScrokroadAPIError):
        return f"HTTP {error.status}, request id {error.request_id or 'unknown'}"
    if isinstance(error, ScrokroadStreamError):
        return f"HTTP 200 stream error, request id {error.request_id or 'unknown'}"
    return type(error).__name__


def call_with_retries(
    call: Callable[[], T], retries: int, failures: list[str], sleep: Optional[Callable[[float], None]] = None
) -> T:
    """Run `call`, repeating it up to `retries` times. Each failed attempt is added to `failures`."""
    waited = 0.0
    for attempt in range(retries + 1):
        try:
            return call()
        except Exception as error:
            failures.append(describe(error))
            if attempt >= retries or not is_retryable(error):
                raise
            delay = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]
            retry_after = getattr(error, "retry_after", None)
            if retry_after is not None:
                delay = max(delay, retry_after)
            if waited + delay > MAX_TOTAL_WAIT_SECONDS:
                raise
            logger.warning("Scrokroad: retry %d of %d in %.0f s after %s", attempt + 1, retries, delay, failures[-1])
            (sleep or time.sleep)(delay)
            waited += delay
    raise AssertionError("unreachable")
