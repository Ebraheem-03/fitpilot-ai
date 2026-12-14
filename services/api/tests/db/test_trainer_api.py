"""M5 S3: the trainer API (FR-11, FR-10, FR-02; ADR-0016 §2-§4).

A trainer reads and changes only the members assigned to them, while the member's membership is
active and they agreed to share. Everyone else gets 404. A trainer sees training data only (plan,
versions, workout summaries, progress), never nutrition, allergies, chats, consent records or
profile constraints. A trainer's change is validated like any change, saved as a new active
version with the reason (which the member sees) and audited without the reason.
"""

import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.main import app
from app.models import (
    GymMembership,
    MembershipStatus,
    PlanSource,
    PlanStatus,
    TrainingPlanRecord,
)
from app.services.llm import FakeReply
from tests.auth_helpers import SUPABASE_URL
from tests.db.gym_helpers import assign, join
from tests.db.plan_helpers import generate, llm
from tests.db.progress_helpers import full_day
from tests.db.session_helpers import SESSIONS, send, set_logged
from tests.db.test_plan_modification import adjust, modify, swap
from tests.db.trainer_helpers import (
    MEMBERS,
    PLANS,
    World,
    audit_rows,
    log_events,
    log_text,
    outsiders,
)
from tests.llm_helpers import plan

REASON = "Knees first: fewer squats this week"


def change(
    api: TestClient,
    headers: dict[str, str],
    member_id: uuid.UUID,
    *edits: dict[str, Any],
    reason: str | None = REASON,
    key: str | None = None,
) -> Any:
    body: dict[str, Any] = {"edits": list(edits) or [adjust(sets=4)]}
    if reason is not None:
        body["reason"] = reason
    return api.post(
        f"{MEMBERS}/{member_id}/plan-modifications",
        json=body,
        headers={**headers, "Idempotency-Key": key or f"trainer-{uuid.uuid4()}"},
    )


def versions(db: Session, member_id: uuid.UUID) -> list[TrainingPlanRecord]:
    return list(
        db.scalars(
            select(TrainingPlanRecord)
            .where(TrainingPlanRecord.user_id == member_id)
            .order_by(TrainingPlanRecord.version)
        )
    )


# --- denial matrix first ------------------------------------------------------------------------


def test_anonymous_requests_are_401(api: TestClient) -> None:
    some = uuid.uuid4()
    assert api.get(MEMBERS).status_code == 401
    assert api.get(f"{MEMBERS}/{some}").status_code == 401
    r = api.post(
        f"{MEMBERS}/{some}/plan-modifications",
        json={"edits": [adjust(sets=4)], "reason": "x"},
        headers={"Idempotency-Key": "trainer-key-0001"},
    )
    assert r.status_code == 401


def test_nobody_but_the_assigned_trainer_reaches_the_member(
    api: TestClient, db: Session, world: World
) -> None:
    target = world.member.id
    before = len(versions(db, target))
    for who in outsiders(world):
        assert api.get(f"{MEMBERS}/{target}", headers=who.headers).status_code == 404
        r = change(api, who.headers, target)
        assert r.status_code == 404, r.text
        assert r.json()["detail"]["code"] == "not_found"
    assert len(versions(db, target)) == before
    assert audit_rows(db, "plan.modified_by_trainer") == []


def test_only_trainers_have_a_member_list(api: TestClient, world: World) -> None:
    for who in (world.admin_a, world.member, world.other_member):
        assert api.get(MEMBERS, headers=who.headers).status_code == 404
    assert api.get(MEMBERS, headers=world.bystander.headers).json() == []
    far = api.get(MEMBERS, headers=world.foreign_trainer.headers).json()
    assert [m["gym_id"] for m in far] == [str(world.gym_b.id)]


def test_an_unknown_member_id_is_404(api: TestClient, world: World) -> None:
    assert api.get(f"{MEMBERS}/{uuid.uuid4()}", headers=world.coach.headers).status_code == 404


def test_access_ends_when_the_member_leaves_pauses_or_withdraws_consent(
    api: TestClient, db: Session, world: World
) -> None:
    url = f"{MEMBERS}/{world.member.id}"
    membership = db.scalars(
        select(GymMembership).where(
            GymMembership.gym_id == world.gym_a.id, GymMembership.user_id == world.member.id
        )
    ).one()
    assert api.get(url, headers=world.coach.headers).status_code == 200

    membership.sharing_consented_at = None
    db.flush()
    assert api.get(url, headers=world.coach.headers).status_code == 404
    assert api.get(MEMBERS, headers=world.coach.headers).json() == []

    membership.sharing_consented_at = membership.created_at
    membership.status = MembershipStatus.paused
    db.flush()
    assert api.get(url, headers=world.coach.headers).status_code == 404

    # leaving deletes the membership (and, by cascade, the assignment)
    db.execute(delete(GymMembership).where(GymMembership.id == membership.id))
    db.expire_all()
    assert api.get(url, headers=world.coach.headers).status_code == 404
    assert change(api, world.coach.headers, world.member.id).status_code == 404


