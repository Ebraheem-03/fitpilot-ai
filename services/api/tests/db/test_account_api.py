"""M5 S7: account export and deletion (FR-01, ADR-0007 consequences, ADR-0016 §6).

FR-01: a member can download everything we hold about them, and delete their account; deletion
removes all our rows in one transaction, keeps the audit trail (ids only) and a tombstone so a
token for the deleted `sub` is never provisioned again.
"""

import json
import logging
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.logging import JsonFormatter
from app.models import (
    AccountTombstone,
    AuditEvent,
    Escalation,
    EscalationSource,
    TrainerAssignment,
    User,
    UserRole,
)
from app.repositories import users as users_repo
from app.schemas.account import AccountExport
from tests.auth_helpers import bearer
from tests.db.gym_helpers import assign, gym, join, user
from tests.db.plan_helpers import llm, sub_of
from tests.db.progress_helpers import full_day, planned_member
from tests.db.test_plan_modification import adjust

ME = "/api/v1/users/me"
EXPORT = f"{ME}/export"
PREFS_URL = "/api/v1/profiles/me/nutrition"
PREFS: dict[str, Any] = {
    "dietary_pattern": "vegetarian",
    "allergies": ["peanuts"],
    "excluded_ingredients": ["mushrooms"],
    "budget_level": "moderate",
    "meals_per_day": 3,
    "energy_target_kcal": None,
}
NO = {"medical_condition": False, "pregnant_or_breastfeeding": False, "eating_disorder": False}
MEMBER_NOTE = "my left knee felt odd"
DISPLAY = "Sam the Squatter"
CHAT = "What is on Monday?"

# every table that holds a member's rows (all keyed to users.id, directly or via a parent)
OWNED = {
    "member_profiles": "user_id",
    "training_plans": "user_id",
    "plan_generation_claims": "user_id",
    "workout_sessions": "user_id",
    "performance_records": "user_id",
    "member_nutrition_profiles": "user_id",
    "meal_plans": "user_id",
    "meal_plan_generation_claims": "user_id",
    "coach_conversations": "user_id",
    "coach_messages": "user_id",
    "gym_memberships": "user_id",
    "escalations": "member_id",
}


def full_member(api: TestClient, db: Session) -> tuple[uuid.UUID, dict[str, str], uuid.UUID]:
    """A member with something in every section: profile and both consents, a plan, a completed
    session, nutrition preferences and a meal plan, a saved chat, a gym membership and an
    escalation. Returns (user id, headers, gym id)."""
    sub, h, plan = planned_member(api)
    assert (
        api.put("/api/v1/profiles/me/tracking-consent", json={"version": 1}, headers=h).status_code
        == 200
    )
    full_day(api, h, plan)
    assert api.put(PREFS_URL, json=PREFS, headers=h).status_code == 200
    with llm():
        r = api.post(
            "/api/v1/nutrition-plans/generate",
            json={"screening": NO},
            headers={**h, "Idempotency-Key": f"meal-{uuid.uuid4()}"},
        )
        assert r.status_code == 201, r.text
        assert api.put("/api/v1/coach/consent", json={"version": 1}, headers=h).status_code == 200
        r = api.post(
            "/api/v1/coach/messages",
            json={"message": CHAT},
            headers={**h, "Idempotency-Key": f"msg-{uuid.uuid4()}"},
        )
        assert r.status_code == 200 and r.json()["stored"] is True, r.text
    member_row = db.get(User, sub)
    assert member_row is not None
    g = gym(db, "Iron Temple")
    join(db, g.id, member_row, display_name=DISPLAY)
    trainer = user(db, UserRole.trainer)
    join(db, g.id, trainer, display_name="Coach")
    assign(db, g.id, trainer, member_row)
    db.add(
        Escalation(
            gym_id=g.id,
            member_id=sub,
            source=EscalationSource.member_request,
            reason_code="plan_review",
            note=MEMBER_NOTE,
        )
    )
    db.flush()
    return sub, h, g.id


def rows_of(db: Session, user_id: uuid.UUID) -> dict[str, int]:
    return {
        # table and column names come from OWNED above, never from input
        table: db.scalar(text(f"SELECT count(*) FROM {table} WHERE {column} = :u"), {"u": user_id})  # noqa: S608
        or 0
        for table, column in OWNED.items()
    }


# --- export -------------------------------------------------------------------------------------


def test_anonymous_is_401(api: TestClient) -> None:
    assert api.get(EXPORT).status_code == 401
    assert api.request("DELETE", ME, json={"confirm": "DELETE"}).status_code == 401


