"""Log privacy primitives (security audit M4, ADR-0014 §8, ADR-0013).

Every record carries the member's `user_id` and the request id. A health topic must never be
readable next to either, so the events about such exchanges are emitted unlinked, or only counted
in an aggregate that has no member and no per-event time.
"""

import json
import logging
from collections.abc import Iterator

import pytest

from app.core import logging as app_logging
from app.core.logging import (
    JsonFormatter,
    PrivacyCounters,
    bind_user,
    end_request,
    log_event,
    start_request,
    unlinked,
)

log = logging.getLogger("fitpilot.test")


@pytest.fixture
def request_ctx() -> Iterator[None]:
    token = start_request("req-1")
    bind_user("user-1")
    yield
    end_request(token)


def records(caplog: pytest.LogCaptureFixture) -> list[dict[str, object]]:
    return [
        json.loads(JsonFormatter().format(r))
        for r in caplog.records
        if r.name.startswith("fitpilot")
    ]


def test_events_carry_the_request_and_member_by_default(
    caplog: pytest.LogCaptureFixture, request_ctx: None
) -> None:
    caplog.set_level(logging.INFO)
    log_event(log, "a.b")
    (rec,) = records(caplog)
    assert rec["request_id"] == "req-1" and rec["user_id"] == "user-1"


def test_unlinked_events_carry_neither_and_the_scope_ends(
    caplog: pytest.LogCaptureFixture, request_ctx: None
) -> None:
    caplog.set_level(logging.INFO)
    with unlinked():
        log_event(log, "inside", n=1)
        with unlinked():
            log_event(log, "nested")
        log_event(log, "after_nested")
    log_event(log, "outside")
    inside, nested, after_nested, outside = records(caplog)
    for rec in (inside, nested, after_nested):
        assert rec["request_id"] is None and rec["user_id"] is None
    assert inside["n"] == 1
    assert outside["user_id"] == "user-1"


def test_the_scope_ends_when_the_body_raises(
    caplog: pytest.LogCaptureFixture, request_ctx: None
) -> None:
    caplog.set_level(logging.INFO)
    with pytest.raises(RuntimeError), unlinked():
        raise RuntimeError("boom")
    log_event(log, "outside")
    (rec,) = records(caplog)
    assert rec["user_id"] == "user-1"


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def test_counters_are_aggregated_per_window_and_logged_unlinked(
    caplog: pytest.LogCaptureFixture, request_ctx: None
) -> None:
    caplog.set_level(logging.INFO)
    clock = Clock()
    counters = PrivacyCounters(window_s=3600, clock=clock)
    counters.increment("coach.not_answered")
    counters.increment("coach.not_answered")
    counters.increment("nutrition.referred")
    assert counters.snapshot() == {"coach.not_answered": 2, "nutrition.referred": 1}
    assert records(caplog) == []  # nothing is logged per event

    clock.now += 3601  # the window rolled over: the next increment flushes the previous one
    counters.increment("coach.not_answered")
    (rec,) = records(caplog)
    assert rec["event"] == "privacy.counts"
    assert rec["request_id"] is None and rec["user_id"] is None
    assert rec["counts"] == {"coach.not_answered": 2, "nutrition.referred": 1}
    assert rec["window_s"] == 3600
    assert counters.snapshot() == {"coach.not_answered": 1}


def test_flush_logs_what_is_pending_once(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    counters = PrivacyCounters(window_s=3600, clock=Clock())
    counters.flush()
    assert records(caplog) == []  # nothing pending, nothing logged
    counters.increment("x")
    counters.flush()
    counters.flush()
    assert [r["counts"] for r in records(caplog)] == [{"x": 1}]


def test_the_process_wide_counters_are_exposed() -> None:
    assert isinstance(app_logging.privacy_counters, PrivacyCounters)


def test_last_window_exposes_only_a_finished_window() -> None:
    """System health (FR-13) may show what `privacy.counts` already logged, not the live window."""
    clock = Clock()
    counters = PrivacyCounters(window_s=3600, clock=clock)
    counters.increment("coach.not_answered")
    assert counters.last_window() == {}  # still live
    clock.now += 3601
    counters.increment("nutrition.referred")
    assert counters.last_window() == {"coach.not_answered": 1}
    counters.flush()
    assert counters.last_window() == {"nutrition.referred": 1}
