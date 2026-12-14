"""M5 S2: a member joins and leaves a gym (FR-11, FR-01, ADR-0016 §1).

`POST /gyms/join` takes the gym's join code, a display name for that gym and the sharing agreement.
A wrong code is 404 (nothing about which gyms exist). Joining the same gym again is idempotent.
M5 allows one gym per user: joining a second gym is 409 `already_in_a_gym`.
`GET /gyms/me` shows the caller's own membership with their trainer's display name only.
`DELETE /gyms/me/{gym_id}` deletes the membership, which ends trainer assignments and escalations.
"""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    Escalation,
    EscalationSource,
    GymMembership,
    MembershipStatus,
    TrainerAssignment,
    UserRole,
)
from app.repositories import gym_operations as repo
from tests.auth_helpers import bearer
from tests.db.gym_helpers import assign, gym, join, user


def _join(api: TestClient, who: uuid.UUID, code: str, name: str = "  Sam  ", **extra: object):
    body = {"join_code": code, "display_name": name, "sharing_consent": True, **extra}
    return api.post("/api/v1/gyms/join", json=body, headers=bearer(who))


def _events(db: Session, action: str) -> list[AuditEvent]:
    """This test's events (since its transaction began)."""
    return list(
        db.scalars(
            select(AuditEvent).where(
                AuditEvent.action == action, AuditEvent.created_at >= func.now()
            )
        )
    )


def test_joining_creates_an_active_consenting_membership(api: TestClient, db: Session) -> None:
    g = gym(db, "Demo Gym")
    member = user(db)

    res = _join(api, member.id, g.join_code)

    assert res.status_code == 201
    body = res.json()
    assert body["gym_id"] == str(g.id)
    assert body["gym_name"] == "Demo Gym"
    assert body["display_name"] == "Sam"
    assert body["status"] == "active"
    assert body["sharing_consented_at"] is not None
    assert body["trainer"] is None
    row = repo.get_membership(db, g.id, member.id)
    assert row is not None and row.display_name == "Sam" and row.sharing_consented_at is not None
    (event,) = _events(db, "membership.joined")
    assert (event.actor_id, event.target_id, event.gym_id) == (member.id, row.id, g.id)
    assert event.target_type == "membership"
    assert "Sam" not in str(event.details)


def test_joining_twice_returns_the_same_membership(api: TestClient, db: Session) -> None:
    g = gym(db)
    member = user(db)
    first = _join(api, member.id, g.join_code)
    again = _join(api, member.id, g.join_code, name="Someone else")

    assert again.status_code == 200
    assert again.json()["membership_id"] == first.json()["membership_id"]
    assert again.json()["display_name"] == "Sam"  # a replay changes nothing
    assert len(_events(db, "membership.joined")) == 1


def test_a_wrong_code_is_404(api: TestClient, db: Session) -> None:
    gym(db)
    res = _join(api, user(db).id, "ABCDEFGHJK")
    assert res.status_code == 404
    assert res.json()["detail"]["code"] == "gym_not_found"


def test_joining_needs_consent_and_a_name(api: TestClient, db: Session) -> None:
    g = gym(db)
    who = user(db).id
    assert _join(api, who, g.join_code, sharing_consent=False).status_code == 422
    assert _join(api, who, g.join_code, name="   ").status_code == 422
    assert _join(api, who, g.join_code, name="x" * 41).status_code == 422
    assert repo.get_membership(db, g.id, who) is None


def test_one_gym_per_user(api: TestClient, db: Session) -> None:
    a, b = gym(db, "A"), gym(db, "B")
    member = user(db)
    assert _join(api, member.id, a.join_code).status_code == 201

    res = _join(api, member.id, b.join_code)

    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "already_in_a_gym"
    assert repo.get_membership(db, b.id, member.id) is None


def test_a_paused_member_stays_paused_when_joining_again(api: TestClient, db: Session) -> None:
    g = gym(db)
    member = user(db)
    join(db, g.id, member, status=MembershipStatus.paused)
    res = _join(api, member.id, g.join_code)
    assert res.status_code == 200
    assert res.json()["status"] == "paused"