def test_export_is_complete(api: TestClient, db: Session) -> None:
    sub, h, gym_id = full_member(api, db)
    r = api.get(EXPORT, headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    assert "attachment" in r.headers["content-disposition"]
    doc = AccountExport.model_validate(r.json())

    assert doc.account.id == sub and doc.account.role == "member"
    assert doc.profile is not None and doc.profile.primary_goal
    assert doc.consents.tracking_data is not None and doc.consents.chat_storage is not None
    assert len(doc.training_plans) == 1 and doc.training_plans[0].plan is not None
    (session,) = doc.workout_sessions
    assert session.status == "completed" and session.summary is not None
    assert session.event_counts.total == session.event_counts.set_logged > 0
    assert {p.session_id for p in doc.performance_records} == {session.id}
    assert doc.nutrition_preferences is not None
    assert doc.nutrition_preferences.allergies == ["peanuts"]
    assert len(doc.meal_plans) == 1 and doc.meal_plans[0].plan is not None
    (conversation,) = doc.coach_conversations
    assert [m.role for m in conversation.messages] == ["member", "assistant"]
    assert conversation.messages[0].content == CHAT
    (membership,) = doc.gym_memberships
    assert (membership.gym_id, membership.gym_name, membership.display_name) == (
        gym_id,
        "Iron Temple",
        DISPLAY,
    )
    (escalation,) = doc.escalations
    assert escalation.member_id == sub and escalation.note == MEMBER_NOTE


def test_export_contains_nothing_of_another_member(api: TestClient, db: Session) -> None:
    other, _, _ = full_member(api, db)
    sub, h, _ = full_member(api, db)
    other_ids = {str(other)}
    other_ids |= {
        str(i)
        for i in db.scalars(text("SELECT id FROM training_plans WHERE user_id = :u"), {"u": other})
    }
    other_ids |= {
        str(i)
        for i in db.scalars(
            text("SELECT id FROM workout_sessions WHERE user_id = :u"), {"u": other}
        )
    }
    other_ids |= {
        str(i)
        for i in db.scalars(
            text("SELECT id FROM coach_conversations WHERE user_id = :u"), {"u": other}
        )
    }
    body = api.get(EXPORT, headers=h).text
    assert str(sub) in body
    for foreign in other_ids:
        assert foreign not in body
    doc = json.loads(body)
    assert len(doc["training_plans"]) == len(doc["workout_sessions"]) == 1
    assert len(doc["coach_conversations"]) == len(doc["escalations"]) == 1


def test_export_of_an_empty_account(api: TestClient) -> None:
    h = bearer(uuid.uuid4())
    doc = api.get(EXPORT, headers=h).json()
    assert doc["profile"] is None and doc["nutrition_preferences"] is None
    assert doc["training_plans"] == doc["coach_conversations"] == doc["gym_memberships"] == []


# --- deletion -----------------------------------------------------------------------------------


@pytest.mark.parametrize("body", [None, {}, {"confirm": "delete"}, {"confirm": "yes"}])
def test_deletion_needs_the_confirmation(api: TestClient, db: Session, body: Any) -> None:
    sub, h, _ = full_member(api, db)
    r = api.request("DELETE", ME, json=body, headers=h)
    assert r.status_code == 422
    assert db.get(User, sub) is not None


def test_deletion_removes_every_row_and_keeps_others(
    api: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    other, other_h, _ = full_member(api, db)
    sub, h, gym_id = full_member(api, db)
    before_other = rows_of(db, other)
    assert all(rows_of(db, sub)[t] > 0 for t in ("training_plans", "coach_messages", "escalations"))

    with caplog.at_level(logging.INFO):
        r = api.request("DELETE", ME, json={"confirm": "DELETE"}, headers=h)
    assert r.status_code == 204, r.text

    assert db.get(User, sub) is None
    assert rows_of(db, sub) == dict.fromkeys(OWNED, 0)
    session_events = db.scalar(
        text(
            "SELECT count(*) FROM session_events e LEFT JOIN workout_sessions s "
            "ON s.id = e.session_id WHERE s.id IS NULL"
        )
    )
    assert session_events == 0
    assert (
        db.scalar(
            select(func.count())
            .select_from(TrainerAssignment)
            .where(TrainerAssignment.member_id == sub)
        )
        == 0
    )
    # another member's data is untouched
    assert rows_of(db, other) == before_other
    assert api.get(EXPORT, headers=other_h).status_code == 200
    # the gym itself stays
    assert db.scalar(text("SELECT count(*) FROM gyms WHERE id = :g"), {"g": gym_id}) == 1

    # one audit event, actor = the user, no data beyond ids
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "account.deleted")).all()
    assert (event.actor_id, event.target_type, event.target_id) == (sub, "user", sub)
    assert event.gym_id is None and event.details == {}
    # a tombstone keyed by the hash, never the sub itself
    (stone,) = db.scalars(select(AccountTombstone)).all()
    assert stone.sub_hash == users_repo.sub_hash(sub) and str(sub) not in stone.sub_hash

    logs = "\n".join(JsonFormatter().format(rec) for rec in caplog.records)
    assert "account.deleted" in logs
    for secret in (MEMBER_NOTE, DISPLAY, CHAT, "peanuts"):
        assert secret not in logs


