"""M5 S2: the gym admin API (FR-11, ADR-0016 §2, §6).

A gym admin (role `gym_admin` + an active membership of that gym) runs their gym: member list with
engagement counts, membership status, trainer assignment, trainer role, join code, audit trail and
analytics. Everyone else gets **404** on every gym-scoped endpoint (never 403): a member, a
trainer, another gym's admin, a gym admin without (or with a paused) membership here, and a
platform admin, who manages gyms but gets no member data. Every change writes one audit row whose
metadata holds ids and codes only.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    EscalationSource,
    Gym,
    MembershipStatus,
    SessionStatus,
    User,
    UserRole,
    WorkoutSession,
)
from app.repositories import gym_operations as repo
from app.services.gym_operations import audit
from tests.auth_helpers import bearer
from tests.db.gym_helpers import assign, gym, join, user

ADMIN = "/api/v1/admin"


@dataclass
class World:
    gym_a: Gym
    gym_b: Gym
    admin: User  # gym admin of A
    trainer: User  # trainer in A, assigned to `member`
    member: User  # active, consenting, in A
    other: User  # active, consenting, in A, no trainer
    admin_b: User  # gym admin of B


@pytest.fixture
def w(db: Session) -> World:
    gym_a, gym_b = gym(db, "Gym A"), gym(db, "Gym B")
    admin, trainer = user(db, UserRole.gym_admin), user(db, UserRole.trainer)
    member, other = user(db), user(db)
    admin_b = user(db, UserRole.gym_admin)
    join(db, gym_a.id, admin, display_name="Front desk")
    join(db, gym_a.id, trainer, display_name="Coach")
    join(db, gym_a.id, member, display_name="Sam")
    join(db, gym_a.id, other, display_name="Alex")
    join(db, gym_b.id, admin_b, display_name="Other desk")
    assign(db, gym_a.id, trainer, member)
    return World(gym_a, gym_b, admin, trainer, member, other, admin_b)


def outsiders(db: Session, w: World) -> dict[str, User]:
    """Everyone who must get 404 on gym A's admin endpoints."""
    no_membership = user(db, UserRole.gym_admin)
    paused_admin = user(db, UserRole.gym_admin)
    join(db, w.gym_a.id, paused_admin, status=MembershipStatus.paused)
    platform = user(db, UserRole.platform_admin)
    join(db, w.gym_a.id, platform)  # even with a membership here
    return {
        "member": w.member,
        "trainer": w.trainer,
        "other_gym_admin": w.admin_b,
        "gym_admin_without_membership": no_membership,
        "paused_gym_admin": paused_admin,
        "platform_admin": platform,
    }


def completed(db: Session, who: User, gym_id: uuid.UUID | None, at: datetime) -> None:
    db.add(
        WorkoutSession(
            user_id=who.id,
            gym_id=gym_id,
            status=SessionStatus.completed,
            started_at=at - timedelta(minutes=40),
            completed_at=at,
            summary={},
        )
    )
    db.flush()


def events(db: Session, action: str | None = None) -> list[AuditEvent]:
    """This test's events: written since its transaction began (committed rows of concurrency
    tests can't be deleted from the append-only table)."""
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.created_at >= func.now())
        .order_by(AuditEvent.created_at)
    )
    if action is not None:
        stmt = stmt.where(AuditEvent.action == action)
    return list(db.scalars(stmt))


def audit_count(db: Session) -> int:
    return len(events(db))


def as_(who: User) -> dict[str, str]:
    return bearer(who.id)


def assert_ids_and_codes_only(event: AuditEvent) -> None:
    # the writer refuses anything else; prove the stored row would pass it again
    assert audit.validate_metadata(event.details) == event.details
    for value in event.details.values():
        assert value not in ("Sam", "Alex", "Coach", "Front desk")


# --- the denial matrix --------------------------------------------------------------------------

Call = Callable[[TestClient, World, dict[str, str]], Response]

