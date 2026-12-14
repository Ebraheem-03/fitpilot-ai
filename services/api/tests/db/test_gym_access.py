"""M5 S1: the gym scope matrix (FR-11, FR-01, ADR-0016 §2).

`services/gym_operations/access.py` is the single place that decides who may act on which gym and
which member. Every refusal is `ScopeNotFound` (answered 404), never a 403, so nobody can probe who
exists. The assigned trainer of an active, consenting member is the only way in to member data.
"""

from dataclasses import dataclass

import pytest
from sqlalchemy.orm import Session

from app.models import Gym, MembershipStatus, User, UserRole, UserStatus
from app.services.gym_operations import access
from app.services.gym_operations.access import ScopeNotFound
from tests.db.gym_helpers import assign, gym, join, user


@dataclass
class World:
    gym_a: Gym
    gym_b: Gym
    trainer: User  # assigned to `member` in gym A
    member: User  # active, consenting, in gym A
    admin_a: User
    admin_b: User


@pytest.fixture
def world(db: Session) -> World:
    gym_a, gym_b = gym(db, "Gym A"), gym(db, "Gym B")
    trainer, member = user(db, UserRole.trainer), user(db)
    admin_a, admin_b = user(db, UserRole.gym_admin), user(db, UserRole.gym_admin)
    join(db, gym_a.id, trainer, display_name="Coach")
    join(db, gym_a.id, member)
    join(db, gym_a.id, admin_a, display_name="Front desk")
    join(db, gym_b.id, admin_b, display_name="Other desk")
    assign(db, gym_a.id, trainer, member)
    return World(gym_a, gym_b, trainer, member, admin_a, admin_b)


# --- trainers -----------------------------------------------------------------------------------


def test_the_assigned_trainer_reaches_the_member(db: Session, world: World) -> None:
    scope = access.require_trainer_access(db, world.trainer, world.member.id)
    assert (scope.gym_id, scope.member_id, scope.display_name) == (
        world.gym_a.id,
        world.member.id,
        "Sam",
    )
    assert access.require_trainer_access(db, world.trainer, world.member.id, world.gym_a.id)
    assert [s.member_id for s in access.trainer_members(db, world.trainer)] == [world.member.id]


def test_an_unrelated_trainer_in_the_same_gym_is_refused(db: Session, world: World) -> None:
    other = user(db, UserRole.trainer)
    join(db, world.gym_a.id, other)
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, other, world.member.id)
    assert access.trainer_members(db, other) == []


def test_a_trainer_from_another_gym_is_refused(db: Session, world: World) -> None:
    other = user(db, UserRole.trainer)
    join(db, world.gym_b.id, other)
    stranger = user(db)
    join(db, world.gym_b.id, stranger)
    assign(db, world.gym_b.id, other, stranger)
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, other, world.member.id)
    # and their own assignment doesn't open gym A
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, other, stranger.id, world.gym_a.id)
    assert [s.member_id for s in access.trainer_members(db, other)] == [stranger.id]


def test_an_ended_assignment_gives_no_access(db: Session, world: World) -> None:
    former = user(db, UserRole.trainer)
    join(db, world.gym_a.id, former)
    assign(db, world.gym_a.id, former, world.member, ended=True)
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, former, world.member.id)
    assert access.trainer_members(db, former) == []


@pytest.mark.parametrize("status", [MembershipStatus.paused, MembershipStatus.cancelled])
def test_a_member_whose_membership_is_not_active_is_out_of_reach(
    db: Session, world: World, status: MembershipStatus
) -> None:
    other = user(db)
    join(db, world.gym_a.id, other, status=status)
    other_trainer = user(db, UserRole.trainer)
    join(db, world.gym_a.id, other_trainer)
    assign(db, world.gym_a.id, other_trainer, other)
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, other_trainer, other.id)
    assert access.trainer_members(db, other_trainer) == []


def test_a_member_without_sharing_consent_is_out_of_reach(db: Session, world: World) -> None:
    other = user(db)
    join(db, world.gym_a.id, other, consented=False, display_name=None)
    assign(db, world.gym_a.id, world.trainer, other)
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, world.trainer, other.id)
    assert [s.member_id for s in access.trainer_members(db, world.trainer)] == [world.member.id]


def test_a_trainer_whose_own_membership_is_paused_has_no_access(db: Session, world: World) -> None:
    from app.repositories import gym_operations as repo

    mine = repo.get_membership(db, world.gym_a.id, world.trainer.id)
    assert mine is not None
    mine.status = MembershipStatus.paused
    db.flush()
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, world.trainer, world.member.id)
    assert access.trainer_members(db, world.trainer) == []


