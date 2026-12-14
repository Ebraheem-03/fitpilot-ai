"""Structured JSON events (FR-13): event name + ids + timings, never personal data or tokens.

Log with `log_event(logger, "domain.action", key=value)`. Only explicitly passed fields are
emitted, so request bodies, headers and exception payloads never reach the log by accident.
"""

import json
import logging
import re
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

# One mutable dict per request. Sync dependencies run in a threadpool with a *copy* of the
# context, so rebinding a ContextVar there would be invisible to the middleware; mutating the
# shared dict is not.
RequestContext = dict[str, str | None]
_request_ctx: ContextVar[RequestContext | None] = ContextVar("request_ctx", default=None)


def start_request(request_id: str) -> Token[RequestContext | None]:
    return _request_ctx.set({"request_id": request_id, "user_id": None})


def end_request(token: Token[RequestContext | None]) -> None:
    _request_ctx.reset(token)


# True inside `unlinked()`: records are emitted with no request id and no member id.
_unlinked: ContextVar[bool] = ContextVar("unlinked", default=False)


@contextmanager
def unlinked() -> Iterator[None]:
    """Log without the request or member id. For events about a member's health topic: every
    linked record is attributable to a member, so such an event may only exist unlinked (or as an
    aggregate count, `privacy_counters`). Nests; ends even when the body raises."""
    token = _unlinked.set(True)
    try:
        yield
    finally:
        _unlinked.reset(token)


def bind_user(user_id: str) -> None:
    ctx = _request_ctx.get()
    if ctx is not None:
        ctx["user_id"] = user_id


def current_user_id() -> str | None:
    """The authenticated member of this request, for scoping (e.g. the LLM budget). Unlike log
    records, it is unaffected by `unlinked()`."""
    ctx = _request_ctx.get()
    return ctx["user_id"] if ctx else None


def current_request_id() -> str | None:
    ctx = _request_ctx.get()
    return ctx["request_id"] if ctx else None


_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def request_id_from(header: str | None) -> str:
    """Reuse a caller's X-Request-ID only if it can't inject anything into logs."""
    if header and _SAFE_REQUEST_ID.fullmatch(header):
        return header
    return str(uuid.uuid4())


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
            "user_id": getattr(record, "user_id", None),
        }
        payload.update(getattr(record, "fields", {}))
        if record.exc_info and record.exc_info[0] is not None:
            # Type only: exception messages can echo user input.
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(payload, default=str)


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: Any) -> None:
    # Context is captured at emit time: handlers may format later, after the request ended.
    ctx = {} if _unlinked.get() else (_request_ctx.get() or {})
    context = {"request_id": ctx.get("request_id"), "user_id": ctx.get("user_id")}
    logger.log(level, event, extra={"fields": fields, **context})


class PrivacyCounters:
    """In-process counts of exchanges that must not be logged one by one (a referral to a
    professional, an exchange the safety router answered, a pain escalation). Nothing is logged
    per event, so there is no per-event time to line up with a member's request. The counts are
    logged unlinked, once per window (an hour), by a background task when the window ends
    (`app/jobs/privacy_counts.py`), never from inside a request: the line's place in the log must
    not sit next to the request that crossed the window. Per process, like the token ledger."""

    def __init__(self, window_s: int = 3600, clock: Callable[[], float] = time.time) -> None:
        self.window_s = window_s
        self._clock = clock
        self._lock = threading.Lock()
        self._counts: Counter[str] = Counter()
        self._last: dict[str, int] = {}
        self._window_start = clock()

    def increment(self, name: str) -> None:
        """Count only. Never logs, even when the window is over (the flusher does that)."""
        with self._lock:
            self._counts[name] += 1

    def seconds_until_due(self) -> float:
        with self._lock:
            return max(0.0, self._window_start + self.window_s - self._clock())

    def flush_if_due(self) -> bool:
        """End the window and log its counts if it is over (the background flusher calls this)."""
        with self._lock:
            if self._clock() - self._window_start < self.window_s:
                return False
            finished = self._take()
        self._emit(finished)
        return True

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)

    def last_window(self) -> dict[str, int]:
        """The counts of the last FINISHED window: what the `privacy.counts` line already logged.
        System health (FR-13) shows only this; the live window would time-stamp single events."""
        with self._lock:
            return dict(self._last)

    def flush(self) -> None:
        """Log what is pending now (e.g. at shutdown)."""
        with self._lock:
            finished = self._take()
        self._emit(finished)

    def _take(self) -> dict[str, int]:
        finished = dict(self._counts)
        if finished:
            self._last = finished
        self._counts.clear()
        self._window_start = self._clock()
        return finished

    def _emit(self, counts: dict[str, int]) -> None:
        if counts:
            with unlinked():
                log_event(
                    logging.getLogger("fitpilot.privacy"),
                    "privacy.counts",
                    counts=counts,
                    window_s=self.window_s,
                )


privacy_counters = PrivacyCounters()


def route_template(path: str, path_params: dict[str, Any]) -> str:
    """`/api/v1/things/123` → `/api/v1/things/{thing_id}`: no ids or query strings in logs."""
    for name, value in path_params.items():
        path = path.replace(f"/{value}", f"/{{{name}}}", 1)
    return path


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    app_logger = logging.getLogger("fitpilot")
    app_logger.handlers[:] = [handler]
    app_logger.setLevel(level)
    app_logger.propagate = True  # lets pytest's caplog see events; root has no handler in prod
    # Uvicorn's access log prints raw paths + query strings; our http.request event replaces it.
    logging.getLogger("uvicorn.access").disabled = True