GYM_SCOPED: dict[str, Call] = {
    "members": lambda api, w, h: api.get(f"{ADMIN}/gyms/{w.gym_a.id}/members", headers=h),
    "status": lambda api, w, h: api.patch(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.other.id}", json={"status": "paused"}, headers=h
    ),
    "assign": lambda api, w, h: api.put(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.other.id}/trainer",
        json={"trainer_id": str(w.trainer.id)},
        headers=h,
    ),
    "unassign": lambda api, w, h: api.delete(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.member.id}/trainer", headers=h
    ),
    "role": lambda api, w, h: api.post(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.other.id}/role", json={"role": "trainer"}, headers=h
    ),
    "join_code": lambda api, w, h: api.get(f"{ADMIN}/gyms/{w.gym_a.id}/join-code", headers=h),
    "rotate": lambda api, w, h: api.post(f"{ADMIN}/gyms/{w.gym_a.id}/join-code/rotate", headers=h),
    "audit": lambda api, w, h: api.get(f"{ADMIN}/gyms/{w.gym_a.id}/audit-events", headers=h),
    "analytics": lambda api, w, h: api.get(
        f"{ADMIN}/analytics", params={"gym_id": str(w.gym_a.id)}, headers=h
    ),
}


@pytest.mark.parametrize("endpoint", list(GYM_SCOPED))
def test_only_the_gyms_admin_gets_in(api: TestClient, db: Session, w: World, endpoint: str) -> None:
    call = GYM_SCOPED[endpoint]
    code_before = w.gym_a.join_code
    before = audit_count(db)
    for who, caller in outsiders(db, w).items():
        res = call(api, w, as_(caller))
        assert res.status_code == 404, (endpoint, who, res.text)
        assert "Sam" not in res.text and code_before not in res.text
    assert audit_count(db) == before
    db.expire_all()
    assert w.gym_a.join_code == code_before
    assert repo.get_membership(db, w.gym_a.id, w.other.id).status is MembershipStatus.active  # type: ignore[union-attr]
    assert w.other.role is UserRole.member
    # and the gym's own admin does get in
    assert call(api, w, as_(w.admin)).status_code in (200, 201, 204), endpoint


def test_an_unknown_gym_is_404_for_its_would_be_admin(api: TestClient, w: World) -> None:
    res = api.get(f"{ADMIN}/gyms/{uuid.uuid4()}/members", headers=as_(w.admin))
    assert res.status_code == 404


def test_admin_gym_list_by_role(api: TestClient, db: Session, w: World) -> None:
    res = api.get(f"{ADMIN}/gyms", headers=as_(w.admin))
    assert res.status_code == 200
    assert [g["id"] for g in res.json()["gyms"]] == [str(w.gym_a.id)]
    assert set(res.json()["gyms"][0]) == {"id", "name", "created_at"}

    platform = user(db, UserRole.platform_admin)
    ids = {g["id"] for g in api.get(f"{ADMIN}/gyms", headers=as_(platform)).json()["gyms"]}
    assert {str(w.gym_a.id), str(w.gym_b.id)} <= ids

    for caller in (w.member, w.trainer):
        assert api.get(f"{ADMIN}/gyms", headers=as_(caller)).status_code == 404


# --- member list --------------------------------------------------------------------------------

MEMBER_ROW_KEYS = {
    "membership_id",
    "user_id",
    "display_name",
    "role",
    "status",
    "joined_at",
    "sharing_consent",
    "trainer",
    "sessions_last_30_days",
    "last_workout_at",
}


