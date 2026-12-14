"""`GET /api/v1/admin/system-health` (FR-13, M5 S6): platform admins only (everyone else gets the
same 404 as an unknown route, ADR-0016 §2), aggregates only, no ids or text in the response."""

import json
import re
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.metrics import metrics
from app.models import User, UserRole
from app.schemas.system_health import SystemHealth
from tests.auth_helpers import bearer
from tests.db.session_helpers import (
    SESSIONS,
    SQUAT,
    event,
    member,
    rep,
    send,
    set_completed,
    set_logged,
    start,
)

HEALTH = "/api/v1/admin/system-health"


@pytest.fixture(autouse=True)
def fresh_metrics() -> Iterator[None]:
    metrics.reset()
    yield
    metrics.reset()


def user_with_role(db: Session, role: UserRole) -> dict[str, str]:
    sub = uuid.uuid4()
    db.add(User(id=sub, role=role))
    db.flush()
    return bearer(sub)


def complete(api: TestClient, h: dict[str, str], sid: str, **body: object) -> None:
    r = api.post(f"{SESSIONS}/{sid}/complete", json=body, headers=h)
    assert r.status_code == 200, r.text


# --- role gate -----------------------------------------------------------------------------------


def test_anonymous_is_401(api: TestClient) -> None:
    assert api.get(HEALTH).status_code == 401


@pytest.mark.parametrize("role", [UserRole.member, UserRole.trainer, UserRole.gym_admin])
def test_every_other_role_gets_the_same_404_as_an_unknown_route(
    api: TestClient, db: Session, role: UserRole
) -> None:
    h = user_with_role(db, role)
    r = api.get(HEALTH, headers=h)
    unknown = api.get("/api/v1/admin/no-such-thing", headers=h)
    assert r.status_code == 404 == unknown.status_code
    assert r.json() == unknown.json()


def test_platform_admin_reads_it(api: TestClient, db: Session) -> None:
    r = api.get(HEALTH, headers=user_with_role(db, UserRole.platform_admin))
    assert r.status_code == 200, r.text
    body = SystemHealth.model_validate(r.json())
    assert body.service.name == "fitpilot-api" and body.service.env == "test"
    assert body.readiness.status == "ready" and body.readiness.reason is None
    assert body.window.minutes == 60 and body.tracking.window_days == 7


# --- http counters -------------------------------------------------------------------------------


def test_http_counters_use_route_templates_never_raw_paths(api: TestClient, db: Session) -> None:
    h = member(api)
    sid = start(api, h)
    missing = uuid.uuid4()
    assert api.get(f"{SESSIONS}/{missing}", headers=h).status_code == 404
    api.get(f"/api/v1/nope/{missing}", headers=h)

    body = api.get(HEALTH, headers=user_with_role(db, UserRole.platform_admin)).json()
    routes = {(r["method"], r["route"]): r for r in body["http"]["window"]["routes"]}
    one = routes[("GET", "/api/v1/workout-sessions/{session_id}")]
    assert one["requests"] == 1 and one["client_errors"] == 1
    assert routes[("GET", "unmatched")]["client_errors"] == 1
    assert routes[("POST", "/api/v1/workout-sessions")]["requests"] == 1
    out = json.dumps(body)
    assert str(missing) not in out and sid not in out


# --- tracking reliability ------------------------------------------------------------------------


def test_tracking_reliability_from_completed_sessions_only(api: TestClient, db: Session) -> None:
    # A: camera, one low-light span, then completed
    a = member(api)
    sa = start(api, a)
    send(
        api,
        a,
        sa,
        [
            rep(sa, 0, 0, conf=0.8),
            rep(sa, 0, 1, conf=0.9),
            event("tracking_degraded", sa, reason="low_light", duration_ms=2500),
            set_completed(sa, 0, 2),
        ],
    )
    complete(api, a, sa, note="a private note about my knee")
    # B: camera, reliable throughout
    b = member(api)
    sb = start(api, b)
    send(api, b, sb, [rep(sb, 0, 0, conf=0.7), set_completed(sb, 0, 1)])
    complete(api, b, sb)
    # C: typed sets only, no camera
    c = member(api)
    sc = start(api, c)
    send(api, c, sc, [set_logged(sc, 0, SQUAT, reps=5)])
    complete(api, c, sc)
    # D: unreliable but never completed: not counted
    d = member(api)
    sd = start(api, d)
    send(api, d, sd, [event("tracking_degraded", sd, reason="no_person", duration_ms=9000)])

    body = api.get(HEALTH, headers=user_with_role(db, UserRole.platform_admin)).json()
    t = body["tracking"]
    assert (t["sessions_completed"], t["sessions_using_camera"]) == (3, 2)
    assert (t["sessions_with_unreliable_tracking"], t["unreliable_share"]) == (1, 0.5)
    assert t["reasons"] == [{"reason": "low_light", "spans": 1, "duration_ms": 2500}]
    (squat,) = t["exercises"]
    assert squat["exercise_id"] == SQUAT
    assert (squat["sessions_using_camera"], squat["sessions_with_unreliable_tracking"]) == (2, 1)
    assert squat["tracking_degraded_ms"] == 2500
    assert squat["avg_tracking_confidence"] == pytest.approx((0.85 + 0.7) / 2, abs=0.001)

    out = json.dumps(body)
    for secret in (sa, sb, sc, sd, "a private note"):
        assert secret not in out


def test_no_member_ids_anywhere_in_the_response(api: TestClient, db: Session) -> None:
    h = member(api)
    sid = start(api, h)
    send(api, h, sid, [rep(sid, 0, 0), set_completed(sid, 0, 1)])
    complete(api, h, sid)
    admin_sub = uuid.uuid4()
    db.add(User(id=admin_sub, role=UserRole.platform_admin))
    db.flush()
    r = api.get(HEALTH, headers={**bearer(admin_sub), "X-Request-ID": "trace-me-123"})
    out = r.text
    member_sub = h["Authorization"]  # the bearer token itself must not appear either
    assert member_sub.split(" ")[1] not in out
    assert str(admin_sub) not in out and "trace-me-123" not in out and sid not in out
    # no UUID-shaped value at all
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", out)
