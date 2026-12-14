"""A member joins and leaves a gym (FR-11, FR-01, ADR-0016 §1; M5 S2).

- **Joining** takes the gym's join code, a display name for that gym and the sharing agreement. A
  code that matches no gym is `ScopeNotFound` (404): nothing tells the caller which gyms exist.
  Joining the gym you already belong to is idempotent: the existing membership comes back
  unchanged (status, name), except that a missing sharing agreement is recorded now.
- **One gym per user in M5.** A membership of any status in another gym refuses the join
  (`already_in_a_gym`). Why: `users.role` is global (ADR-0007), so a trainer or admin in one gym
  would carry that role into a second; a workout is tenant-scoped to the member's single active
  gym (`workout_sessions.gym_id` is null when there are several); and a member's sharing agreement
  and display name are per gym, which one gym keeps easy to see and to withdraw. Lifting it needs
  per-gym roles first. Joins, leaves and admin appointments of one user run under a lock on the
  user row, so two concurrent joins can't both pass the check.
- **Leaving** deletes the membership; the database cascades to trainer assignments (either side)
  and escalations, so the trainer loses access at once. A trainer or gym admin role came from that
  one gym, so it drops back to `member` (a platform admin keeps theirs).

Each function commits its own change. Every change writes one audit event in the same
transaction: ids and counts, never the name or the code.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models import Gym, GymMembership, User, UserRole
from app.repositories import gym_admin as admin_repo
from app.repositories import gym_operations as repo
from app.schemas.gym import GymJoinRequest
from app.schemas.gym_admin import MyGymMembership, MyGymMemberships, MyTrainer
from app.services.gym_operations import audit
from app.services.gym_operations.access import ScopeNotFound
from app.services.gym_operations.errors import GymConflict

# roles that exist only because of a gym (ADR-0007: role is global; M5: one gym per user)
GYM_BOUND_ROLES = (UserRole.trainer, UserRole.gym_admin)


@dataclass(frozen=True)
class JoinResult:
    membership: MyGymMembership
    created: bool


def join_gym(
    db: Session, user: User, request: GymJoinRequest, *, now: datetime | None = None
) -> JoinResult:
    gym = repo.get_gym_by_join_code(db, request.join_code)
    if gym is None:
        raise ScopeNotFound
    now = now or datetime.now(UTC)
    admin_repo.lock_user(db, user.id)
    existing = admin_repo.memberships_of(db, user.id)
    for membership in existing:
        if membership.gym_id == gym.id:
            if membership.sharing_consented_at is None:
                admin_repo.set_consent(db, membership, now)
                audit.record(
                    db, user, "membership.sharing_consented", "membership", membership.id, gym.id
                )
                db.commit()
            return JoinResult(_view(db, gym, membership), created=False)
    if existing:
        raise GymConflict(
            "already_in_a_gym", "You already belong to a gym. Leave it before joining another."
        )
    membership = repo.add_membership(
        db,
        gym_id=gym.id,
        user_id=user.id,
        display_name=request.display_name,
        sharing_consented_at=now,
    )
    audit.record(db, user, "membership.joined", "membership", membership.id, gym.id)
    db.commit()
    return JoinResult(_view(db, gym, membership), created=True)


def my_memberships(db: Session, user: User) -> MyGymMemberships:
    views = []
    for membership in admin_repo.memberships_of(db, user.id):
        gym = repo.get_gym(db, membership.gym_id)
        if gym is not None:
            views.append(_view(db, gym, membership))
    return MyGymMemberships(memberships=views)


def leave_gym(db: Session, user: User, gym_id: uuid.UUID) -> None:
    admin_repo.lock_user(db, user.id)
    membership = repo.get_membership(db, gym_id, user.id)
    if membership is None:
        raise ScopeNotFound
    ended = admin_repo.assignments_involving(db, gym_id, user.id)
    membership_id = membership.id
    admin_repo.delete_membership(db, membership)
    audit.record(
        db,
        user,
        "membership.left",
        "membership",
        membership_id,
        gym_id,
        {"assignments_ended": ended},
    )
    if user.role in GYM_BOUND_ROLES and not admin_repo.memberships_of(db, user.id):
        from_role = user.role
        admin_repo.set_role(db, user, UserRole.member)
        audit.record(
            db,
            user,
            "user.role_changed",
            "user",
            user.id,
            gym_id,
            {"from_role": from_role, "to_role": UserRole.member, "cause_code": "left_gym"},
        )
    db.commit()


def _view(db: Session, gym: Gym, membership: GymMembership) -> MyGymMembership:
    trainer = admin_repo.active_trainers(db, gym.id, [membership.user_id]).get(membership.user_id)
    return MyGymMembership(
        membership_id=membership.id,
        gym_id=gym.id,
        gym_name=gym.name,
        display_name=membership.display_name,
        status=membership.status.value,
        sharing_consented_at=membership.sharing_consented_at,
        joined_at=membership.created_at,
        trainer=None
        if trainer is None
        else MyTrainer(display_name=trainer.display_name, assigned_at=trainer.assigned_at),
    )