def test_member_list_has_membership_facts_and_engagement_only(
    api: TestClient, db: Session, w: World
) -> None:
    now = datetime.now(UTC)
    completed(db, w.member, w.gym_a.id, now - timedelta(days=2))
    completed(db, w.member, w.gym_a.id, now - timedelta(days=10))
    completed(db, w.member, w.gym_a.id, now - timedelta(days=45))  # outside the window
    completed(db, w.member, None, now - timedelta(days=1))  # not recorded in this gym
    db.add(  # started, not completed
        WorkoutSession(user_id=w.member.id, gym_id=w.gym_a.id, status=SessionStatus.started)
    )
    db.flush()

    res = api.get(f"{ADMIN}/gyms/{w.gym_a.id}/members", headers=as_(w.admin))

    assert res.status_code == 200
    page = res.json()
    assert page["total"] == 4 and page["offset"] == 0
    rows = {r["user_id"]: r for r in page["members"]}
    assert all(set(r) == MEMBER_ROW_KEYS for r in rows.values())
    sam = rows[str(w.member.id)]
    assert sam["display_name"] == "Sam" and sam["role"] == "member" and sam["status"] == "active"
    assert sam["sharing_consent"] is True
    assert sam["trainer"]["trainer_id"] == str(w.trainer.id)
    assert sam["trainer"]["display_name"] == "Coach"
    assert sam["sessions_last_30_days"] == 2
    last = datetime.fromisoformat(sam["last_workout_at"])
    assert abs(last - (now - timedelta(days=2))) < timedelta(seconds=1)
    alex = rows[str(w.other.id)]
    assert alex["trainer"] is None and alex["sessions_last_30_days"] == 0
    assert alex["last_workout_at"] is None
    assert rows[str(w.trainer.id)]["role"] == "trainer"
    assert str(w.admin_b.id) not in res.text


def test_member_list_pages(api: TestClient, w: World) -> None:
    url = f"{ADMIN}/gyms/{w.gym_a.id}/members"
    first = api.get(url, params={"limit": 3}, headers=as_(w.admin)).json()
    rest = api.get(url, params={"limit": 3, "offset": 3}, headers=as_(w.admin)).json()
    assert len(first["members"]) == 3 and len(rest["members"]) == 1
    ids = [r["user_id"] for r in first["members"] + rest["members"]]
    assert len(set(ids)) == 4
    assert api.get(url, params={"limit": 201}, headers=as_(w.admin)).status_code == 422


# --- membership status --------------------------------------------------------------------------


def test_pausing_a_member_hides_them_from_their_trainer(
    api: TestClient, db: Session, w: World
) -> None:
    from app.services.gym_operations import access

    assert access.trainer_members(db, w.trainer)
    res = api.patch(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.member.id}",
        json={"status": "paused"},
        headers=as_(w.admin),
    )
    assert res.status_code == 200
    assert res.json()["status"] == "paused"
    db.expire_all()
    assert access.trainer_members(db, w.trainer) == []
    (event,) = events(db, "membership.status_changed")
    membership = repo.get_membership(db, w.gym_a.id, w.member.id)
    assert membership is not None
    assert (event.actor_id, event.target_type, event.target_id) == (
        w.admin.id,
        "membership",
        membership.id,
    )
    assert event.details == {
        "member_id": str(w.member.id),
        "from_status": "active",
        "to_status": "paused",
    }
    assert_ids_and_codes_only(event)


def test_setting_the_same_status_writes_nothing(api: TestClient, db: Session, w: World) -> None:
    res = api.patch(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.member.id}",
        json={"status": "active"},
        headers=as_(w.admin),
    )
    assert res.status_code == 200
    assert events(db, "membership.status_changed") == []


def test_an_admin_cant_change_their_own_or_another_admins_status(
    api: TestClient, db: Session, w: World
) -> None:
    co_admin = user(db, UserRole.gym_admin)
    join(db, w.gym_a.id, co_admin)
    for target in (w.admin, co_admin):
        res = api.patch(
            f"{ADMIN}/gyms/{w.gym_a.id}/members/{target.id}",
            json={"status": "cancelled"},
            headers=as_(w.admin),
        )
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "role_not_changeable"


def test_status_of_someone_outside_the_gym_is_404(api: TestClient, w: World) -> None:
    res = api.patch(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.admin_b.id}",
        json={"status": "paused"},
        headers=as_(w.admin),
    )
    assert res.status_code == 404


# --- trainer assignment -------------------------------------------------------------------------


def _assign(api: TestClient, w: World, member: User, trainer: User) -> Response:
    return api.put(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{member.id}/trainer",
        json={"trainer_id": str(trainer.id)},
        headers=as_(w.admin),
    )