# --- reading ------------------------------------------------------------------------------------


def test_the_member_list_shows_engagement_and_plan_state(
    api: TestClient, db: Session, world: World
) -> None:
    plan_body = api.get(f"{PLANS}/current", headers=world.member.headers).json()
    full_day(api, world.member.headers, plan_body)
    rows = api.get(MEMBERS, headers=world.coach.headers).json()
    assert len(rows) == 1
    row = rows[0]
    assert row["member_id"] == str(world.member.id)
    assert row["gym_id"] == str(world.gym_a.id)
    assert row["display_name"] == "Sam"
    assert row["membership_status"] == "active"
    assert row["sessions_last_30_days"] == 1
    assert row["last_completed_at"] is not None
    assert row["open_escalations"] == 0
    assert row["plan_status"] == "active"


def test_plan_status_needs_review_and_none(api: TestClient, db: Session, world: World) -> None:
    bad = plan()
    bad["days"] = bad["days"][:1]
    with llm(FakeReply.ok(bad), FakeReply.ok(bad)):
        assert generate(api, world.member.headers).status_code == 202
    row = api.get(MEMBERS, headers=world.coach.headers).json()[0]
    assert row["plan_status"] == "needs_review"
    assert row["open_escalations"] == 1  # the system raised one (S4)

    # a member with no plan at all
    assign(db, world.gym_a.id, world.coach.user, world.other_member.user)
    for record in versions(db, world.other_member.id):
        db.delete(record)
    db.flush()
    rows = {r["member_id"]: r for r in api.get(MEMBERS, headers=world.coach.headers).json()}
    assert rows[str(world.other_member.id)]["plan_status"] == "none"
    assert rows[str(world.other_member.id)]["last_completed_at"] is None


