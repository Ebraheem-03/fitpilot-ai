"""M5 S4: escalations, the human review path (FR-06, FR-11, FR-02; ADR-0016 §5).

Three sources: the system (a gym member's plan saved as `needs_review`), the member ("ask my
trainer") and the trainer. Only the member's current assigned trainer sees and handles them; the
member sees their own as codes and dates. Notes are never logged or audited, and a pain or
discomfort request leaves no linked log record that says so (only an aggregate counter).
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.logging import privacy_counters
from app.models import (
    Escalation,
    EscalationSource,
    EscalationStatus,
    GymMembership,
    MembershipStatus,
    UserRole,
    UserStatus,
)
from app.repositories import gym_operations as gym_repo
from app.services.gym_operations.escalations import PAIN_COUNTER, QUEUE_LIMIT
from app.services.llm import FakeReply
from tests.db.gym_helpers import assign, gym, join
from tests.db.plan_helpers import generate, llm, member
from tests.db.trainer_helpers import (
    ESCALATIONS,
    TRAINER_ESCALATIONS,
    World,
    audit_rows,
    log_events,
    log_text,
    outsiders,
)
from tests.llm_helpers import plan

NOTE = "My left knee clicks on the way down"
RESOLUTION_NOTE = "Shortened the range, see the new plan"
MINE = f"{ESCALATIONS}/me"


def ask(api: TestClient, headers: dict[str, str], **body: Any) -> Any:
    return api.post(ESCALATIONS, json={"reason_code": "plan_too_hard", **body}, headers=headers)


def count(db: Session, **where: Any) -> int:
    stmt = select(func.count()).select_from(Escalation)
    for column, value in where.items():
        stmt = stmt.where(getattr(Escalation, column) == value)
    return db.scalar(stmt) or 0


def needs_review(api: TestClient, headers: dict[str, str]) -> Any:
    bad = plan()
    bad["days"] = bad["days"][:1]
    with llm(FakeReply.ok(bad), FakeReply.ok(bad)):
        r = generate(api, headers)
    assert r.status_code == 202, r.text
    return r.json()


# --- the system: needs_review plans -------------------------------------------------------------


def test_a_gym_members_needs_review_plan_raises_one_escalation(
    api: TestClient, db: Session, world: World
) -> None:
    body = needs_review(api, world.member.headers)
    [row] = db.scalars(select(Escalation).where(Escalation.member_id == world.member.id)).all()
    assert row.source is EscalationSource.plan_needs_review
    assert (row.gym_id, row.plan_id, row.reason_code) == (
        world.gym_a.id,
        uuid.UUID(body["id"]),
        "days_count",
    )
    assert row.note is None
    [event] = audit_rows(db, "escalation.created")
    assert event.actor_id is None and event.actor_role.value == "system"
    assert event.details["source"] == "plan_needs_review"
    assert event.details["plan_id"] == body["id"]
    # the trainer sees it in the queue
    queue = api.get(TRAINER_ESCALATIONS, headers=world.coach.headers).json()
    assert [q["id"] for q in queue] == [str(row.id)]


def test_a_member_without_a_gym_gets_no_escalation(api: TestClient, db: Session) -> None:
    sub, headers = member(api)
    needs_review(api, headers)
    assert count(db, member_id=sub) == 0
    assert audit_rows(db, "escalation.created") == []


def test_a_member_who_does_not_share_with_the_gym_gets_no_escalation(
    api: TestClient, db: Session
) -> None:
    sub, headers = member(api)
    place = gym(db)
    from app.models import User

    who = db.get(User, sub)
    assert who is not None
    join(db, place.id, who, consented=False)
    needs_review(api, headers)
    assert count(db, member_id=sub) == 0


def test_an_active_plan_raises_nothing(api: TestClient, db: Session, world: World) -> None:
    from tests.llm_helpers import VALID_PLAN

    with llm(FakeReply.ok(VALID_PLAN)):
        assert generate(api, world.member.headers).status_code == 201
    assert count(db, member_id=world.member.id) == 0


# --- members ------------------------------------------------------------------------------------


def test_ask_my_trainer_creates_one_request_and_repeats_return_it(
    api: TestClient, db: Session, world: World
) -> None:
    r = ask(api, world.member.headers, note=NOTE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["source"] == "member_request" and body["status"] == "open"
    assert body["reason_code"] == "plan_too_hard" and body["gym_id"] == str(world.gym_a.id)
    assert body["safety_notice"] is False
    assert "note" not in body

    again = ask(api, world.member.headers, reason_code="other")
    assert again.status_code == 200 and again.headers["Idempotent-Replayed"] == "true"
    assert again.json()["id"] == body["id"]
    assert count(db, member_id=world.member.id) == 1
    [event] = audit_rows(db, "escalation.created")
    assert event.actor_id == world.member.id
    assert event.details == {
        "member_id": str(world.member.id),
        "source": "member_request",
        "plan_id": None,
        "has_note": True,
    }

    mine = api.get(MINE, headers=world.member.headers).json()
    assert [m["id"] for m in mine] == [body["id"]]


def test_a_new_request_is_possible_once_the_old_one_is_resolved(
    api: TestClient, world: World
) -> None:
    first = ask(api, world.member.headers).json()
    r = api.post(
        f"{TRAINER_ESCALATIONS}/{first['id']}/resolve",
        json={"resolution_code": "advice_given"},
        headers=world.coach.headers,
    )
    assert r.status_code == 200
    second = ask(api, world.member.headers)
    assert second.status_code == 201 and second.json()["id"] != first["id"]
    mine = api.get(MINE, headers=world.member.headers).json()
    assert {m["id"]: m["resolution_code"] for m in mine} == {
        first["id"]: "advice_given",
        second.json()["id"]: None,
    }


def test_no_trainer_is_409(api: TestClient, db: Session, world: World) -> None:
    # in a gym, but nobody is assigned
    r = ask(api, world.other_member.headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_trainer"
    # in no gym at all
    _, lone = member(api)
    assert ask(api, lone).status_code == 409
    # assigned, but the trainer's own membership is paused
    membership = gym_repo.get_membership(db, world.gym_a.id, world.coach.id)
    assert membership is not None
    membership.status = MembershipStatus.paused
    db.flush()
    assert ask(api, world.member.headers).status_code == 409
    # a gym the member names must be one where they have a trainer
    membership.status = MembershipStatus.active
    db.flush()
    assert ask(api, world.member.headers, gym_id=str(world.gym_b.id)).status_code == 409
    assert ask(api, world.member.headers, gym_id=str(world.gym_a.id)).status_code == 201
    assert count(db) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"reason_code": "my knee"},
        {"reason_code": "other", "note": "x" * 281},
        {"reason_code": "other", "note": "   "},
        {"reason_code": "other", "extra": 1},
    ],
)
def test_requests_take_fixed_codes_and_short_notes(
    api: TestClient, world: World, body: dict[str, Any]
) -> None:
    assert api.post(ESCALATIONS, json=body, headers=world.member.headers).status_code == 422


def test_a_members_list_shows_only_their_own(api: TestClient, world: World) -> None:
    ask(api, world.member.headers)
    assert api.get(MINE, headers=world.other_member.headers).json() == []
    assert api.get(MINE, headers=world.coach.headers).json() == []
    assert api.get(MINE).status_code == 401
    assert api.post(ESCALATIONS, json={"reason_code": "other"}).status_code == 401


def test_pain_requests_carry_the_safety_flag_and_no_linked_log(
    api: TestClient, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="fitpilot")
    before = privacy_counters.snapshot().get(PAIN_COUNTER, 0)
    r = ask(api, world.member.headers, reason_code="pain_or_discomfort", note=NOTE)
    assert r.status_code == 201
    assert r.json()["safety_notice"] is True
    assert api.get(MINE, headers=world.member.headers).json()[0]["safety_notice"] is True
    assert privacy_counters.snapshot().get(PAIN_COUNTER, 0) == before + 1
    text = log_text(caplog)
    assert "pain" not in text and NOTE not in text
    created = [e for e in log_events(caplog) if e["event"] == "escalation.created"]
    assert len(created) == 1 and set(created[0]) >= {"escalation_id", "source"}


def test_the_linked_log_is_the_same_for_every_reason(
    api: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    from tests.db.trainer_helpers import build_world

    shapes = []
    for reason in ("pain_or_discomfort", "technique_question"):
        w = build_world(api, db)
        caplog.clear()
        caplog.set_level(logging.INFO, logger="fitpilot")
        assert ask(api, w.member.headers, reason_code=reason).status_code == 201
        created = [e for e in log_events(caplog) if e["event"] == "escalation.created"]
        shapes.append(
            sorted((k, v) for k, v in created[0].items() if k not in {"escalation_id", "ts"})
        )
    # same keys and the same values but for the member and request ids
    first, second = dict(shapes[0]), dict(shapes[1])
    assert first.keys() == second.keys()
    differ = {k for k in first if first[k] != second[k]}
    assert differ <= {"user_id", "request_id"}, differ


# --- trainers -----------------------------------------------------------------------------------


def test_only_the_assigned_trainer_sees_and_handles_escalations(
    api: TestClient, db: Session, world: World
) -> None:
    eid = ask(api, world.member.headers, note=NOTE).json()["id"]
    for who in outsiders(world):
        listed = api.get(TRAINER_ESCALATIONS, headers=who.headers)
        assert listed.status_code == 404 or eid not in {e["id"] for e in listed.json()}
        assert (
            api.post(f"{TRAINER_ESCALATIONS}/{eid}/acknowledge", headers=who.headers).status_code
            == 404
        )
        r = api.post(
            f"{TRAINER_ESCALATIONS}/{eid}/resolve",
            json={"resolution_code": "no_change_needed"},
            headers=who.headers,
        )
        assert r.status_code == 404
    # members and admins have no queue at all
    for who in (world.member, world.admin_a, world.admin_b):
        assert api.get(TRAINER_ESCALATIONS, headers=who.headers).status_code == 404
    [row] = api.get(TRAINER_ESCALATIONS, headers=world.coach.headers).json()
    assert row["id"] == eid and row["note"] == NOTE
    assert audit_rows(db, "escalation.acknowledged") == []


def test_acknowledge_then_resolve_is_audited_with_codes_only(
    api: TestClient, db: Session, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="fitpilot")
    eid = ask(api, world.member.headers, note=NOTE).json()["id"]
    url = f"{TRAINER_ESCALATIONS}/{eid}"
    ack = api.post(f"{url}/acknowledge", headers=world.coach.headers)
    assert ack.status_code == 200 and ack.json()["status"] == "acknowledged"
    assert api.post(f"{url}/acknowledge", headers=world.coach.headers).status_code == 200
    assert len(audit_rows(db, "escalation.acknowledged")) == 1

    acked = api.get(
        TRAINER_ESCALATIONS, params={"status": "acknowledged"}, headers=world.coach.headers
    ).json()
    assert [e["id"] for e in acked] == [eid]
    assert (
        api.get(TRAINER_ESCALATIONS, params={"status": "open"}, headers=world.coach.headers).json()
        == []
    )

    body = {"resolution_code": "plan_changed", "note": RESOLUTION_NOTE}
    done = api.post(f"{url}/resolve", json=body, headers=world.coach.headers)
    assert done.status_code == 200, done.text
    resolved = done.json()
    assert resolved["status"] == "resolved" and resolved["resolution_code"] == "plan_changed"
    assert resolved["resolved_by"] == str(world.coach.id) and resolved["resolved_at"]
    assert api.post(f"{url}/resolve", json=body, headers=world.coach.headers).status_code == 200
    other = {"resolution_code": "referred_out"}
    conflict = api.post(f"{url}/resolve", json=other, headers=world.coach.headers)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "escalation_resolved"
    assert api.post(f"{url}/acknowledge", headers=world.coach.headers).status_code == 409

    [event] = audit_rows(db, "escalation.resolved")
    assert event.details == {
        "member_id": str(world.member.id),
        "resolution_code": "plan_changed",
        "has_note": True,
    }
    for row in audit_rows(db, "escalation.created") + audit_rows(db, "escalation.resolved"):
        assert NOTE not in str(row.details) and RESOLUTION_NOTE not in str(row.details)
        assert "reason_code" not in row.details
    text = log_text(caplog)
    assert NOTE not in text and RESOLUTION_NOTE not in text

    mine = api.get(MINE, headers=world.member.headers).json()[0]
    assert mine["status"] == "resolved" and mine["resolution_code"] == "plan_changed"
    # the trainer's answer is for the member: they see it on their own request, nothing else
    assert mine["resolution_note"] == RESOLUTION_NOTE
    assert "note" not in mine and "resolved_by" not in mine
    assert RESOLUTION_NOTE not in log_text(caplog)


def test_resolve_needs_a_fixed_code(api: TestClient, world: World) -> None:
    eid = ask(api, world.member.headers).json()["id"]
    r = api.post(
        f"{TRAINER_ESCALATIONS}/{eid}/resolve",
        json={"resolution_code": "fixed it"},
        headers=world.coach.headers,
    )
    assert r.status_code == 422


def test_a_trainer_can_raise_one_for_their_member_only(
    api: TestClient, db: Session, world: World
) -> None:
    body = {"member_id": str(world.member.id), "reason_code": "technique_question", "note": NOTE}
    r = api.post(TRAINER_ESCALATIONS, json=body, headers=world.coach.headers)
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "trainer" and r.json()["gym_id"] == str(world.gym_a.id)
    [event] = audit_rows(db, "escalation.created")
    assert event.actor_id == world.coach.id and event.details["source"] == "trainer"
    for who in outsiders(world):
        assert api.post(TRAINER_ESCALATIONS, json=body, headers=who.headers).status_code == 404
    unrelated = {**body, "member_id": str(world.other_member.id)}
    r = api.post(TRAINER_ESCALATIONS, json=unrelated, headers=world.coach.headers)
    assert r.status_code == 404
    assert count(db) == 1


def test_a_new_trainer_inherits_open_escalations_and_the_old_one_loses_them(
    api: TestClient, db: Session, world: World
) -> None:
    eid = ask(api, world.member.headers).json()["id"]
    current = gym_repo.active_assignment(db, world.gym_a.id, world.member.id)
    assert current is not None
    current.ended_at = current.created_at
    db.flush()
    assign(db, world.gym_a.id, world.bystander.user, world.member.user)

    assert api.get(TRAINER_ESCALATIONS, headers=world.coach.headers).json() == []
    assert (
        api.post(
            f"{TRAINER_ESCALATIONS}/{eid}/acknowledge", headers=world.coach.headers
        ).status_code
        == 404
    )
    queue = api.get(TRAINER_ESCALATIONS, headers=world.bystander.headers).json()
    assert [e["id"] for e in queue] == [eid]
    r = api.post(f"{TRAINER_ESCALATIONS}/{eid}/acknowledge", headers=world.bystander.headers)
    assert r.status_code == 200


def test_leaving_the_gym_deletes_escalations_and_their_notes(
    api: TestClient, db: Session, world: World
) -> None:
    ask(api, world.member.headers, note=NOTE)
    db.execute(
        delete(GymMembership).where(
            GymMembership.gym_id == world.gym_a.id, GymMembership.user_id == world.member.id
        )
    )
    db.expire_all()
    assert count(db, member_id=world.member.id) == 0
    assert api.get(MINE, headers=world.member.headers).json() == []
    assert api.get(TRAINER_ESCALATIONS, headers=world.coach.headers).json() == []


def test_open_escalations_count_in_the_member_list(api: TestClient, world: World) -> None:
    ask(api, world.member.headers)
    body = {"member_id": str(world.member.id), "reason_code": "other"}
    api.post(TRAINER_ESCALATIONS, json=body, headers=world.coach.headers)
    rows = api.get("/api/v1/trainer/members", headers=world.coach.headers).json()
    assert rows[0]["open_escalations"] == 2


# --- the queue's order and cap (M5 review) --------------------------------------------------------


def _resolved(db: Session, world: World, n: int, start: datetime) -> list[uuid.UUID]:
    rows = [
        Escalation(
            gym_id=world.gym_a.id,
            member_id=world.member.id,
            source=EscalationSource.trainer,
            reason_code="other",
            status=EscalationStatus.resolved,
            resolution_code="advice_given",
            resolved_by=world.coach.id,
            resolved_at=start + timedelta(minutes=i),
            created_at=start + timedelta(minutes=i),
        )
        for i in range(n)
    ]
    db.add_all(rows)
    db.flush()
    return [r.id for r in rows]


def test_the_default_queue_is_unresolved_newest_first_and_never_buried_by_resolved_ones(
    api: TestClient, db: Session, world: World
) -> None:
    """Review finding: a queue capped at 200, oldest first and with resolved items mixed in hid
    every new request once a trainer had resolved 200."""
    old = datetime(2026, 1, 1, tzinfo=UTC)
    _resolved(db, world, QUEUE_LIMIT + 5, old)
    first = gym_repo.add_escalation(
        db,
        gym_id=world.gym_a.id,
        member_id=world.member.id,
        source=EscalationSource.trainer,
        reason_code="other",
    )
    first.created_at = old + timedelta(days=30)
    first.status = EscalationStatus.acknowledged
    db.flush()
    new_id = ask(api, world.member.headers).json()["id"]

    queue = api.get(TRAINER_ESCALATIONS, headers=world.coach.headers).json()
    assert [e["id"] for e in queue] == [new_id, str(first.id)]

    acked = api.get(
        TRAINER_ESCALATIONS, params={"status": "acknowledged"}, headers=world.coach.headers
    ).json()
    assert [e["id"] for e in acked] == [str(first.id)]


def test_resolved_items_come_only_when_asked_newest_first_and_capped(
    api: TestClient, db: Session, world: World
) -> None:
    ids = _resolved(db, world, QUEUE_LIMIT + 5, datetime(2026, 1, 1, tzinfo=UTC))
    ask(api, world.member.headers)
    done = api.get(
        TRAINER_ESCALATIONS, params={"status": "resolved"}, headers=world.coach.headers
    ).json()
    assert len(done) == QUEUE_LIMIT
    assert {e["status"] for e in done} == {"resolved"}
    assert [e["id"] for e in done] == [str(i) for i in reversed(ids)][:QUEUE_LIMIT]


@pytest.mark.parametrize("change", ["suspended", "no_longer_trainer"])
def test_a_suspended_or_demoted_trainer_is_not_reachable(
    api: TestClient, db: Session, world: World, change: str
) -> None:
    """Review finding: reachability checked memberships only; the trainer's own account must be an
    active `trainer` too, as `access.trainer_members` requires to show them anything."""
    coach = world.coach.user
    if change == "suspended":
        coach.status = UserStatus.suspended
    else:
        coach.role = UserRole.member
    db.flush()
    r = ask(api, world.member.headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_trainer"
    assert count(db) == 0