def test_assigning_a_trainer(api: TestClient, db: Session, w: World) -> None:
    res = _assign(api, w, w.other, w.trainer)
    assert res.status_code == 200
    body = res.json()
    assert (body["trainer_id"], body["member_id"], body["ended_at"]) == (
        str(w.trainer.id),
        str(w.other.id),
        None,
    )
    (event,) = events(db, "assignment.created")
    assert event.target_type == "trainer_assignment" and str(event.target_id) == body["id"]
    assert event.details == {"member_id": str(w.other.id), "trainer_id": str(w.trainer.id)}
    assert_ids_and_codes_only(event)


def test_reassigning_ends_the_previous_assignment(api: TestClient, db: Session, w: World) -> None:
    second = user(db, UserRole.trainer)
    join(db, w.gym_a.id, second, display_name="Coach Two")
    old = repo.active_assignment(db, w.gym_a.id, w.member.id)
    assert old is not None

    res = _assign(api, w, w.member, second)

    assert res.status_code == 200
    db.expire_all()
    assert old.ended_at is not None
    current = repo.active_assignment(db, w.gym_a.id, w.member.id)
    assert current is not None and current.trainer_id == second.id
    (ended,) = events(db, "assignment.ended")
    assert ended.target_id == old.id
    assert ended.details["cause_code"] == "reassigned"
    assert len(events(db, "assignment.created")) == 1


def test_assigning_the_same_trainer_again_is_a_no_op(
    api: TestClient, db: Session, w: World
) -> None:
    old = repo.active_assignment(db, w.gym_a.id, w.member.id)
    res = _assign(api, w, w.member, w.trainer)
    assert res.status_code == 200 and res.json()["id"] == str(old.id)  # type: ignore[union-attr]
    assert events(db) == []


@pytest.mark.parametrize("case", ["not_trainer", "paused_trainer", "other_gym_trainer"])
def test_the_trainer_must_be_an_active_trainer_of_this_gym(
    api: TestClient, db: Session, w: World, case: str
) -> None:
    if case == "not_trainer":
        candidate = w.member
    elif case == "paused_trainer":
        candidate = user(db, UserRole.trainer)
        join(db, w.gym_a.id, candidate, status=MembershipStatus.paused)
    else:
        candidate = user(db, UserRole.trainer)
        join(db, w.gym_b.id, candidate)
    res = _assign(api, w, w.other, candidate)
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "not_a_trainer_here"
    assert repo.active_assignment(db, w.gym_a.id, w.other.id) is None


def test_the_member_must_have_agreed_to_sharing(api: TestClient, db: Session, w: World) -> None:
    shy = user(db)
    join(db, w.gym_a.id, shy, consented=False)
    res = _assign(api, w, shy, w.trainer)
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "sharing_consent_missing"


def test_assigning_to_someone_outside_the_gym_is_404(api: TestClient, w: World) -> None:
    assert _assign(api, w, w.admin_b, w.trainer).status_code == 404


def test_unassigning(api: TestClient, db: Session, w: World) -> None:
    old = repo.active_assignment(db, w.gym_a.id, w.member.id)
    res = api.delete(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.member.id}/trainer", headers=as_(w.admin)
    )
    assert res.status_code == 204
    db.expire_all()
    assert repo.active_assignment(db, w.gym_a.id, w.member.id) is None
    (event,) = events(db, "assignment.ended")
    assert event.target_id == old.id  # type: ignore[union-attr]
    assert event.details == {
        "member_id": str(w.member.id),
        "trainer_id": str(w.trainer.id),
        "cause_code": "unassigned",
    }
    # nothing left to end
    again = api.delete(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{w.member.id}/trainer", headers=as_(w.admin)
    )
    assert again.status_code == 404


# --- roles --------------------------------------------------------------------------------------


def _role(api: TestClient, w: World, target: User, role: str, by: User | None = None) -> Response:
    return api.post(
        f"{ADMIN}/gyms/{w.gym_a.id}/members/{target.id}/role",
        json={"role": role},
        headers=as_(by or w.admin),
    )