def test_joining_again_records_a_missing_consent(api: TestClient, db: Session) -> None:
    g = gym(db)
    member = user(db)
    join(db, g.id, member, consented=False, display_name=None)
    res = _join(api, member.id, g.join_code)
    assert res.status_code == 200
    assert res.json()["sharing_consented_at"] is not None
    assert len(_events(db, "membership.sharing_consented")) == 1


def test_my_gym_shows_the_trainers_display_name_only(api: TestClient, db: Session) -> None:
    g = gym(db, "Demo Gym")
    member, trainer = user(db), user(db, UserRole.trainer)
    join(db, g.id, member)
    join(db, g.id, trainer, display_name="Coach Kim")
    assign(db, g.id, trainer, member)

    res = api.get("/api/v1/gyms/me", headers=bearer(member.id))

    assert res.status_code == 200
    (mine,) = res.json()["memberships"]
    assert mine["gym_name"] == "Demo Gym"
    assert mine["trainer"]["display_name"] == "Coach Kim"
    assert set(mine["trainer"]) == {"display_name", "assigned_at"}
    assert str(trainer.id) not in res.text


def test_my_gym_is_empty_without_a_membership(api: TestClient, db: Session) -> None:
    res = api.get("/api/v1/gyms/me", headers=bearer(user(db).id))
    assert res.status_code == 200
    assert res.json() == {"memberships": []}


def test_leaving_deletes_the_membership_and_ends_access(api: TestClient, db: Session) -> None:
    g = gym(db)
    member, trainer = user(db), user(db, UserRole.trainer)
    membership = join(db, g.id, member)
    join(db, g.id, trainer)
    assign(db, g.id, trainer, member)
    repo.add_escalation(
        db,
        gym_id=g.id,
        member_id=member.id,
        source=EscalationSource.member_request,
        reason_code="plan_review",
        note="private words",
    )

    res = api.delete(f"/api/v1/gyms/me/{g.id}", headers=bearer(member.id))

    assert res.status_code == 204
    db.expire_all()
    assert repo.get_membership(db, g.id, member.id) is None
    assert db.scalars(select(TrainerAssignment).where(TrainerAssignment.gym_id == g.id)).all() == []
    assert db.scalars(select(Escalation).where(Escalation.gym_id == g.id)).all() == []
    (event,) = _events(db, "membership.left")
    assert (event.actor_id, event.target_id, event.gym_id) == (member.id, membership.id, g.id)
    assert event.details == {"assignments_ended": 1}


def test_leaving_a_gym_you_are_not_in_is_404(api: TestClient, db: Session) -> None:
    g = gym(db)
    other = user(db)
    join(db, g.id, other)
    res = api.delete(f"/api/v1/gyms/me/{g.id}", headers=bearer(user(db).id))
    assert res.status_code == 404
    assert db.scalars(select(GymMembership).where(GymMembership.gym_id == g.id)).one()
    assert (
        api.delete(f"/api/v1/gyms/me/{uuid.uuid4()}", headers=bearer(other.id)).status_code == 404
    )


def test_the_join_code_is_never_echoed_or_audited(api: TestClient, db: Session) -> None:
    g = gym(db)
    res = _join(api, user(db).id, g.join_code)
    assert g.join_code not in res.text
    joined = _events(db, "membership.joined")
    assert joined and all(g.join_code not in str(e.details) for e in joined)


def test_leaving_drops_a_gym_bound_role(api: TestClient, db: Session) -> None:
    """Trainer and gym admin roles are global on `users` (ADR-0007) but in M5 a user has one gym,
    so the role came from that gym. Leaving resets it to member: it must not follow them into the
    next gym they join."""
    g = gym(db)
    trainer = user(db, UserRole.trainer)
    join(db, g.id, trainer)

    assert api.delete(f"/api/v1/gyms/me/{g.id}", headers=bearer(trainer.id)).status_code == 204

    db.expire_all()
    assert trainer.role is UserRole.member
    (event,) = _events(db, "user.role_changed")
    assert event.details == {"from_role": "trainer", "to_role": "member", "cause_code": "left_gym"}


def test_a_platform_admin_keeps_their_role_when_leaving(api: TestClient, db: Session) -> None:
    g = gym(db)
    boss = user(db, UserRole.platform_admin)
    join(db, g.id, boss)
    assert api.delete(f"/api/v1/gyms/me/{g.id}", headers=bearer(boss.id)).status_code == 204
    db.expire_all()
    assert boss.role is UserRole.platform_admin