def test_member_detail_has_plan_versions_sessions_and_progress(
    api: TestClient, world: World
) -> None:
    plan_body = api.get(f"{PLANS}/current", headers=world.member.headers).json()
    session_id = full_day(api, world.member.headers, plan_body)
    r = api.get(f"{MEMBERS}/{world.member.id}", headers=world.coach.headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["member"]["member_id"] == str(world.member.id)
    assert body["current_plan"]["id"] == plan_body["id"]
    assert body["current_plan"]["plan"] == plan_body["plan"]
    assert [
        (v["version"], v["source"], v["status"], v["reason"]) for v in body["plan_versions"]
    ] == [(1, "generated", "active", None)]
    assert [s["session_id"] for s in body["recent_sessions"]] == [session_id]
    assert body["progress"]["consistency"]["sessions_completed"] == 1


FORBIDDEN_WORDS = ("nutrition", "allerg", "meal", "chat", "consent", "conversation", "injur")
FORBIDDEN_PROFILE_KEYS = {"equipment", "experience_level", "primary_goal", "session_minutes"}


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def test_no_nutrition_chat_consent_or_profile_fields_anywhere(
    api: TestClient, world: World
) -> None:
    listing = api.get(MEMBERS, headers=world.coach.headers).json()
    detail = api.get(f"{MEMBERS}/{world.member.id}", headers=world.coach.headers).json()
    for body in (listing, detail):
        keys = _keys(body)
        assert not [k for k in keys for w in FORBIDDEN_WORDS if w in k.lower()], keys
        assert not keys & FORBIDDEN_PROFILE_KEYS
    assert set(detail) == {"member", "current_plan", "plan_versions", "recent_sessions", "progress"}


def test_recent_sessions_are_capped_at_ten(api: TestClient, world: World) -> None:
    plan_body = api.get(f"{PLANS}/current", headers=world.member.headers).json()
    for _ in range(11):
        full_day(api, world.member.headers, plan_body)
    body = api.get(f"{MEMBERS}/{world.member.id}", headers=world.coach.headers).json()
    assert len(body["recent_sessions"]) == 10
    assert body["member"]["sessions_last_30_days"] == 11


# --- changing the plan --------------------------------------------------------------------------


def test_the_trainer_change_is_a_new_active_version_with_an_audit_row(
    api: TestClient, db: Session, world: World
) -> None:
    old = api.get(f"{PLANS}/current", headers=world.member.headers).json()
    r = change(api, world.coach.headers, world.member.id, adjust(sets=4))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "active" and body["source"] == "trainer"
    assert body["reason"] == REASON and body["parent_plan_id"] == old["id"]
    assert [(c["kind"], c["after"]["sets"]) for c in body["changes"]] == [("adjust", 4)]

    rows = versions(db, world.member.id)
    assert [(v.version, v.status, v.source) for v in rows] == [
        (1, PlanStatus.superseded, PlanSource.generated),
        (2, PlanStatus.active, PlanSource.trainer),
    ]
    [event] = audit_rows(db, "plan.modified_by_trainer")
    assert event.actor_id == world.coach.id and event.actor_role.value == "trainer"
    assert event.gym_id == world.gym_a.id and event.target_id == rows[1].id
    assert event.details == {
        "member_id": str(world.member.id),
        "plan_id": str(rows[1].id),
        "parent_plan_id": str(rows[0].id),
        "expired_proposal_id": None,
        "edit_count": 1,
    }
    assert REASON not in str(event.details)


def test_the_member_sees_that_their_trainer_changed_the_plan_and_why(
    api: TestClient, world: World
) -> None:
    assert change(api, world.coach.headers, world.member.id).status_code == 201
    current = api.get(f"{PLANS}/current", headers=world.member.headers).json()
    assert (current["source"], current["reason"]) == ("trainer", REASON)
    history = api.get(PLANS, headers=world.member.headers).json()
    assert [(p["version"], p["source"]) for p in history] == [(2, "trainer"), (1, "generated")]


def test_a_rejected_change_is_422_and_saves_nothing(
    api: TestClient, db: Session, world: World
) -> None:
    before = len(versions(db, world.member.id))
    r = change(api, world.coach.headers, world.member.id, swap("barbell_back_squat_nope"))
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "plan_change_invalid"
    assert {i["code"] for i in detail["issues"]} == {"catalogue"}
    # a medical claim in the reason is refused like any other source's
    r = change(api, world.coach.headers, world.member.id, reason="Rehab for your injury")
    assert r.status_code == 422
    assert {i["code"] for i in r.json()["detail"]["issues"]} == {"medical_claim"}
    assert len(versions(db, world.member.id)) == before
    assert audit_rows(db, "plan.modified_by_trainer") == []


@pytest.mark.parametrize("reason", [None, "", "   ", "x" * 201])
def test_a_reason_is_required(api: TestClient, world: World, reason: str | None) -> None:
    r = change(api, world.coach.headers, world.member.id, reason=reason)
    assert r.status_code == 422


def test_the_same_idempotency_key_replays_once(api: TestClient, db: Session, world: World) -> None:
    first = change(api, world.coach.headers, world.member.id, key="trainer-change-0001")
    again = change(api, world.coach.headers, world.member.id, key="trainer-change-0001")
    assert first.status_code == 201 and again.status_code == 200
    assert again.headers["Idempotent-Replayed"] == "true"
    assert again.json()["id"] == first.json()["id"]
    assert len(audit_rows(db, "plan.modified_by_trainer")) == 1
    other = change(
        api, world.coach.headers, world.member.id, adjust(sets=5), key="trainer-change-0001"
    )
    assert other.status_code == 409
    assert other.json()["detail"]["code"] == "idempotency_key_reused"


def test_a_trainer_change_expires_the_members_pending_proposal(
    api: TestClient, db: Session, world: World
) -> None:
    """Decision: the trainer's change wins. The pending proposal was based on the plan the trainer
    replaced, so it expires (as after a regeneration) and stays in the history."""
    r = api.post(
        f"{PLANS}/modifications",
        json={"edits": [adjust(rest_s=90)], "reason": "Longer rests"},
        headers={**world.member.headers, "Idempotency-Key": "member-proposal-1"},
    )
    assert r.status_code == 201 and r.json()["status"] == "proposed"
    proposal_id = r.json()["id"]

    assert change(api, world.coach.headers, world.member.id).status_code == 201
    statuses = {str(v.id): v.status for v in versions(db, world.member.id)}
    assert statuses[proposal_id] is PlanStatus.expired
    assert api.get(f"{PLANS}/proposals", headers=world.member.headers).json() == []
    confirm = api.post(f"{PLANS}/{proposal_id}/confirm", headers=world.member.headers)
    assert confirm.status_code == 409
    [event] = audit_rows(db, "plan.modified_by_trainer")
    assert event.details["expired_proposal_id"] == proposal_id


def test_a_rejected_trainer_change_leaves_the_pending_proposal_alone(
    api: TestClient, db: Session, world: World
) -> None:
    r = api.post(
        f"{PLANS}/modifications",
        json={"edits": [adjust(rest_s=90)]},
        headers={**world.member.headers, "Idempotency-Key": "member-proposal-2"},
    )
    proposal_id = r.json()["id"]
    assert change(api, world.coach.headers, world.member.id, swap("nope")).status_code == 422
    statuses = {str(v.id): v.status for v in versions(db, world.member.id)}
    assert statuses[proposal_id] is PlanStatus.proposed


def test_a_member_without_an_active_plan_is_plan_not_found(
    api: TestClient, db: Session, world: World
) -> None:
    assign(db, world.gym_a.id, world.coach.user, world.other_member.user)
    for record in versions(db, world.other_member.id):
        db.delete(record)
    db.flush()
    r = change(api, world.coach.headers, world.other_member.id)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "plan_not_found"


def test_a_reassigned_member_belongs_to_the_new_trainer_only(
    api: TestClient, db: Session, world: World
) -> None:
    from app.repositories import gym_operations as gym_repo

    current = gym_repo.active_assignment(db, world.gym_a.id, world.member.id)
    assert current is not None
    current.ended_at = current.created_at
    db.flush()
    assign(db, world.gym_a.id, world.bystander.user, world.member.user)
    url = f"{MEMBERS}/{world.member.id}"
    assert api.get(url, headers=world.coach.headers).status_code == 404
    assert api.get(url, headers=world.bystander.headers).status_code == 200


def test_a_trainer_in_two_gyms_sees_each_member_through_its_own_gym(
    api: TestClient, db: Session, world: World
) -> None:
    join(db, world.gym_b.id, world.coach.user, display_name="Coach")
    rows = api.get(MEMBERS, headers=world.coach.headers).json()
    assert [r["gym_id"] for r in rows] == [str(world.gym_a.id)]


def test_logs_carry_ids_but_never_the_reason_or_names(
    api: TestClient, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="fitpilot")
    api.get(MEMBERS, headers=world.coach.headers)
    api.get(f"{MEMBERS}/{world.member.id}", headers=world.coach.headers)
    assert change(api, world.coach.headers, world.member.id).status_code == 201
    text = log_text(caplog)
    assert REASON not in text and "Sam" not in text
    names = {e["event"] for e in log_events(caplog)}
    assert {"trainer.members_listed", "trainer.member_viewed", "trainer.plan_changed"} <= names


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def test_workout_summaries_reach_the_trainer_without_the_members_notes(
    api: TestClient, world: World
) -> None:
    """Review finding (M5): a member's free-text notes are theirs; the trainer gets the training
    data (sets, ratings, cues) of each workout, never the session or set notes."""
    plan_body = api.get(f"{PLANS}/current", headers=world.member.headers).json()
    headers = world.member.headers
    r = api.post(
        SESSIONS, json={"training_plan_id": plan_body["id"], "plan_day_index": 0}, headers=headers
    )
    sid = str(r.json()["id"])
    events = [set_logged(sid, 0, "bodyweight_squat", reps=10, note="SET NOTE about my knee")]
    assert send(api, headers, sid, events).status_code == 200
    done = api.post(
        f"{SESSIONS}/{sid}/complete",
        json={"perceived_difficulty": 7, "note": "SESSION NOTE about my week"},
        headers=headers,
    )
    assert done.status_code == 200, done.text
    # the member still has their notes
    own = api.get(f"{SESSIONS}/{sid}", headers=headers).json()
    assert "SESSION NOTE" in str(own)

    r = api.get(f"{MEMBERS}/{world.member.id}", headers=world.coach.headers)
    assert r.status_code == 200, r.text
    [summary] = r.json()["recent_sessions"]
    assert summary["perceived_difficulty"] == 7
    assert summary["exercises"][0]["total_reps"] == 10
    assert "note" not in _keys(summary)
    assert "SESSION NOTE" not in r.text and "SET NOTE" not in r.text


# --- the daily change cap, per source class (M5 review) ------------------------------------------


@pytest.fixture
def two_a_day(api: TestClient) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        supabase_url=SUPABASE_URL, plan_modifications_per_day=2
    )
    return  # the api fixture clears the overrides afterwards


def test_a_trainers_changes_do_not_use_up_the_members_allowance(
    api: TestClient, world: World, two_a_day: None
) -> None:
    for sets in (4, 2):
        assert (
            change(api, world.coach.headers, world.member.id, adjust(sets=sets)).status_code == 201
        )
    capped = change(api, world.coach.headers, world.member.id, adjust(sets=5))
    assert capped.status_code == 429  # the trainer has their own daily cap for this member
    assert capped.json()["detail"]["code"] == "modification_limit_reached"
    # the member's own allowance is untouched
    for sets in (3, 4):
        r = modify(api, world.member.headers, adjust(sets=sets), apply=True)
        assert r.status_code == 201, r.text


def test_a_member_at_their_cap_does_not_block_the_trainer(
    api: TestClient, world: World, two_a_day: None
) -> None:
    for sets in (4, 2):
        assert modify(api, world.member.headers, adjust(sets=sets), apply=True).status_code == 201
    assert modify(api, world.member.headers, adjust(sets=5), apply=True).status_code == 429
    r = change(api, world.coach.headers, world.member.id, adjust(sets=3))
    assert r.status_code == 201, r.text