def test_making_a_member_a_trainer(api: TestClient, db: Session, w: World) -> None:
    res = _role(api, w, w.other, "trainer")
    assert res.status_code == 200
    assert res.json()["role"] == "trainer"
    db.expire_all()
    assert w.other.role is UserRole.trainer
    (event,) = events(db, "user.role_changed")
    assert (event.target_type, event.target_id, event.gym_id) == ("user", w.other.id, w.gym_a.id)
    assert event.details == {"from_role": "member", "to_role": "trainer"}


def test_demoting_a_trainer_ends_their_assignments(api: TestClient, db: Session, w: World) -> None:
    from app.services.gym_operations import access

    res = _role(api, w, w.trainer, "member")

    assert res.status_code == 200
    db.expire_all()
    assert w.trainer.role is UserRole.member
    assert repo.active_assignment(db, w.gym_a.id, w.member.id) is None
    assert access.trainer_members(db, w.trainer) == []
    (ended,) = events(db, "assignment.ended")
    assert ended.details["cause_code"] == "trainer_demoted"
    (changed,) = events(db, "user.role_changed")
    assert changed.details == {"from_role": "trainer", "to_role": "member", "assignments_ended": 1}


def test_the_same_role_again_writes_nothing(api: TestClient, db: Session, w: World) -> None:
    assert _role(api, w, w.trainer, "trainer").status_code == 200
    assert events(db) == []


@pytest.mark.parametrize("role", ["gym_admin", "platform_admin"])
def test_an_admin_role_is_never_handed_out(api: TestClient, w: World, role: str) -> None:
    assert _role(api, w, w.other, role).status_code == 422


def test_admins_are_off_limits(api: TestClient, db: Session, w: World) -> None:
    co_admin = user(db, UserRole.gym_admin)
    join(db, w.gym_a.id, co_admin)
    for target in (w.admin, co_admin):
        res = _role(api, w, target, "trainer")
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "role_not_changeable"


def test_a_paused_member_cant_be_made_a_trainer(api: TestClient, db: Session, w: World) -> None:
    paused = user(db)
    join(db, w.gym_a.id, paused, status=MembershipStatus.paused)
    res = _role(api, w, paused, "trainer")
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "membership_not_active"


def test_role_of_someone_outside_the_gym_is_404(api: TestClient, db: Session, w: World) -> None:
    stranger = user(db)
    join(db, w.gym_b.id, stranger)
    assert _role(api, w, stranger, "trainer").status_code == 404
    db.expire_all()
    assert stranger.role is UserRole.member


# --- join code ----------------------------------------------------------------------------------


def test_reading_and_rotating_the_join_code(api: TestClient, db: Session, w: World) -> None:
    old = w.gym_a.join_code
    url = f"{ADMIN}/gyms/{w.gym_a.id}/join-code"
    assert api.get(url, headers=as_(w.admin)).json() == {
        "gym_id": str(w.gym_a.id),
        "join_code": old,
    }

    res = api.post(f"{url}/rotate", headers=as_(w.admin))

    assert res.status_code == 200
    new = res.json()["join_code"]
    assert new != old
    db.expire_all()
    assert w.gym_a.join_code == new
    (event,) = events(db, "gym.join_code_rotated")
    assert (event.target_type, event.target_id, event.details) == ("gym", w.gym_a.id, {})
    assert old not in str(event.details) and new not in str(event.details)
    # the old code no longer joins anyone
    body = {"join_code": old, "display_name": "Late", "sharing_consent": True}
    assert api.post("/api/v1/gyms/join", json=body, headers=bearer(user(db).id)).status_code == 404


# --- audit trail --------------------------------------------------------------------------------


