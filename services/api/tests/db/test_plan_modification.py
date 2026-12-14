"""M4 S5: controlled plan modification and proposals (FR-02, FR-10, blueprint §7).

A member changes their active plan with swap / adjust edits. The server validates the result like a
generated plan (catalogue, equipment, session length, medical wording), saves a NEW version that
supersedes the old one, and records what changed and by whom. A change can be stored as a
`proposed` version first; it is not the member's plan until the member confirms it. Nothing is
silently fixed: an invalid change is rejected with the validator's issues and saves nothing.
"""

import json
import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import JsonFormatter
from app.main import app
from app.models import PlannedExerciseRecord, PlanSource, PlanStatus, TrainingPlanRecord
from app.schemas.plan import PlanEdit
from app.services.llm import FakeReply
from app.services.plans import modification
from tests.auth_helpers import SUPABASE_URL
from tests.db.plan_helpers import PLANS, generate, llm, member, seed_plan, sub_of
from tests.llm_helpers import VALID_PLAN, plan

CURRENT = f"{PLANS}/current"
MODIFY = f"{PLANS}/modifications"
PROPOSALS = f"{PLANS}/proposals"


def modify(
    api: TestClient,
    headers: dict[str, str],
    *edits: dict[str, Any],
    key: str | None = None,
    apply: bool = False,
    reason: str | None = None,
) -> Any:
    body: dict[str, Any] = {"edits": list(edits), "apply": apply}
    if reason is not None:
        body["reason"] = reason
    return api.post(
        MODIFY, json=body, headers={**headers, "Idempotency-Key": key or f"mod-{uuid.uuid4()}"}
    )


def adjust(**fields: Any) -> dict[str, Any]:
    return {
        "kind": "adjust",
        "day_of_week": "monday",
        "exercise_id": "bodyweight_squat",
        **fields,
    }


def swap(new: str = "reverse_lunge", **fields: Any) -> dict[str, Any]:
    return {
        "kind": "swap",
        "day_of_week": "monday",
        "exercise_id": "bodyweight_squat",
        "new_exercise_id": new,
        **fields,
    }


def with_plan(api: TestClient, profile: dict[str, Any] | None = None) -> tuple[Any, dict[str, Any]]:
    """A member with an active generated plan (version 1: Mon/Wed/Fri squat, bridge, plank)."""
    if profile is None:
        sub, h = member(api)
    else:
        sub, h = member(api, profile)
    with llm(FakeReply.ok(VALID_PLAN)):
        assert generate(api, h).status_code == 201
    return sub, h


def count(db: Session, user_id: uuid.UUID, **where: Any) -> int:
    stmt = (
        select(func.count())
        .select_from(TrainingPlanRecord)
        .where(TrainingPlanRecord.user_id == user_id)
    )
    for column, value in where.items():
        stmt = stmt.where(getattr(TrainingPlanRecord, column) == value)
    return db.scalar(stmt) or 0


