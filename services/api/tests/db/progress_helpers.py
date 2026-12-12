"""Builders for the progress and adjustment tests (FR-10): members with a plan and sessions they
completed against it, recorded through the real API (set_logged events, then complete)."""

import uuid
from typing import Any

from fastapi.testclient import TestClient

from app.services.llm import FakeReply
from tests.db.plan_helpers import PLANS, generate, llm, member
from tests.db.session_helpers import SESSIONS, event, send, set_logged
from tests.llm_helpers import VALID_PLAN

PROGRESS = "/api/v1/progress"
ADJUSTMENTS = f"{PROGRESS}/adjustments"
PROPOSE = f"{ADJUSTMENTS}/propose"
CURRENT = f"{PLANS}/current"
SQUAT = "bodyweight_squat"
BRIDGE = "glute_bridge"
PLANK = "plank"

SetSpec = dict[str, Any]


def planned_member(api: TestClient) -> tuple[uuid.UUID, dict[str, str], dict[str, Any]]:
    """A member with an active generated plan: Mon/Wed/Fri, each squat 3x10, glute bridge 3x10,
    plank 3x30 s. Returns (user id, headers, the plan resource)."""
    sub, headers = member(api)
    with llm(FakeReply.ok(VALID_PLAN)):
        r = generate(api, headers)
    assert r.status_code == 201, r.text
    return sub, headers, r.json()


def sets(count: int, **fields: Any) -> list[SetSpec]:
    return [dict(fields) for _ in range(count)]


def do_session(
    api: TestClient,
    headers: dict[str, str],
    plan: dict[str, Any] | None,
    day_index: int,
    done: dict[str, list[SetSpec]],
    *,
    skip: tuple[str, ...] = (),
) -> str:
    """Start (against `plan`'s day, or free when plan is None), record the sets typed in, skip the
    named exercises and complete. Returns the session id."""
    body: dict[str, Any] = {}
    if plan is not None:
        body = {"training_plan_id": plan["id"], "plan_day_index": day_index}
    r = api.post(SESSIONS, json=body, headers=headers)
    assert r.status_code == 201, r.text
    sid = str(r.json()["id"])
    events: list[dict[str, Any]] = []
    for exercise_id, specs in done.items():
        for index, spec in enumerate(specs):
            events.append(set_logged(sid, index, exercise_id, **spec))
    for exercise_id in skip:
        events.append(event("exercise_skipped", sid, exercise_id=exercise_id, reason="no_time"))
    if events:
        assert send(api, headers, sid, events).status_code == 200
    assert api.post(f"{SESSIONS}/{sid}/complete", json={}, headers=headers).status_code == 200
    return sid


def full_day(api: TestClient, headers: dict[str, str], plan: dict[str, Any], day: int = 0) -> str:
    """A session in which every planned set of the fake plan's day was recorded as prescribed."""
    return do_session(
        api,
        headers,
        plan,
        day,
        {
            SQUAT: sets(3, reps=10),
            BRIDGE: sets(3, reps=10),
            PLANK: sets(3, duration_s=30),
        },
    )