def test_audit_trail_newest_first_with_actor_names_resolved_now(
    api: TestClient, db: Session, w: World
) -> None:
    gone = user(db, UserRole.gym_admin)  # acted, then left: role only
    audit.record(db, gone, "gym.join_code_rotated", "gym", w.gym_a.id, w.gym_a.id)
    audit.record(db, None, "membership.joined", "membership", uuid.uuid4(), w.gym_a.id)
    _role(api, w, w.other, "trainer")
    audit.record(db, w.admin_b, "gym.join_code_rotated", "gym", w.gym_b.id, w.gym_b.id)

    res = api.get(f"{ADMIN}/gyms/{w.gym_a.id}/audit-events", headers=as_(w.admin))

    assert res.status_code == 200
    page = res.json()
    actions = [e["action"] for e in page["events"]]
    assert actions == ["user.role_changed", "membership.joined", "gym.join_code_rotated"]
    newest, system, old = page["events"]
    assert newest["actor_display_name"] == "Front desk"
    assert newest["actor_role"] == "gym_admin"
    assert system["actor_role"] == "system" and system["actor_display_name"] is None
    assert old["actor_display_name"] is None and old["actor_role"] == "gym_admin"
    assert page["next_before"] is None


def test_audit_trail_pages_with_before(api: TestClient, db: Session, w: World) -> None:
    for _ in range(5):
        audit.record(db, w.admin, "gym.join_code_rotated", "gym", w.gym_a.id, w.gym_a.id)
    url = f"{ADMIN}/gyms/{w.gym_a.id}/audit-events"
    first = api.get(url, params={"limit": 3}, headers=as_(w.admin)).json()
    assert len(first["events"]) == 3 and first["next_before"] is not None
    rest = api.get(
        url, params={"limit": 3, "before": first["next_before"]}, headers=as_(w.admin)
    ).json()
    assert len(rest["events"]) == 2 and rest["next_before"] is None
    ids = {e["id"] for e in first["events"] + rest["events"]}
    assert len(ids) == 5


# --- analytics ----------------------------------------------------------------------------------


def test_analytics_on_seeded_data(api: TestClient, db: Session, w: World) -> None:
    paused, cancelled = user(db), user(db)
    join(db, w.gym_a.id, paused, status=MembershipStatus.paused)
    join(db, w.gym_a.id, cancelled, status=MembershipStatus.cancelled)
    now = datetime.now(UTC)
    completed(db, w.member, w.gym_a.id, now)
    completed(db, w.member, w.gym_a.id, now - timedelta(days=7))
    completed(db, w.other, w.gym_a.id, now - timedelta(days=7))
    completed(db, w.other, w.gym_a.id, now - timedelta(weeks=9))  # outside 8 weeks
    completed(db, w.admin_b, w.gym_b.id, now)  # another gym
    repo.add_escalation(
        db,
        gym_id=w.gym_a.id,
        member_id=w.member.id,
        source=EscalationSource.member_request,
        reason_code="plan_review",
    )

    res = api.get(f"{ADMIN}/analytics", params={"gym_id": str(w.gym_a.id)}, headers=as_(w.admin))

    assert res.status_code == 200
    a = res.json()
    # active: admin, trainer, member, other
    assert (a["members_active"], a["members_paused"], a["members_cancelled"]) == (4, 1, 1)
    assert a["trainers"] == 1
    assert a["members_without_trainer"] == 1  # `other`; the admin and trainer aren't members
    weeks = a["sessions_per_week"]
    assert len(weeks) == 8
    assert [x["sessions_completed"] for x in weeks][-2:] == [2, 1]
    assert sum(x["sessions_completed"] for x in weeks) == 3
    this_monday = (now - timedelta(days=now.weekday())).date().isoformat()
    assert weeks[-1]["week_start"] == this_monday
    assert a["open_escalations"] == 1
    assert "Sam" not in res.text and str(w.member.id) not in res.text


def test_analytics_of_an_empty_gym(api: TestClient, db: Session) -> None:
    g = gym(db)
    admin = user(db, UserRole.gym_admin)
    join(db, g.id, admin)
    a = api.get(f"{ADMIN}/analytics", params={"gym_id": str(g.id)}, headers=as_(admin)).json()
    assert a["members_active"] == 1 and a["open_escalations"] == 0
    assert all(x["sessions_completed"] == 0 for x in a["sessions_per_week"])


# --- platform admin -----------------------------------------------------------------------------


