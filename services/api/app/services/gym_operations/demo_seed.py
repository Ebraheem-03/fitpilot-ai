"""The demo gym for local development, e2e and CI (M5 S1, FR-11).

CLI: `app/scripts/seed_demo_gym.py`.

`seed_demo_gym` makes "FitPilot Demo Gym" and puts the given users in it: one gym admin, any
number of trainers and members (members share with trainers and are spread over the trainers).
It is idempotent: a second run with the same ids changes nothing and writes no audit event. Every
change it does make is audited with the system as actor (`actor_role = system`).

It never demotes a platform admin, and it refuses an id given for two roles. Display names are
placeholders ("Demo member 1"), never real names.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models import GymMembership, MembershipStatus, User, UserRole
from app.repositories import gym_operations as repo
from app.repositories import users as users_repo
from app.services.gym_operations import audit

DEMO_GYM_NAME = "FitPilot Demo Gym"


@dataclass(frozen=True)
class SeedResult:
    gym_id: uuid.UUID
    join_code: str
    audit_events: int


class _Audit:
    def __init__(self, db: Session, gym_id: uuid.UUID | None) -> None:
        self.db, self.gym_id, self.count = db, gym_id, 0

    def __call__(
        self, action: str, target_type: str, target_id: uuid.UUID, **metadata: object
    ) -> None:
        audit.record(
            self.db, None, action, target_type, target_id, self.gym_id, {"via": "seed", **metadata}
        )
        self.count += 1


def seed_demo_gym(
    db: Session,
    *,
    admin_id: uuid.UUID,
    trainer_ids: Sequence[uuid.UUID] = (),
    member_ids: Sequence[uuid.UUID] = (),
    now: datetime | None = None,
) -> SeedResult:
    """Create or complete the demo gym in the caller's transaction (flushed, not committed)."""
    everyone = [admin_id, *trainer_ids, *member_ids]
    if len(set(everyone)) != len(everyone):
        raise ValueError("each user id may be given for one role only")
    now = now or datetime.now(UTC)

    gym = repo.get_gym_by_name(db, DEMO_GYM_NAME)
    created = gym is None
    if gym is None:
        gym = repo.add_gym(db, DEMO_GYM_NAME)
    record = _Audit(db, gym.id)
    if created:
        record("gym.created", "gym", gym.id)

    people = [(admin_id, UserRole.gym_admin, "Demo admin")]
    people += [(t, UserRole.trainer, f"Demo trainer {i}") for i, t in enumerate(trainer_ids, 1)]
    people += [(m, UserRole.member, f"Demo member {i}") for i, m in enumerate(member_ids, 1)]
    for user_id, role, label in people:
        user = users_repo.get_or_create(db, user_id)
        _set_role(user, role, record)
        _join(db, gym.id, user, role, label, now, record)

    for i, member_id in enumerate(member_ids):
        if not trainer_ids or repo.active_assignment(db, gym.id, member_id) is not None:
            continue
        trainer_id = trainer_ids[i % len(trainer_ids)]
        assignment = repo.add_assignment(
            db, gym_id=gym.id, trainer_id=trainer_id, member_id=member_id
        )
        record(
            "trainer_assignment.created",
            "trainer_assignment",
            assignment.id,
            trainer_id=trainer_id,
            member_id=member_id,
        )
    db.flush()
    return SeedResult(gym.id, gym.join_code, record.count)


def _set_role(user: User, role: UserRole, record: _Audit) -> None:
    if user.role is role:
        return
    if user.role is UserRole.platform_admin:
        raise ValueError("the seed never demotes a platform admin")
    before = user.role
    user.role = role
    record("user.role_changed", "user", user.id, from_role=before, to_role=role)


def _join(
    db: Session,
    gym_id: uuid.UUID,
    user: User,
    role: UserRole,
    label: str,
    now: datetime,
    record: _Audit,
) -> GymMembership:
    membership = repo.get_membership(db, gym_id, user.id)
    if membership is None:
        membership = repo.add_membership(
            db,
            gym_id=gym_id,
            user_id=user.id,
            display_name=label,
            # demo members agree to share with the gym's trainers, as joining requires
            sharing_consented_at=now if role is UserRole.member else None,
        )
        record("membership.created", "membership", membership.id, member_id=user.id, role=role)
    elif membership.status is not MembershipStatus.active:
        before = membership.status
        membership.status = MembershipStatus.active
        record(
            "membership.status_changed",
            "membership",
            membership.id,
            member_id=user.id,
            from_status=before,
            to_status=MembershipStatus.active,
        )
    return membership