def test_a_member_who_left_the_gym_is_out_of_reach_at_once(db: Session, world: World) -> None:
    from app.repositories import gym_operations as repo

    membership = repo.get_membership(db, world.gym_a.id, world.member.id)
    db.delete(membership)
    db.flush()
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, world.trainer, world.member.id)
    # the assignment went with the membership (FK cascade)
    assert repo.active_assignment(db, world.gym_a.id, world.member.id) is None


def test_trainer_access_needs_the_trainer_role_now(db: Session, world: World) -> None:
    world.trainer.role = UserRole.member
    db.flush()
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, world.trainer, world.member.id)
    world.trainer.role = UserRole.trainer
    world.trainer.status = UserStatus.suspended
    db.flush()
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, world.trainer, world.member.id)


@pytest.mark.parametrize("who", ["member", "fellow_member", "admin_a", "admin_b", "platform"])
def test_nobody_but_a_trainer_gets_trainer_access(db: Session, world: World, who: str) -> None:
    fellow = user(db)
    join(db, world.gym_a.id, fellow)
    caller = {
        "member": world.member,
        "fellow_member": fellow,
        "admin_a": world.admin_a,
        "admin_b": world.admin_b,
        "platform": user(db, UserRole.platform_admin),
    }[who]
    with pytest.raises(ScopeNotFound):
        access.require_trainer_access(db, caller, world.member.id)
    assert access.trainer_members(db, caller) == []


# --- gym admins ---------------------------------------------------------------------------------


def test_a_gym_admin_manages_only_the_gym_they_belong_to(db: Session, world: World) -> None:
    membership = access.require_gym_admin(db, world.admin_a, world.gym_a.id)
    assert membership.user_id == world.admin_a.id
    assert access.gyms_managed_by(db, world.admin_a) == [world.gym_a.id]
    with pytest.raises(ScopeNotFound):
        access.require_gym_admin(db, world.admin_b, world.gym_a.id)  # other gym's admin
    with pytest.raises(ScopeNotFound):
        access.require_gym_admin(db, world.admin_a, world.gym_b.id)


def test_a_gym_admin_without_a_membership_manages_nothing(db: Session, world: World) -> None:
    loose = user(db, UserRole.gym_admin)
    assert access.gyms_managed_by(db, loose) == []
    with pytest.raises(ScopeNotFound):
        access.require_gym_admin(db, loose, world.gym_a.id)


def test_a_paused_gym_admin_manages_nothing(db: Session, world: World) -> None:
    paused = user(db, UserRole.gym_admin)
    join(db, world.gym_a.id, paused, status=MembershipStatus.paused)
    assert access.gyms_managed_by(db, paused) == []
    with pytest.raises(ScopeNotFound):
        access.require_gym_admin(db, paused, world.gym_a.id)


@pytest.mark.parametrize("role", [UserRole.member, UserRole.trainer, UserRole.platform_admin])
def test_only_the_gym_admin_role_manages_a_gym(db: Session, world: World, role: UserRole) -> None:
    caller = user(db, role)
    join(db, world.gym_a.id, caller)  # even as an active member of the gym
    assert access.gyms_managed_by(db, caller) == []
    with pytest.raises(ScopeNotFound):
        access.require_gym_admin(db, caller, world.gym_a.id)


# --- platform admins and members ----------------------------------------------------------------


def test_only_a_platform_admin_manages_gyms(db: Session, world: World) -> None:
    access.require_platform_admin(user(db, UserRole.platform_admin))
    for caller in (world.admin_a, world.trainer, world.member):
        with pytest.raises(ScopeNotFound):
            access.require_platform_admin(caller)
    suspended = user(db, UserRole.platform_admin)
    suspended.status = UserStatus.suspended
    with pytest.raises(ScopeNotFound):
        access.require_platform_admin(suspended)


def test_a_member_acts_only_in_a_gym_they_actively_belong_to(db: Session, world: World) -> None:
    assert access.require_active_membership(db, world.member, world.gym_a.id).gym_id == (
        world.gym_a.id
    )
    with pytest.raises(ScopeNotFound):
        access.require_active_membership(db, world.member, world.gym_b.id)
    paused = user(db)
    join(db, world.gym_a.id, paused, status=MembershipStatus.paused)
    with pytest.raises(ScopeNotFound):
        access.require_active_membership(db, paused, world.gym_a.id)