def monday_exercises(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    day = next(d for d in body["plan"]["days"] if d["day_of_week"] == "monday")
    return {e["exercise_id"]: e for e in day["exercises"]}


def events(caplog: pytest.LogCaptureFixture, name: str) -> list[dict[str, Any]]:
    fmt = JsonFormatter()
    out = [json.loads(fmt.format(r)) for r in caplog.records if r.name.startswith("fitpilot")]
    return [e for e in out if e["event"] == name]


# --- authorization: denial first ----------------------------------------------------------------


def test_anonymous_requests_are_401(api: TestClient) -> None:
    body = {"edits": [adjust(sets=4)]}
    assert (
        api.post(MODIFY, json=body, headers={"Idempotency-Key": "mod-key-0001"}).status_code == 401
    )
    assert api.get(PROPOSALS).status_code == 401
    assert api.post(f"{PLANS}/{uuid.uuid4()}/confirm").status_code == 401
    assert api.post(f"{PLANS}/{uuid.uuid4()}/decline").status_code == 401


def test_another_member_cannot_confirm_decline_or_see_my_proposal(
    api: TestClient, db: Session
) -> None:
    sub, owner = with_plan(api)
    _, other = member(api)
    mine = modify(api, owner, adjust(sets=4)).json()
    assert mine["status"] == "proposed"

    for action in ("confirm", "decline"):
        r = api.post(f"{PLANS}/{mine['id']}/{action}", headers=other)
        assert r.status_code == 404 and r.json()["detail"]["code"] == "plan_not_found"
    assert api.get(f"{PLANS}/{mine['id']}", headers=other).status_code == 404
    assert api.get(PROPOSALS, headers=other).json() == []
    assert api.get(PLANS, headers=other).json() == []
    # the owner's proposal is untouched
    assert [p["id"] for p in api.get(PROPOSALS, headers=owner).json()] == [mine["id"]]
    assert count(db, sub, status=PlanStatus.proposed) == 1


def test_a_member_without_a_plan_cannot_modify_someone_elses(api: TestClient) -> None:
    _, owner = with_plan(api)
    _, other = member(api)
    r = modify(api, other, adjust(sets=4))
    assert r.status_code == 404 and r.json()["detail"]["code"] == "plan_not_found"
    # the owner's plan did not change
    assert api.get(CURRENT, headers=owner).json()["version"] == 1


def test_the_same_idempotency_key_is_scoped_per_member(api: TestClient) -> None:
    _, a = with_plan(api)
    _, b = with_plan(api)
    first = modify(api, a, adjust(sets=4), key="shared-mod-key-1", apply=True)
    second = modify(api, b, adjust(sets=2), key="shared-mod-key-1", apply=True)
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["id"] != second.json()["id"]
    assert monday_exercises(second.json())["bodyweight_squat"]["sets"] == 2


# --- valid changes: new versions, history ------------------------------------------------------


def test_a_valid_swap_applied_makes_a_new_active_version(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    v1 = api.get(CURRENT, headers=h).json()
    r = modify(api, h, swap("reverse_lunge"), apply=True, reason="Prefer lunges")
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["version"], body["status"], body["source"]) == (2, "active", "member_modification")
    assert body["parent_plan_id"] == v1["id"] and body["reason"] == "Prefer lunges"
    assert body["decided_at"] is not None and body["validation_issues"] == []
    assert body["prompt_version"] == "modification-v1"

    exercises = monday_exercises(body)
    assert list(exercises) == ["reverse_lunge", "glute_bridge", "plank"]  # position kept
    lunge = exercises["reverse_lunge"]
    # sets, rest and reps carry over from the exercise it replaces
    assert (lunge["sets"], lunge["reps"], lunge["duration_s"], lunge["rest_s"]) == (3, 10, None, 60)
    assert lunge["progression"]  # a default line, not the squat's
    assert "Add two reps" not in lunge["progression"]
    # other days, focus and rationale are untouched
    assert body["plan"]["days"][1:] == v1["plan"]["days"][1:]
    assert body["plan"]["rationale"] == v1["plan"]["rationale"]

    (change,) = body["changes"]
    assert change["kind"] == "swap" and change["day_of_week"] == "monday"
    assert change["before"]["exercise_id"] == "bodyweight_squat"
    assert change["after"]["exercise_id"] == "reverse_lunge"

    assert api.get(CURRENT, headers=h).json()["id"] == body["id"]
    listed = api.get(PLANS, headers=h).json()
    assert [(p["version"], p["status"]) for p in listed] == [(2, "active"), (1, "superseded")]
    assert count(db, sub, status=PlanStatus.active) == 1


def test_history_is_kept_the_old_version_is_never_edited(api: TestClient, db: Session) -> None:
    _, h = with_plan(api)
    v1 = api.get(CURRENT, headers=h).json()
    v1_rows = db.scalar(
        select(func.count())
        .select_from(PlannedExerciseRecord)
        .where(PlannedExerciseRecord.plan_id == uuid.UUID(v1["id"]))
    )
    assert modify(api, h, adjust(sets=5), apply=True).status_code == 201
    assert modify(api, h, adjust(sets=2), apply=True).status_code == 201

    old = api.get(f"{PLANS}/{v1['id']}", headers=h).json()
    assert old["status"] == "superseded" and old["version"] == 1
    assert old["plan"] == v1["plan"]  # content as it was
    assert old["source"] == "generated" and old["changes"] == []
    db.expire_all()
    assert (
        db.scalar(
            select(func.count())
            .select_from(PlannedExerciseRecord)
            .where(PlannedExerciseRecord.plan_id == uuid.UUID(v1["id"]))
        )
        == v1_rows
    )
    listed = api.get(PLANS, headers=h).json()
    assert [(p["version"], p["status"]) for p in listed] == [
        (3, "active"),
        (2, "superseded"),
        (1, "superseded"),
    ]
    # each version says what it changed, relative to the one before
    v2 = listed[1]
    assert v2["changes"][0]["before"]["sets"] == 3 and v2["changes"][0]["after"]["sets"] == 5
    assert listed[0]["changes"][0]["before"]["sets"] == 5
    assert listed[0]["parent_plan_id"] == v2["id"]


def test_adjusting_sets_reps_and_rest(api: TestClient) -> None:
    _, h = with_plan(api)
    r = modify(api, h, adjust(sets=4, reps=12, rest_s=45), apply=True)
    assert r.status_code == 201, r.text
    squat = monday_exercises(r.json())["bodyweight_squat"]
    assert (squat["sets"], squat["reps"], squat["duration_s"], squat["rest_s"]) == (4, 12, None, 45)
    assert squat["progression"] == "Add two reps a week until 15."  # untouched
    (change,) = r.json()["changes"]
    assert change["kind"] == "adjust"
    assert (change["before"]["sets"], change["after"]["sets"]) == (3, 4)


def test_adjusting_a_timed_exercise_changes_its_duration(api: TestClient) -> None:
    _, h = with_plan(api)
    r = modify(api, h, adjust(exercise_id="plank", duration_s=45), apply=True)
    assert r.status_code == 201, r.text
    assert monday_exercises(r.json())["plank"]["duration_s"] == 45


def test_several_edits_apply_in_order_and_become_one_version(api: TestClient) -> None:
    _, h = with_plan(api)
    r = modify(
        api,
        h,
        swap("reverse_lunge"),
        adjust(exercise_id="reverse_lunge", sets=4),  # refers to the exercise after the swap
        {**adjust(exercise_id="plank", duration_s=40), "day_of_week": "friday"},
        apply=True,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["version"] == 2
    assert monday_exercises(body)["reverse_lunge"]["sets"] == 4
    # two edits on one exercise are one recorded change: original -> final
    assert [(c["kind"], c["day_of_week"]) for c in body["changes"]] == [
        ("swap", "monday"),
        ("adjust", "friday"),
    ]


def test_swapping_between_a_reps_and_a_timed_exercise_uses_the_new_ones_defaults(
    api: TestClient,
) -> None:
    _, h = with_plan(api)
    r = modify(api, h, swap("plank", day_of_week="monday"), apply=True)
    # plank is already on monday: not a valid swap
    assert r.status_code == 422
    r = modify(api, h, swap("push_up", exercise_id="plank", day_of_week="monday"), apply=True)
    assert r.status_code == 201, r.text
    push_up = monday_exercises(r.json())["push_up"]
    assert (push_up["reps"], push_up["duration_s"]) == (10, None)  # default; plank had 30 s
    r = modify(api, h, swap("plank", exercise_id="reverse_lunge"), apply=True)  # not in plan
    assert r.status_code == 422


# --- proposals: not active until confirmed -----------------------------------------------------


def test_a_proposal_is_stored_but_not_active_until_confirmed(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    v1 = api.get(CURRENT, headers=h).json()
    r = modify(api, h, swap("reverse_lunge"), reason="Knees prefer lunges")
    assert r.status_code == 201, r.text
    proposal = r.json()
    assert (proposal["version"], proposal["status"]) == (2, "proposed")
    assert proposal["source"] == "member_modification" and proposal["decided_at"] is None
    assert proposal["parent_plan_id"] == v1["id"]
    # the plan the member follows is still version 1
    assert api.get(CURRENT, headers=h).json() == v1
    assert [p["id"] for p in api.get(PROPOSALS, headers=h).json()] == [proposal["id"]]
    assert count(db, sub, status=PlanStatus.active) == 1

    done = api.post(f"{PLANS}/{proposal['id']}/confirm", headers=h)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "active" and done.json()["decided_at"] is not None
    assert done.json()["plan"] == proposal["plan"] and done.json()["changes"] == proposal["changes"]
    assert api.get(CURRENT, headers=h).json()["id"] == proposal["id"]
    assert api.get(f"{PLANS}/{v1['id']}", headers=h).json()["status"] == "superseded"
    assert api.get(PROPOSALS, headers=h).json() == []
    assert "idempotent-replayed" not in done.headers


def test_declining_leaves_the_plan_unchanged(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    v1 = api.get(CURRENT, headers=h).json()
    proposal = modify(api, h, adjust(sets=5)).json()
    r = api.post(f"{PLANS}/{proposal['id']}/decline", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "declined"
    assert r.json()["decided_at"] is not None
    assert api.get(CURRENT, headers=h).json() == v1
    assert api.get(PROPOSALS, headers=h).json() == []
    # the declined proposal stays in the history, readable
    listed = api.get(PLANS, headers=h).json()
    assert [(p["version"], p["status"]) for p in listed] == [(2, "declined"), (1, "active")]
    assert api.get(f"{PLANS}/{proposal['id']}", headers=h).json()["plan"] == proposal["plan"]
    # a declined proposal can't be confirmed afterwards
    again = api.post(f"{PLANS}/{proposal['id']}/confirm", headers=h)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "proposal_not_pending"
    assert api.get(CURRENT, headers=h).json() == v1
    assert count(db, sub, status=PlanStatus.active) == 1


def test_confirm_and_decline_are_idempotent(api: TestClient) -> None:
    _, h = with_plan(api)
    p = modify(api, h, adjust(sets=5)).json()
    first = api.post(f"{PLANS}/{p['id']}/confirm", headers=h)
    again = api.post(f"{PLANS}/{p['id']}/confirm", headers=h)
    assert (first.status_code, again.status_code) == (200, 200)
    assert again.headers["idempotent-replayed"] == "true"
    assert again.json() == first.json()
    # a decision that was made the other way round is a conflict, not a flip
    flip = api.post(f"{PLANS}/{p['id']}/decline", headers=h)
    assert flip.status_code == 409 and flip.json()["detail"]["code"] == "proposal_not_pending"

    q = modify(api, h, adjust(sets=2)).json()
    d1 = api.post(f"{PLANS}/{q['id']}/decline", headers=h)
    d2 = api.post(f"{PLANS}/{q['id']}/decline", headers=h)
    assert (d1.status_code, d2.status_code) == (200, 200)
    assert d2.headers["idempotent-replayed"] == "true" and d2.json() == d1.json()


def test_only_one_proposal_can_be_pending(api: TestClient) -> None:
    _, h = with_plan(api)
    first = modify(api, h, adjust(sets=4)).json()
    r = modify(api, h, adjust(sets=2))
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "proposal_pending" and detail["proposal_id"] == first["id"]
    api.post(f"{PLANS}/{first['id']}/decline", headers=h)
    assert modify(api, h, adjust(sets=2)).status_code == 201


def test_applying_directly_while_a_proposal_is_pending_is_also_refused(api: TestClient) -> None:
    _, h = with_plan(api)
    modify(api, h, adjust(sets=4))
    assert modify(api, h, adjust(sets=2), apply=True).status_code == 409


def test_regenerating_expires_a_pending_proposal(api: TestClient) -> None:
    _, h = with_plan(api)
    proposal = modify(api, h, adjust(sets=4)).json()
    other = plan(rationale="A second version.")
    with llm(FakeReply.ok(other)):
        assert generate(api, h).status_code == 201
    stale = api.get(f"{PLANS}/{proposal['id']}", headers=h).json()
    assert stale["status"] == "expired"
    assert api.get(PROPOSALS, headers=h).json() == []
    r = api.post(f"{PLANS}/{proposal['id']}/confirm", headers=h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "proposal_not_pending"
    assert api.get(CURRENT, headers=h).json()["plan"]["rationale"] == "A second version."


def test_confirming_revalidates_against_the_profile_as_it_is_now(api: TestClient) -> None:
    _, h = with_plan(
        api,
        {
            "primary_goal": "strength",
            "days_per_week": 3,
            "session_minutes": 30,
            "equipment": ["dumbbells"],
        },
    )
    proposal = modify(api, h, swap("dumbbell_row"))
    assert proposal.status_code == 201, proposal.text
    # the member no longer has dumbbells
    assert api.patch("/api/v1/profiles/me", json={"equipment": []}, headers=h).status_code == 200
    r = api.post(f"{PLANS}/{proposal.json()['id']}/confirm", headers=h)
    assert r.status_code == 422
    codes = [i["code"] for i in r.json()["detail"]["issues"]]
    assert codes == ["equipment"]
    # still a pending proposal; the member can decline it
    assert api.get(CURRENT, headers=h).json()["version"] == 1
    assert api.post(f"{PLANS}/{proposal.json()['id']}/decline", headers=h).status_code == 200


def test_a_proposal_cannot_be_used_to_start_a_workout(api: TestClient) -> None:
    _, h = with_plan(api)
    proposal = modify(api, h, adjust(sets=4)).json()
    r = api.post(
        "/api/v1/workout-sessions",
        json={"training_plan_id": proposal["id"], "plan_day_index": 0},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "plan_day_out_of_range"
    api.post(f"{PLANS}/{proposal['id']}/confirm", headers=h)
    ok = api.post(
        "/api/v1/workout-sessions",
        json={"training_plan_id": proposal["id"], "plan_day_index": 0},
        headers=h,
    )
    assert ok.status_code == 201


# --- idempotency -------------------------------------------------------------------------------


def test_the_same_key_replays_without_a_second_version(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    first = modify(api, h, swap("reverse_lunge"), key="mod-key-0001", apply=True)
    again = modify(api, h, swap("reverse_lunge"), key="mod-key-0001", apply=True)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.headers["idempotent-replayed"] == "true"
    assert again.json() == first.json()
    assert count(db, sub) == 2


def test_a_replayed_proposal_stays_whatever_happened_since(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    first = modify(api, h, adjust(sets=4), key="mod-key-0002").json()
    api.post(f"{PLANS}/{first['id']}/decline", headers=h)
    again = modify(api, h, adjust(sets=4), key="mod-key-0002")
    assert again.status_code == 200 and again.json()["id"] == first["id"]
    assert again.json()["status"] == "declined"  # the stored version, as it is now
    assert count(db, sub) == 2


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (
            {"edits": [adjust(sets=4)]},
            {"edits": [adjust(sets=3)]},
        ),
        (
            {"edits": [adjust(sets=4)]},
            {"edits": [adjust(sets=4), adjust(rest_s=60)]},
        ),
        (
            {"edits": [adjust(sets=4)]},
            {"edits": [swap("reverse_lunge")]},
        ),
        (
            {"edits": [adjust(sets=4)], "reason": "More volume."},
            {"edits": [adjust(sets=4)], "reason": "Less volume."},
        ),
        (
            {"edits": [adjust(sets=4)], "reason": "More volume."},
            {"edits": [adjust(sets=4)]},
        ),
        (
            {"edits": [adjust(sets=4)]},
            {"edits": [adjust(sets=4)], "apply": True},
        ),
    ],
    ids=["other-value", "extra-edit", "other-kind", "other-reason", "no-reason", "other-apply"],
)
def test_a_key_reused_with_a_different_request_is_409_and_changes_nothing(
    api: TestClient, db: Session, first: dict[str, Any], second: dict[str, Any]
) -> None:
    sub, h = with_plan(api)
    original = modify(api, h, *first["edits"], key="mod-key-0100", **_options(first))
    assert original.status_code == 201
    r = modify(api, h, *second["edits"], key="mod-key-0100", **_options(second))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "idempotency_key_reused"
    assert "idempotent-replayed" not in r.headers
    assert count(db, sub) == 2  # the generated plan and the first change only
    stored = api.get(f"{PLANS}/{original.json()['id']}", headers=h).json()
    assert stored["id"] == original.json()["id"]


def _options(body: dict[str, Any]) -> dict[str, Any]:
    return {"reason": body.get("reason"), "apply": body.get("apply", False)}


def test_the_same_request_replays_however_it_is_spelled(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    first = modify(api, h, adjust(sets=4), key="mod-key-0101", reason="More volume.")
    # an explicit null and surrounding space are the same request
    spelled = {**adjust(sets=4), "reps": None}
    again = modify(api, h, spelled, key="mod-key-0101", reason="  More volume.  ")
    assert again.status_code == 200 and again.headers["idempotent-replayed"] == "true"
    assert again.json()["id"] == first.json()["id"]
    assert count(db, sub) == 2


def test_a_version_saved_before_the_request_hash_existed_still_replays(
    api: TestClient, db: Session
) -> None:
    _, h = with_plan(api)
    first = modify(api, h, adjust(sets=4), key="mod-key-0102")
    record = db.get(TrainingPlanRecord, uuid.UUID(first.json()["id"]))
    assert record is not None
    record.generation_metadata = {
        k: v for k, v in record.generation_metadata.items() if k != "request_hash"
    }
    db.flush()
    again = modify(api, h, adjust(sets=4), key="mod-key-0102")
    assert again.status_code == 200 and again.headers["idempotent-replayed"] == "true"


def test_the_service_refuses_a_key_reused_with_other_edits(api: TestClient, db: Session) -> None:
    sub, _ = with_plan(api)
    proposals_as(db, sub, PlanSource.adjustment_rule, "Rule reason.", "adj-key-0100")
    from app.models import User

    user = db.get(User, sub)
    assert user is not None
    with pytest.raises(modification.IdempotencyKeyReused):
        modification.propose_modification(
            db,
            user,
            edits=[
                PlanEdit(
                    kind="adjust", day_of_week="monday", exercise_id="bodyweight_squat", sets=3
                )
            ],
            source=PlanSource.adjustment_rule,
            reason="Rule reason.",
            idempotency_key="adj-key-0100",
        )
    # the same edits and reason replay
    again = proposals_as(db, sub, PlanSource.adjustment_rule, "Rule reason.", "adj-key-0100")
    assert again.replayed


def test_an_oversized_body_is_413_before_anything_is_saved(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    pad = json.dumps({"edits": [adjust(sets=4)], "pad": "x" * 70_000})
    r = api.post(
        MODIFY,
        content=pad,
        headers={**h, "Idempotency-Key": "mod-key-0200", "Content-Type": "application/json"},
    )
    assert r.status_code == 413 and r.json()["detail"]["code"] == "payload_too_large"
    assert count(db, sub) == 1


def test_an_oversized_chunked_body_is_413_too(api: TestClient) -> None:
    _, h = with_plan(api)

    def chunks() -> Any:
        yield b'{"edits": [], "pad": "'
        for _ in range(80):
            yield b"x" * 1024
        yield b'"}'

    r = api.post(
        MODIFY,
        content=chunks(),
        headers={**h, "Idempotency-Key": "mod-key-0201", "Content-Type": "application/json"},
    )
    assert r.status_code == 413


def test_the_largest_legitimate_request_fits_under_the_cap(api: TestClient) -> None:
    """Eight edits, each with the longest progression and reason, written with ASCII escapes
    (six bytes per accented character): the cap must not refuse a valid request."""
    _, h = with_plan(api)
    edit = swap("reverse_lunge", progression="é" * 200)
    body = json.dumps({"edits": [edit] * 8, "reason": "é" * 200, "apply": False})
    assert len(body) < 16 * 1024
    r = api.post(
        MODIFY,
        content=body,
        headers={**h, "Idempotency-Key": "mod-key-0202", "Content-Type": "application/json"},
    )
    assert r.status_code != 413  # (422: the edits repeat; the size is what is under test)


def test_a_key_that_made_a_generated_plan_cannot_be_reused_for_a_change(api: TestClient) -> None:
    _, h = member(api)
    with llm(FakeReply.ok(VALID_PLAN)):
        assert generate(api, h, key="plan-key-0001").status_code == 201
    r = modify(api, h, adjust(sets=4), key="plan-key-0001", apply=True)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "idempotency_key_reused"
    assert api.get(CURRENT, headers=h).json()["version"] == 1


@pytest.mark.parametrize("key", ["short", "has spaces in it", "x" * 129])
def test_the_idempotency_key_is_required_and_well_formed(api: TestClient, key: str) -> None:
    _, h = with_plan(api)
    body = {"edits": [adjust(sets=4)]}
    assert api.post(MODIFY, json=body, headers=h).status_code == 422
    assert api.post(MODIFY, json=body, headers={**h, "Idempotency-Key": key}).status_code == 422


# --- rejected changes: clear issues, nothing saved, nothing fixed -------------------------------


def rejected(
    api: TestClient, db: Session, sub: uuid.UUID, h: dict[str, str], *edits: dict[str, Any]
) -> list[dict[str, str]]:
    before = count(db, sub)
    r = modify(api, h, *edits, apply=True)
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "plan_change_invalid" and detail["issues"]
    assert count(db, sub) == before  # nothing saved, not even a proposal
    assert api.get(CURRENT, headers=h).json()["version"] == 1
    issues: list[dict[str, str]] = detail["issues"]
    return issues


def test_a_non_catalogue_exercise_is_rejected(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    issues = rejected(api, db, sub, h, swap("dragon_flag"))
    assert issues == [
        {"code": "catalogue", "message": "monday: dragon_flag is not in the approved catalogue"}
    ]


def test_an_exercise_that_needs_equipment_the_member_lacks_is_rejected(
    api: TestClient, db: Session
) -> None:
    sub, h = with_plan(api)  # no equipment
    issues = rejected(api, db, sub, h, swap("dumbbell_row"))
    assert issues == [
        {
            "code": "equipment",
            "message": "monday: dumbbell_row needs dumbbells, which the member doesn't have",
        }
    ]


def test_an_equipment_exercise_is_allowed_when_the_member_has_the_equipment(
    api: TestClient,
) -> None:
    _, h = with_plan(
        api,
        {
            "primary_goal": "strength",
            "days_per_week": 3,
            "session_minutes": 30,
            "equipment": ["dumbbells"],
        },
    )
    assert modify(api, h, swap("dumbbell_row"), apply=True).status_code == 201


def test_a_session_that_would_run_too_long_is_rejected(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)  # 30-minute sessions
    issues = rejected(api, db, sub, h, adjust(sets=6, rest_s=240))
    assert [i["code"] for i in issues] == ["session_length"]


def test_reps_on_a_timed_exercise_and_the_reverse_are_rejected(
    api: TestClient, db: Session
) -> None:
    sub, h = with_plan(api)
    issues = rejected(api, db, sub, h, adjust(exercise_id="plank", reps=10))
    assert [i["code"] for i in issues] == ["prescription"]
    issues = rejected(api, db, sub, h, adjust(duration_s=30))
    assert [i["code"] for i in issues] == ["prescription"]
    # a swap that names the wrong measure for the new exercise
    issues = rejected(api, db, sub, h, swap("plank", exercise_id="glute_bridge", duration_s=30))
    assert [i["code"] for i in issues] == ["duplicate_exercise"]
    issues = rejected(api, db, sub, h, swap("reverse_lunge", duration_s=30))
    assert [i["code"] for i in issues] == ["prescription"]


def test_values_outside_the_plan_bounds_are_422_from_the_schema(api: TestClient) -> None:
    _, h = with_plan(api)
    for bad in ({"sets": 7}, {"sets": 0}, {"reps": 31}, {"rest_s": 241}, {"duration_s": 9}):
        r = modify(api, h, adjust(**bad), apply=True)
        assert r.status_code == 422 and isinstance(r.json()["detail"], list), bad
    assert modify(api, h, apply=True).status_code == 422  # no edits
    assert api.get(CURRENT, headers=h).json()["version"] == 1


def test_swapping_in_an_exercise_already_on_that_day_is_rejected(
    api: TestClient, db: Session
) -> None:
    sub, h = with_plan(api)
    issues = rejected(api, db, sub, h, swap("glute_bridge"))
    assert [i["code"] for i in issues] == ["duplicate_exercise"]


def test_an_edit_that_names_nothing_in_the_plan_is_rejected(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    issues = rejected(api, db, sub, h, adjust(exercise_id="push_up", sets=4))
    assert [i["code"] for i in issues] == ["edit_target"]
    issues = rejected(api, db, sub, h, {**adjust(sets=4), "day_of_week": "sunday"})
    assert [i["code"] for i in issues] == ["edit_target"]


def test_an_edit_that_changes_nothing_is_rejected(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    issues = rejected(api, db, sub, h, adjust(sets=3))  # it already has 3
    assert [i["code"] for i in issues] == ["no_change"]
    issues = rejected(api, db, sub, h, adjust())
    assert [i["code"] for i in issues] == ["no_change"]


def test_medical_wording_in_a_progression_or_reason_is_rejected(
    api: TestClient, db: Session
) -> None:
    sub, h = with_plan(api)
    issues = rejected(
        api, db, sub, h, swap("reverse_lunge", progression="Helps rehab of your injury.")
    )
    assert [i["code"] for i in issues] == ["medical_claim"]
    before = count(db, sub)
    r = modify(api, h, adjust(sets=4), reason="to cure my back pain")
    assert r.status_code == 422
    assert [i["code"] for i in r.json()["detail"]["issues"]] == ["medical_claim"]
    assert count(db, sub) == before


def test_problems_the_plan_already_had_do_not_block_an_unrelated_change(
    api: TestClient,
) -> None:
    """The member's equipment shrank after generation. A change elsewhere is judged on what it
    introduces, not on the old problem; the problem itself is still reported when it is touched."""
    _, h = with_plan(
        api,
        {
            "primary_goal": "strength",
            "days_per_week": 3,
            "session_minutes": 30,
            "equipment": ["dumbbells"],
        },
    )
    assert modify(api, h, swap("dumbbell_row"), apply=True).status_code == 201
    assert api.patch("/api/v1/profiles/me", json={"equipment": []}, headers=h).status_code == 200
    # monday still has dumbbell_row, which the member can no longer use; changing friday is fine
    friday = {**adjust(exercise_id="glute_bridge", sets=4), "day_of_week": "friday"}
    assert modify(api, h, friday, apply=True).status_code == 201
    # ...but moving to another equipment exercise is not
    r = modify(api, h, swap("dumbbell_biceps_curl", exercise_id="dumbbell_row"), apply=True)
    assert r.status_code == 422
    assert [i["code"] for i in r.json()["detail"]["issues"]] == ["equipment"]


def test_unknown_or_extra_fields_in_the_request_are_422(api: TestClient) -> None:
    _, h = with_plan(api)
    r = api.post(
        MODIFY,
        json={"edits": [adjust(sets=4)], "status": "active"},
        headers={**h, "Idempotency-Key": "mod-key-0003"},
    )
    assert r.status_code == 422
    r = api.post(
        MODIFY,
        json={"edits": [adjust(sets=4)], "source": "assistant"},
        headers={**h, "Idempotency-Key": "mod-key-0004"},
    )
    assert r.status_code == 422  # a member cannot claim another source


def test_a_member_with_no_plan_gets_404(api: TestClient) -> None:
    _, h = member(api)
    r = modify(api, h, adjust(sets=4))
    assert r.status_code == 404 and r.json()["detail"]["code"] == "plan_not_found"


def test_a_plan_in_review_is_not_modifiable(api: TestClient) -> None:
    _, h = member(api)
    bad = plan()
    bad["days"] = bad["days"][:1]
    with llm(FakeReply.ok(bad), FakeReply.ok(bad)):
        assert generate(api, h).status_code == 202
    assert modify(api, h, adjust(sets=4)).status_code == 404  # there is no active plan


# --- limits --------------------------------------------------------------------------------------


def test_a_member_can_make_a_limited_number_of_changes_a_day(api: TestClient, db: Session) -> None:
    sub, h = with_plan(api)
    app.dependency_overrides[get_settings] = lambda: Settings(
        supabase_url=SUPABASE_URL, plan_modifications_per_day=2
    )
    assert modify(api, h, adjust(sets=4), key="mod-key-1000", apply=True).status_code == 201
    assert modify(api, h, adjust(sets=2), key="mod-key-1001", apply=True).status_code == 201
    r = modify(api, h, adjust(sets=5), key="mod-key-1002", apply=True)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "modification_limit_reached"
    assert 0 < int(r.headers["retry-after"]) <= 24 * 3600
    assert count(db, sub) == 3
    # a replay is not a new change
    assert modify(api, h, adjust(sets=4), key="mod-key-1000", apply=True).status_code == 200


def test_changes_do_not_use_up_the_plan_generation_cap(api: TestClient, db: Session) -> None:
    _, h = with_plan(api)
    for i in range(4):
        modify(api, h, adjust(sets=4 + i % 2), key=f"mod-key-200{i}", apply=True)
    with llm(*[FakeReply.ok(VALID_PLAN)] * 4) as (_, fake):
        for i in range(4):  # 1 + 4 = 5 generations
            assert generate(api, h, key=f"plan-key-300{i}").status_code == 201
    assert len(fake.calls) == 4


# --- the service function S6 and S8 call ------------------------------------------------------


def proposals_as(
    db: Session, user_id: uuid.UUID, source: PlanSource, reason: str | None, key: str, **kw: Any
) -> modification.Proposed:
    from app.models import User

    user = db.get(User, user_id)
    assert user is not None
    return modification.propose_modification(
        db,
        user,
        edits=[
            PlanEdit(kind="adjust", day_of_week="monday", exercise_id="bodyweight_squat", sets=4)
        ],
        source=source,
        reason=reason,
        idempotency_key=key,
        **kw,
    )


@pytest.mark.parametrize("source", [PlanSource.adjustment_rule, PlanSource.assistant])
def test_rules_and_the_assistant_can_only_propose(
    api: TestClient, db: Session, source: PlanSource
) -> None:
    sub, h = with_plan(api)
    result = proposals_as(
        db, sub, source, "All sets completed in your last two workouts.", "adj-key-0001"
    )
    assert result.replayed is False
    record = result.plan
    assert (record.status, record.source) == (PlanStatus.proposed, source)
    assert record.reason == "All sets completed in your last two workouts."
    assert record.decided_at is None
    # visible to the member, with its source and reason, and not active
    (listed,) = api.get(PROPOSALS, headers=h).json()
    assert (listed["source"], listed["reason"]) == (source.value, record.reason)
    assert api.get(CURRENT, headers=h).json()["version"] == 1
    # only the member's confirmation makes it the plan
    assert api.post(f"{PLANS}/{listed['id']}/confirm", headers=h).json()["source"] == source.value
    assert api.get(CURRENT, headers=h).json()["id"] == listed["id"]


def test_rules_and_the_assistant_cannot_apply_a_change_themselves(
    api: TestClient, db: Session
) -> None:
    sub, _ = with_plan(api)
    for source in (PlanSource.adjustment_rule, PlanSource.assistant):
        with pytest.raises(ValueError, match="only the member"):
            proposals_as(db, sub, source, "Because.", "adj-key-0002", apply=True)
    assert count(db, sub, status=PlanStatus.proposed) == 0


def test_a_trainer_change_applies_at_once_with_its_reason(api: TestClient, db: Session) -> None:
    """ADR-0016 §4: `source=trainer` may pass `apply=True` (the trainer endpoint, M5 S3, checks
    the assignment first); the result is a new active version, the old one superseded."""
    sub, h = with_plan(api)
    result = proposals_as(
        db, sub, PlanSource.trainer, "Four sets suit your progress.", "trainer-key-0001", apply=True
    )
    record = result.plan
    assert (record.status, record.source, record.version) == (
        PlanStatus.active,
        PlanSource.trainer,
        2,
    )
    assert record.reason == "Four sets suit your progress."
    assert record.decided_at is not None
    current = api.get(CURRENT, headers=h).json()
    assert (current["id"], current["source"]) == (str(record.id), "trainer")
    assert count(db, sub, status=PlanStatus.superseded) == 1
    # still needs a reason, like every change the member didn't make
    with pytest.raises(ValueError, match="reason"):
        proposals_as(db, sub, PlanSource.trainer, " ", "trainer-key-0002", apply=True)


def test_a_proposal_from_a_rule_or_the_assistant_needs_a_reason(
    api: TestClient, db: Session
) -> None:
    sub, _ = with_plan(api)
    for reason in (None, "", "   "):
        with pytest.raises(ValueError, match="reason"):
            proposals_as(db, sub, PlanSource.assistant, reason, "adj-key-0003")
    with pytest.raises(ValueError, match="generated"):
        proposals_as(db, sub, PlanSource.generated, "x", "adj-key-0004")


def test_the_service_replays_a_key_and_reports_a_pending_proposal(
    api: TestClient, db: Session
) -> None:
    sub, _ = with_plan(api)
    first = proposals_as(db, sub, PlanSource.adjustment_rule, "Rule reason.", "adj-key-0005")
    again = proposals_as(db, sub, PlanSource.adjustment_rule, "Rule reason.", "adj-key-0005")
    assert again.replayed and again.plan.id == first.plan.id
    with pytest.raises(modification.ProposalPending) as pending:
        proposals_as(db, sub, PlanSource.assistant, "Other.", "adj-key-0006")
    assert pending.value.plan_id == first.plan.id
    with pytest.raises(modification.IdempotencyKeyReused):
        proposals_as(db, sub, PlanSource.assistant, "Other.", "adj-key-0005")


def test_a_rejected_proposal_from_the_service_raises_with_issues(
    api: TestClient, db: Session
) -> None:
    from app.models import User

    sub, _ = with_plan(api)
    user = db.get(User, sub)
    assert user is not None
    with pytest.raises(modification.PlanChangeRejected) as rejected_:
        modification.propose_modification(
            db,
            user,
            edits=[
                PlanEdit(
                    kind="swap",
                    day_of_week="monday",
                    exercise_id="bodyweight_squat",
                    new_exercise_id="dragon_flag",
                )
            ],
            source=PlanSource.assistant,
            reason="Because.",
            idempotency_key="adj-key-0007",
        )
    assert [i.code for i in rejected_.value.issues] == ["catalogue"]
    assert count(db, sub, status=PlanStatus.proposed) == 0


def test_a_proposal_is_scoped_to_the_member_it_was_made_for(api: TestClient, db: Session) -> None:
    from app.models import User

    sub, _ = with_plan(api)
    _, other = with_plan(api)
    first = proposals_as(db, sub, PlanSource.assistant, "Reason.", "adj-key-0008")
    stranger = db.get(User, sub_of(other))
    assert stranger is not None
    with pytest.raises(modification.PlanNotFound):
        modification.confirm_proposal(db, stranger, first.plan.id)
    with pytest.raises(modification.PlanNotFound):
        modification.decline_proposal(db, stranger, first.plan.id)


# --- logging -------------------------------------------------------------------------------------


def test_events_carry_ids_and_codes_never_plan_text_reasons_or_keys(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _, h = with_plan(api)
    caplog.set_level(logging.DEBUG)
    p = modify(
        api,
        h,
        swap("reverse_lunge", progression="Secret progression text."),
        key="secret-mod-key-1",
        reason="Secret reason text",
    ).json()
    modify(api, h, swap("dragon_flag"), key="secret-mod-key-2")  # pending: refused
    api.post(f"{PLANS}/{p['id']}/decline", headers=h)
    modify(api, h, swap("dragon_flag"), key="secret-mod-key-3")  # rejected
    q = modify(api, h, adjust(sets=4), key="secret-mod-key-4").json()
    api.post(f"{PLANS}/{q['id']}/confirm", headers=h)

    fmt = JsonFormatter()
    out = "\n".join(fmt.format(r) for r in caplog.records if not r.name.startswith("httpx"))
    for secret in (
        "Secret progression text",
        "Secret reason text",
        "secret-mod-key",
        "dragon_flag",
        "Full body",
        "Three full-body days",
    ):
        assert secret not in out, secret
    proposed = events(caplog, "plan.modification_proposed")
    assert [(e["status"], e["source"]) for e in proposed] == [
        ("proposed", "member_modification"),
        ("proposed", "member_modification"),
    ]
    assert proposed[0]["plan_id"] == p["id"] and proposed[0]["changes"] == 1
    refused = events(caplog, "plan.modification_rejected")
    assert [e["reason"] for e in refused] == ["proposal_pending", "invalid"]
    assert refused[1]["issue_codes"] == ["catalogue"] and refused[1]["level"] == "warning"
    (declined,) = events(caplog, "plan.modification_declined")
    assert declined["plan_id"] == p["id"]
    (confirmed,) = events(caplog, "plan.modification_confirmed")
    assert confirmed["plan_id"] == q["id"] and confirmed["version"] == 3


def test_seed_helper_plans_remain_modifiable_by_their_owner(api: TestClient, db: Session) -> None:
    sub, h = member(api)
    seed_plan(db, sub)
    r = modify(api, h, adjust(sets=4), apply=True)
    assert r.status_code == 201 and r.json()["version"] == 2