def test_a_platform_admin_creates_a_gym_and_appoints_its_admin(
    api: TestClient, db: Session
) -> None:
    boss = user(db, UserRole.platform_admin)
    res = api.post(f"{ADMIN}/gyms", json={"name": "  Demo Gym "}, headers=as_(boss))
    assert res.status_code == 201
    gym_id = uuid.UUID(res.json()["id"])
    assert res.json()["name"] == "Demo Gym" and "join_code" not in res.json()
    (created,) = events(db, "gym.created")
    assert (created.target_id, created.gym_id, created.details) == (gym_id, gym_id, {})

    future = user(db)
    res = api.post(
        f"{ADMIN}/gyms/{gym_id}/admins", json={"user_id": str(future.id)}, headers=as_(boss)
    )
    assert res.status_code == 200
    assert res.json()["role"] == "gym_admin" and res.json()["status"] == "active"
    db.expire_all()
    assert future.role is UserRole.gym_admin
    (appointed,) = events(db, "gym.admin_appointed")
    assert (appointed.target_type, appointed.target_id) == ("user", future.id)
    assert appointed.details["from_role"] == "member"
    # the new admin runs the gym; the platform admin still sees no members
    assert api.get(f"{ADMIN}/gyms/{gym_id}/members", headers=as_(future)).status_code == 200
    assert api.get(f"{ADMIN}/gyms/{gym_id}/members", headers=as_(boss)).status_code == 404


def test_appointing_an_existing_member_keeps_their_membership(
    api: TestClient, db: Session, w: World
) -> None:
    boss = user(db, UserRole.platform_admin)
    membership = repo.get_membership(db, w.gym_a.id, w.trainer.id)
    res = api.post(
        f"{ADMIN}/gyms/{w.gym_a.id}/admins",
        json={"user_id": str(w.trainer.id)},
        headers=as_(boss),
    )
    assert res.status_code == 200
    assert res.json()["id"] == str(membership.id)  # type: ignore[union-attr]
    db.expire_all()
    assert w.trainer.role is UserRole.gym_admin
    # a trainer who becomes an admin stops training
    assert repo.active_assignment(db, w.gym_a.id, w.member.id) is None


def test_appointing_someone_from_another_gym_is_409(api: TestClient, db: Session, w: World) -> None:
    boss = user(db, UserRole.platform_admin)
    res = api.post(
        f"{ADMIN}/gyms/{w.gym_a.id}/admins",
        json={"user_id": str(w.admin_b.id)},
        headers=as_(boss),
    )
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "already_in_a_gym"


def test_appointing_a_platform_admin_or_an_unknown_user(
    api: TestClient, db: Session, w: World
) -> None:
    boss = user(db, UserRole.platform_admin)
    url = f"{ADMIN}/gyms/{w.gym_a.id}/admins"
    other_boss = user(db, UserRole.platform_admin)
    res = api.post(url, json={"user_id": str(other_boss.id)}, headers=as_(boss))
    assert res.status_code == 409 and res.json()["detail"]["code"] == "role_not_changeable"
    assert api.post(url, json={"user_id": str(uuid.uuid4())}, headers=as_(boss)).status_code == 404
    missing_gym = f"{ADMIN}/gyms/{uuid.uuid4()}/admins"
    res = api.post(missing_gym, json={"user_id": str(w.other.id)}, headers=as_(boss))
    assert res.status_code == 404


@pytest.mark.parametrize("who", ["member", "trainer", "gym_admin"])
def test_only_a_platform_admin_creates_gyms_and_appoints_admins(
    api: TestClient, db: Session, w: World, who: str
) -> None:
    caller = {"member": w.member, "trainer": w.trainer, "gym_admin": w.admin}[who]
    before = db.scalar(select(func.count()).select_from(Gym))
    assert api.post(f"{ADMIN}/gyms", json={"name": "Mine"}, headers=as_(caller)).status_code == 404
    res = api.post(
        f"{ADMIN}/gyms/{w.gym_a.id}/admins",
        json={"user_id": str(w.other.id)},
        headers=as_(caller),
    )
    assert res.status_code == 404
    assert db.scalar(select(func.count()).select_from(Gym)) == before
    db.expire_all()
    assert w.other.role is UserRole.member
    assert events(db) == []
