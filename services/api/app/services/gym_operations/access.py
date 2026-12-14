"""Who may act on which gym and which member: the single place for gym scope decisions (FR-11,
FR-01, ADR-0016 §2).

Every admin, trainer and escalation endpoint (M5 S2-S4) asks this module before it touches
gym-owned data. The rules:

- `users.role` is necessary but never sufficient (ADR-0007): a `gym_admin` or `trainer` acts only
  inside gyms where they hold an ACTIVE membership.
- A trainer reaches a member only through an active `trainer_assignments` row in the same gym,
  while the member's membership is `active` AND has `sharing_consented_at`.
- A `platform_admin` manages gyms and appoints gym admins (`require_platform_admin`), but gets no
  member data from here: they are not a gym admin of any gym unless they are given that role.
- A suspended user has no scope at all (the auth dependency already refuses them; this is a
  second lock for callers that load users themselves, such as scripts).

Every refusal raises `ScopeNotFound`, which routers answer with **404**, never 403: a trainer or
admin must not be able to probe which members or gyms exist. The exception carries no detail.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import GymMembership, MembershipStatus, User, UserRole, UserStatus
from app.repositories import gym_operations as repo


class ScopeNotFound(Exception):
    """The caller has no access to this gym or member. Answer 404 (ADR-0016 §2)."""


@dataclass(frozen=True)
class MemberScope:
    """A member a trainer may read: the gym it is through and the assignment that grants it."""

    gym_id: uuid.UUID
    member_id: uuid.UUID
    assignment_id: uuid.UUID
    display_name: str | None
    assigned_at: datetime


def _acting(user: User, role: UserRole) -> bool:
    return user.role is role and user.status is UserStatus.active


# --- platform admins ----------------------------------------------------------------------------


def can_manage_gyms(user: User) -> bool:
    """Create gyms and appoint gym admins (no member data)."""
    return _acting(user, UserRole.platform_admin)


def require_platform_admin(user: User) -> None:
    if not can_manage_gyms(user):
        raise ScopeNotFound


# --- gym admins ---------------------------------------------------------------------------------


def gyms_managed_by(db: Session, user: User) -> list[uuid.UUID]:
    """Ids of the gyms `user` administers: role `gym_admin` and an active membership there."""
    if not _acting(user, UserRole.gym_admin):
        return []
    return repo.gym_ids_with_membership(db, user.id, MembershipStatus.active)


def require_gym_admin(db: Session, user: User, gym_id: uuid.UUID) -> GymMembership:
    """The admin's own active membership of `gym_id`, or ScopeNotFound."""
    if not _acting(user, UserRole.gym_admin):
        raise ScopeNotFound
    membership = repo.get_membership(db, gym_id, user.id)
    if membership is None or membership.status is not MembershipStatus.active:
        raise ScopeNotFound
    return membership


# --- trainers -----------------------------------------------------------------------------------


def trainer_members(
    db: Session, trainer: User, gym_id: uuid.UUID | None = None
) -> list[MemberScope]:
    """Every member `trainer` may read right now (optionally in one gym), oldest assignment first.
    Empty for anyone who isn't an active trainer."""
    if not _acting(trainer, UserRole.trainer):
        return []
    return [_scope(link) for link in repo.trainer_links(db, trainer.id, gym_id=gym_id)]


def require_trainer_access(
    db: Session, trainer: User, member_id: uuid.UUID, gym_id: uuid.UUID | None = None
) -> MemberScope:
    """The scope through which `trainer` may read and change `member_id`'s training data, or
    ScopeNotFound. With `gym_id`, only that gym counts."""
    if not _acting(trainer, UserRole.trainer):
        raise ScopeNotFound
    links = repo.trainer_links(db, trainer.id, gym_id=gym_id, member_id=member_id)
    if not links:
        raise ScopeNotFound
    return _scope(links[0])


def _scope(link: repo.TrainerLink) -> MemberScope:
    return MemberScope(
        gym_id=link.gym_id,
        member_id=link.member_id,
        assignment_id=link.assignment_id,
        display_name=link.display_name,
        assigned_at=link.assigned_at,
    )


# --- members ------------------------------------------------------------------------------------


def require_active_membership(db: Session, user: User, gym_id: uuid.UUID) -> GymMembership:
    """The caller's own active membership of `gym_id` (any role), e.g. to ask their trainer for a
    review, or ScopeNotFound."""
    if user.status is not UserStatus.active:
        raise ScopeNotFound
    membership = repo.get_membership(db, gym_id, user.id)
    if membership is None or membership.status is not MembershipStatus.active:
        raise ScopeNotFound
    return membership