def test_a_deleted_account_is_never_provisioned_again(api: TestClient, db: Session) -> None:
    sub, h, _ = full_member(api, db)
    assert api.request("DELETE", ME, json={"confirm": "DELETE"}, headers=h).status_code == 204
    for path in (ME, EXPORT, "/api/v1/profiles/me"):
        r = api.get(path, headers=bearer(sub))  # a fresh token for the same sub
        assert r.status_code == 403, path
        assert r.json()["detail"]["code"] == "account_deleted"
    assert db.get(User, sub) is None
    # a different person is unaffected
    assert api.get(ME, headers=bearer(uuid.uuid4())).status_code == 200


def test_the_repository_refuses_to_resurrect(db: Session) -> None:
    sub = uuid.uuid4()
    users_repo.add_tombstone(db, sub)
    with pytest.raises(users_repo.AccountDeleted):
        users_repo.get_or_create(db, sub)
    assert db.get(User, sub) is None


def test_a_trainer_can_delete_their_account(api: TestClient, db: Session) -> None:
    """Their memberships and assignments go; the member they looked after keeps everything."""
    g = gym(db)
    trainer = user(db, UserRole.trainer)
    member_row = user(db)
    join(db, g.id, trainer)
    join(db, g.id, member_row)
    assign(db, g.id, trainer, member_row)
    trainer_id, member_id = trainer.id, member_row.id
    r = api.request("DELETE", ME, json={"confirm": "DELETE"}, headers=bearer(trainer_id))
    assert r.status_code == 204
    assert db.get(User, trainer_id) is None
    assert db.get(User, member_id) is not None
    memberships = text("SELECT count(*) FROM gym_memberships WHERE user_id = :u")
    assert db.scalar(memberships, {"u": member_id}) == 1


def test_export_and_delete_only_ever_act_on_the_caller(api: TestClient, db: Session) -> None:
    """There is no id in either path: another member's token reaches only their own account."""
    victim, victim_h, _ = full_member(api, db)
    attacker = bearer(uuid.uuid4())
    doc = api.get(EXPORT, headers=attacker).json()
    assert doc["account"]["id"] != str(victim) and str(victim) not in json.dumps(doc)
    assert (
        api.request("DELETE", ME, json={"confirm": "DELETE"}, headers=attacker).status_code == 204
    )
    assert db.get(User, victim) is not None
    assert api.get(EXPORT, headers=victim_h).status_code == 200
    assert sub_of(victim_h) == victim


def test_export_contains_no_other_persons_id_but_keeps_the_members_record(
    api: TestClient, db: Session
) -> None:
    """Review finding (M5): the export held `resolved_by`, the trainer's user id. The export is the
    member's full record under the right of access, so it keeps the member's own notes, the
    trainer's resolution note and notes on escalations a trainer raised about them, but no
    identifier of any other person (ADR-0016 §5)."""
    sub, h, _ = planned_member(api)
    member_row = db.get(User, sub)
    assert member_row is not None
    g = gym(db, "Iron Temple")
    join(db, g.id, member_row, display_name=DISPLAY)
    trainer = user(db, UserRole.trainer)
    join(db, g.id, trainer, display_name="Coach")
    assign(db, g.id, trainer, member_row)
    th = bearer(trainer.id)
    trainer_api = "/api/v1/trainer"

    changed = api.post(
        f"{trainer_api}/members/{sub}/plan-modifications",
        json={"edits": [adjust(sets=4)], "reason": "Shorter Mondays"},
        headers={**th, "Idempotency-Key": f"t-{uuid.uuid4()}"},
    )
    assert changed.status_code == 201, changed.text
    asked = api.post(
        "/api/v1/escalations",
        json={"reason_code": "plan_too_hard", "note": MEMBER_NOTE},
        headers=h,
    )
    assert asked.status_code == 201, asked.text
    resolved = api.post(
        f"{trainer_api}/escalations/{asked.json()['id']}/resolve",
        json={"resolution_code": "advice_given", "note": "Rest a day between sessions"},
        headers=th,
    )
    assert resolved.status_code == 200, resolved.text
    raised = api.post(
        f"{trainer_api}/escalations",
        json={"member_id": str(sub), "reason_code": "technique_question", "note": "Check depth"},
        headers=th,
    )
    assert raised.status_code == 201, raised.text

    body = api.get(EXPORT, headers=h).text
    assert str(trainer.id) not in body
    doc = json.loads(body)
    for e in doc["escalations"]:
        assert "resolved_by" not in e
    notes = {(e["note"], e["resolution_note"]) for e in doc["escalations"]}
    assert notes == {(MEMBER_NOTE, "Rest a day between sessions"), ("Check depth", None)}
    assert len(doc["training_plans"]) == 2  # the trainer's change is part of the record
