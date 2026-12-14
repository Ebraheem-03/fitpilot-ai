"""Log privacy primitives (security audit M4, ADR-0014 §8, ADR-0013).

Every record carries the member's `user_id` and the request id. A health topic must never be
readable next to either, so the events about such exchanges are emitted unlinked, or only counted
in an aggregate that has no member and no per-event time.
"""

import asyncio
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
from app.jobs.privacy_counts import privacy_flush_loop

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

    clock.now += 3601  # the window is over: the flusher (not a request) logs it
    assert counters.flush_if_due() is True
    (rec,) = records(caplog)
    assert rec["event"] == "privacy.counts"
    assert rec["request_id"] is None and rec["user_id"] is None
    assert rec["counts"] == {"coach.not_answered": 2, "nutrition.referred": 1}
    assert rec["window_s"] == 3600
    assert counters.snapshot() == {}
    assert counters.flush_if_due() is False  # a new window has just started


def test_an_increment_across_the_window_boundary_writes_nothing(
    caplog: pytest.LogCaptureFixture, request_ctx: None
) -> None:
    """Review finding (M5): the hourly line was written inside the request that crossed the window,
    so its position next to that request's linked lines told who triggered a counted event."""
    caplog.set_level(logging.INFO)
    clock = Clock()
    counters = PrivacyCounters(window_s=3600, clock=clock)
    counters.increment("escalation.pain_or_discomfort")
    clock.now += 7200  # long past the window's end
    counters.increment("escalation.pain_or_discomfort")
    assert records(caplog) == []
    counters.flush_if_due()  # the flusher picks both up, outside any request
    (rec,) = records(caplog)
    assert rec["counts"] == {"escalation.pain_or_discomfort": 2}


def test_seconds_until_due_follows_the_window() -> None:
    clock = Clock()
    counters = PrivacyCounters(window_s=3600, clock=clock)
    assert counters.seconds_until_due() == 3600
    clock.now += 3000
    assert counters.seconds_until_due() == 600
    clock.now += 1000
    assert counters.seconds_until_due() == 0
    counters.flush_if_due()  # nothing pending, but the window restarts
    assert counters.seconds_until_due() == 3600


def test_the_flusher_sleeps_to_the_window_end_and_writes_the_aggregate(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    clock = Clock()
    counters = PrivacyCounters(window_s=3600, clock=clock)
    counters.increment("nutrition.referred")
    slept: list[float] = []

    class Stop(Exception):
        pass

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 3:
            raise Stop
        clock.now += seconds

    with pytest.raises(Stop):
        asyncio.run(privacy_flush_loop(counters, sleep=sleep))
    assert slept == [3600, 3600, 3600]
    (rec,) = records(caplog)  # one line for the one window that had counts
    assert rec["counts"] == {"nutrition.referred": 1} and rec["user_id"] is None


def test_the_flusher_survives_a_failing_flush(caplog: pytest.LogCaptureFixture) -> None:
    clock = Clock()
    counters = PrivacyCounters(window_s=60, clock=clock)
    calls: list[float] = []

    def broken() -> bool:
        calls.append(clock.now)
        raise RuntimeError("handler down")

    counters.flush_if_due = broken  # type: ignore[method-assign]

    class Stop(Exception):
        pass

    async def sleep(seconds: float) -> None:
        if len(calls) == 2:
            raise Stop
        clock.now += seconds

    with pytest.raises(Stop):
        asyncio.run(privacy_flush_loop(counters, sleep=sleep))
    assert len(calls) == 2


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
    assert counters.last_window() == {}  # only the flusher finishes a window
    counters.flush_if_due()
    assert counters.last_window() == {"coach.not_answered": 1, "nutrition.referred": 1}
    counters.increment("nutrition.referred")
    counters.flush()
    assert counters.last_window() == {"nutrition.referred": 1}


def test_the_lifespan_runs_the_flusher_and_flushes_at_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    from app import main as app_main

    started: list[PrivacyCounters] = []
    cancelled: list[bool] = []
    flushed: list[bool] = []

    async def fake_loop(counters: PrivacyCounters) -> None:
        started.append(counters)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    monkeypatch.setattr(app_main, "privacy_flush_loop", fake_loop)
    monkeypatch.setattr(app_logging.privacy_counters, "flush", lambda: flushed.append(True))
    with TestClient(app_main.app) as client:
        assert client.get("/health").status_code == 200
    assert started == [app_logging.privacy_counters]
    assert cancelled == [True] and flushed == [True]
