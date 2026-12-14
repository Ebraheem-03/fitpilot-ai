"""FR-13 acceptance: "A failed plan-generation request, a rejected plan, or a pose-tracking failure
produces a diagnosable event with sufficient technical context, without unnecessarily recording
sensitive data."

Each event must carry ids, codes and timings (and the request id that ties it to `http.request`
and `llm.call`), and no free text: no string value in it may contain whitespace, and none of the
member's or the model's text may appear anywhere in the log.
"""

import json
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter
from app.services.llm import FakeReply
from tests.db import plan_helpers
from tests.db.session_helpers import (
    SESSIONS,
    event,
    member,
    rep,
    send,
    set_completed,
    start,
)
from tests.llm_helpers import VALID_PLAN, plan


def all_events(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    fmt = JsonFormatter()
    return [json.loads(fmt.format(r)) for r in caplog.records if r.name.startswith("fitpilot")]


def one(caplog: pytest.LogCaptureFixture, name: str) -> dict[str, Any]:
    (found,) = [e for e in all_events(caplog) if e["event"] == name]
    return found


def raw(caplog: pytest.LogCaptureFixture) -> str:
    fmt = JsonFormatter()
    return "\n".join(fmt.format(r) for r in caplog.records if not r.name.startswith("httpx"))


def assert_no_free_text(value: Any, path: str = "") -> None:
    if isinstance(value, str):
        assert not any(ch.isspace() for ch in value), f"free text at {path}: {value!r}"
    elif isinstance(value, dict):
        for k, v in value.items():
            assert_no_free_text(k, f"{path}.key")
            assert_no_free_text(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            assert_no_free_text(v, f"{path}[{i}]")


# --- 1. failed plan generation -------------------------------------------------------------------


def test_failed_plan_generation_is_diagnosable(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    sub, h = plan_helpers.member(api)
    caplog.set_level(logging.INFO)
    with plan_helpers.llm(FakeReply.unavailable("timeout")):
        r = plan_helpers.generate(api, h)
    assert r.status_code == 503

    failed = one(caplog, "plan.generation_failed")
    assert failed["level"] == "warning"
    assert (failed["reason"], failed["cause"]) == ("ai_unavailable", "timeout")
    assert failed["provider"] == "fake" and failed["model"]
    assert failed["prompt_version"] == "plan-v1"
    assert isinstance(failed["latency_ms"], float)
    assert failed["user_id"] == str(sub)
    assert failed["request_id"] == r.headers["x-request-id"]
    # the model call itself is tied to the same request
    assert one(caplog, "llm.call")["request_id"] == failed["request_id"]
    assert_no_free_text(failed)


def test_unexpected_plan_generation_error_logs_its_type_only(
    api: TestClient, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, h = plan_helpers.member(api)
    caplog.set_level(logging.INFO)

    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("echoes secret profile text")

    monkeypatch.setattr("app.services.plans.service.generate_plan", boom)
    with plan_helpers.llm(FakeReply.ok(VALID_PLAN)), pytest.raises(RuntimeError):
        plan_helpers.generate(api, h)

    failed = one(caplog, "plan.generation_failed")
    assert failed["level"] == "error"
    assert (failed["reason"], failed["cause"]) == ("internal_error", "RuntimeError")
    assert_no_free_text(failed)
    assert "secret profile text" not in raw(caplog)


# --- 2. rejected plan (needs_review) -------------------------------------------------------------


def test_rejected_plan_is_diagnosable(api: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    _, h = plan_helpers.member(api)
    caplog.set_level(logging.INFO)
    bad = plan()
    bad["days"] = bad["days"][:1]
    with plan_helpers.llm(FakeReply.ok(bad), FakeReply.ok(bad)):
        r = plan_helpers.generate(api, h)
    assert r.status_code == 202 and r.json()["status"] == "needs_review"

    escalated = one(caplog, "plan.escalated")
    assert escalated["level"] == "warning"
    assert escalated["plan_id"] == r.json()["id"] and escalated["status"] == "needs_review"
    assert escalated["issue_codes"] == ["days_count"] and escalated["attempts"] == 2
    assert escalated["prompt_version"] == "plan-v1" and escalated["tokens_in"] > 0
    assert isinstance(escalated["latency_ms"], (int, float))
    assert_no_free_text(escalated)
    out = raw(caplog)
    assert "training days" not in out  # the validator's message stays in the stored row
    assert bad["rationale"] not in out


# --- 3. pose-tracking failure --------------------------------------------------------------------


def test_tracking_failure_is_diagnosable(api: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    h = member(api)
    sid = start(api, h)
    send(
        api,
        h,
        sid,
        [
            rep(sid, 0, 0, conf=0.8123),
            event("tracking_degraded", sid, reason="low_light", duration_ms=2500),
            event("tracking_degraded", sid, reason="no_person", duration_ms=1000),
            event("tracking_degraded", sid, reason="low_light", duration_ms=500),
            set_completed(sid, 0, 1, note="my knee hurt a bit"),
        ],
    )
    caplog.set_level(logging.INFO)
    r = api.post(f"{SESSIONS}/{sid}/complete", json={"note": "felt dizzy today"}, headers=h)
    assert r.status_code == 200

    failure = one(caplog, "session.tracking_unreliable")
    assert failure["level"] == "warning" and failure["session_id"] == sid
    assert (failure["spans"], failure["degraded_ms"]) == (3, 4000)
    assert failure["reasons"] == {"low_light": 2, "no_person": 1}
    assert failure["exercise_ids"] == ["bodyweight_squat"] and failure["counted_reps"] == 1
    assert failure["request_id"] == r.headers["x-request-id"]
    assert_no_free_text(failure)
    out = raw(caplog)
    for secret in ("my knee hurt", "felt dizzy", "0.8123"):
        assert secret not in out


def test_reliable_session_logs_no_tracking_failure(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    h = member(api)
    sid = start(api, h)
    send(api, h, sid, [rep(sid, 0, 0), set_completed(sid, 0, 1)])
    caplog.set_level(logging.INFO)
    api.post(f"{SESSIONS}/{sid}/complete", json={}, headers=h)
    names = [e["event"] for e in all_events(caplog)]
    assert "session.completed" in names and "session.tracking_unreliable" not in names
