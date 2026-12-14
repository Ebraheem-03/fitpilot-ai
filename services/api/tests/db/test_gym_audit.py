"""M5 S1: the audit trail (FR-11, ADR-0016 §6).

Rows are written by `audit.record` inside the caller's transaction, hold only ids and codes, and
are append-only in the database itself: UPDATE, DELETE and TRUNCATE are refused by triggers, and
no role holds those privileges on the table. They outlive the users and gyms they name.
"""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import AuditActorRole, AuditEvent, EscalationStatus, UserRole
from app.repositories import gym_operations as repo
from app.services.gym_operations import audit
from app.services.gym_operations.audit import AuditMetadataError
from tests.db.gym_helpers import gym, join, user


def _event(db: Session) -> AuditEvent:
    admin = user(db, UserRole.gym_admin)
    g = gym(db)
    membership = join(db, g.id, admin)
    return audit.record(
        db,
        admin,
        "membership.status_changed",
        "membership",
        membership.id,
        g.id,
        {"from_status": "active", "to_status": "paused", "member_id": admin.id},
    )


def test_record_writes_ids_and_codes_with_the_actor_role(db: Session) -> None:
    event = _event(db)
    db.expire_all()
    stored = db.get(AuditEvent, event.id)
    assert stored is not None
    assert stored.actor_role is AuditActorRole.gym_admin
    assert stored.action == "membership.status_changed"
    assert stored.details == {
        "from_status": "active",
        "to_status": "paused",
        "member_id": str(stored.actor_id),
    }
    assert stored.created_at is not None
    assert repo.list_audit_events(db, stored.gym_id or uuid.uuid4())[0].id == stored.id


def test_the_system_is_an_actor_without_an_id(db: Session) -> None:
    event = audit.record(db, None, "gym.created", "gym", uuid.uuid4(), None)
    assert (event.actor_id, event.actor_role, event.details) == (None, AuditActorRole.system, {})


def test_record_writes_in_the_callers_transaction(db: Session) -> None:
    target = uuid.uuid4()
    with db.begin_nested() as nested:
        audit.record(db, None, "gym.created", "gym", target, None)
        nested.rollback()
    assert db.scalars(select(AuditEvent).where(AuditEvent.target_id == target)).first() is None


@pytest.mark.parametrize(
    "metadata",
    [
        {"note": "knee hurts"},
        {"reason": "member asked"},
        {"name": "Sam"},
        {"display_name": "Sam"},
        {"new_display_name": "Sam"},
        {"resolution_note": "done"},
        {"message": "x"},
        {"email": "a@b.c"},
        {"status": "Paused by the front desk"},  # free text in a value
        {"status": "has spaces"},
        {"status": "UPPER"},
        {"codes": ["ok", "Not a code"]},
        {"nested": {"a": 1}},
        {"Key": "x"},
        {"ratio": float("nan")},
        {f"k{i}": i for i in range(audit.MAX_KEYS + 1)},
    ],
)
def test_metadata_that_could_carry_free_text_is_refused(
    db: Session, metadata: dict[str, object]
) -> None:
    with pytest.raises(AuditMetadataError) as caught:
        audit.record(db, None, "gym.created", "gym", uuid.uuid4(), None, metadata)
    # the refused value is never echoed (it might be exactly the text that must not be stored)
    for value in metadata.values():
        if isinstance(value, str) and " " in value:
            assert value not in str(caught.value)


def test_ids_codes_numbers_and_booleans_are_accepted(db: Session) -> None:
    ids = [uuid.uuid4(), uuid.uuid4()]
    event = audit.record(
        db,
        None,
        "escalation.resolved",
        "escalation",
        uuid.uuid4(),
        None,
        {
            "reason_code": "plan.needs_review",
            "resolution_code": "plan_changed",
            "status": EscalationStatus.resolved,
            "plan_id": ids[0],
            "session_ids": ids,
            "has_note": True,
            "edits": 2,
            "share": 0.5,
            "previous_trainer_id": None,
        },
    )
    assert event.details["status"] == "resolved"
    assert event.details["session_ids"] == [str(i) for i in ids]


@pytest.mark.parametrize(
    ("action", "target_type"),
    [("status_changed", "membership"), ("Membership.Changed", "membership"), ("a.b", "Member")],
)
def test_action_and_target_must_be_codes(db: Session, action: str, target_type: str) -> None:
    with pytest.raises(AuditMetadataError):
        audit.record(db, None, action, target_type, uuid.uuid4(), None)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET action = 'gym.renamed' WHERE id = :id",
        "UPDATE audit_events SET metadata = '{}'::jsonb WHERE id = :id",
        "DELETE FROM audit_events WHERE id = :id",
        "TRUNCATE audit_events",
    ],
)
def test_the_database_refuses_to_change_or_delete_audit_rows(db: Session, statement: str) -> None:
    event = _event(db)
    with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
        db.execute(text(statement), {"id": event.id})
    assert db.get(AuditEvent, event.id) is not None


def test_no_role_holds_update_delete_or_truncate_on_audit_events(db: Session) -> None:
    granted = db.execute(
        text(
            "SELECT a.grantee::regrole::text, a.privilege_type "
            "FROM pg_class c, aclexplode(c.relacl) a "
            "WHERE c.oid = 'public.audit_events'::regclass "
            "AND a.privilege_type IN ('UPDATE', 'DELETE', 'TRUNCATE')"
        )
    ).all()
    assert granted == []
    # the owner can still read and append
    privileges = set(
        db.scalars(
            text(
                "SELECT a.privilege_type FROM pg_class c, aclexplode(c.relacl) a "
                "WHERE c.oid = 'public.audit_events'::regclass AND a.grantee = c.relowner"
            )
        )
    )
    assert {"SELECT", "INSERT"} <= privileges


def test_audit_rows_outlive_the_users_and_gyms_they_name(db: Session) -> None:
    event = _event(db)
    actor = event.actor_id
    db.execute(text("DELETE FROM users WHERE id = :u"), {"u": actor})
    db.execute(text("DELETE FROM gyms WHERE id = :g"), {"g": event.gym_id})
    db.expire_all()
    kept = db.get(AuditEvent, event.id)
    assert kept is not None and kept.actor_id == actor
