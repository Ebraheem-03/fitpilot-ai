"""The demo gym for local development, e2e and CI (M5 S1, FR-11).

CLI: `app/scripts/seed_demo_gym.py`.

`seed_demo_gym` makes "FitPilot Demo Gym" and puts the given users in it: one gym admin, any
number of trainers and members (members share with trainers and are spread over the trainers).
It is idempotent: a second run with the same ids changes nothing and writes no audit event. Every
change it does make is audited with the system as actor (`actor_role = system`).

Display names are placeholders ("Demo member 1"), never real names. Before changing anything it
refuses (ValueError):
- an id given for two roles;
- a user with a membership (any status) in ANOTHER gym: one gym per user (ADR-0016, M5);
- a user whose role is not `member`, unless they are already in the demo gym with exactly the role
  asked for (a re-run). So it never demotes a platform admin and never moves staff of another gym,
  or swaps the roles it gave earlier.

Sharing consent: a real member gives it when they join with the gym's code. The seed records it
for its members only when the caller says so (`member_sharing_consent=True`), which the CLI does
for local, test and CI databases only, for dev convenience: nobody there is a real person. Hosted
runs (`--allow-hosted`) refuse `--member` altogether; members of a hosted gym join by code.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models import GymMembership, MembershipStatus, User, UserRole
from app.repositories import gym_admin as admin_repo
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
    member_sharing_consent: bool,
    now: datetime | None = None,
) -> SeedResult:
    """Create or complete the demo gym in the caller's transaction (flushed, not committed).

    `member_sharing_consent=True` records sharing consent for new demo members (local, test and
    CI data only; see the module docstring). Raises ValueError before changing anything."""
    everyone = [admin_id, *trainer_ids, *member_ids]
    if len(set(everyone)) != len(everyone):
        raise ValueError("each user id may be given for one role only")
    now = now or datetime.now(UTC)

    people = [(admin_id, UserRole.gym_admin, "Demo admin")]
    people += [(t, UserRole.trainer, f"Demo trainer {i}") for i, t in enumerate(trainer_ids, 1)]
    people += [(m, UserRole.member, f"Demo member {i}") for i, m in enumerate(member_ids, 1)]

    gym = repo.get_gym_by_name(db, DEMO_GYM_NAME)
    users = []
    for user_id, role, _ in people:
        user = users_repo.get_or_create(db, user_id)
        admin_repo.lock_user(db, user.id)  # like joins and appointments: one gym per user
        _check(db, gym.id if gym is not None else None, user, role)
        users.append(user)

    created = gym is None
    if gym is None:
        gym = repo.add_gym(db, DEMO_GYM_NAME)
    record = _Audit(db, gym.id)
    if created:
        record("gym.created", "gym", gym.id)

    for user, (_, role, label) in zip(users, people, strict=True):
        _set_role(user, role, record)
        consent = now if role is UserRole.member and member_sharing_consent else None
        _join(db, gym.id, user, role, label, consent, record)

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


def _check(db: Session, demo_gym_id: uuid.UUID | None, user: User, role: UserRole) -> None:
    """Refuse a user the seed must not touch. The messages carry no ids (CLI output)."""
    if user.role is UserRole.platform_admin:
        raise ValueError("the seed never demotes a platform admin")
    gyms = {m.gym_id for m in admin_repo.memberships_of(db, user.id)}
    if gyms - {demo_gym_id}:
        raise ValueError(
            f"a user given as {role.value} belongs to another gym; one gym per user, so the seed "
            "leaves them alone"
        )
    if user.role is not UserRole.member and not (user.role is role and demo_gym_id in gyms):
        raise ValueError(
            f"a user given as {role.value} is not a member (role {user.role.value}); the seed "
            "only changes plain members, or keeps the role it gave in the demo gym"
        )


def _set_role(user: User, role: UserRole, record: _Audit) -> None:
    if user.role is role:
        return
    before = user.role
    user.role = role
    record("user.role_changed", "user", user.id, from_role=before, to_role=role)


def _join(
    db: Session,
    gym_id: uuid.UUID,
    user: User,
    role: UserRole,
    label: str,
    sharing_consented_at: datetime | None,
    record: _Audit,
) -> GymMembership:
    membership = repo.get_membership(db, gym_id, user.id)
    if membership is None:
        membership = repo.add_membership(
            db,
            gym_id=gym_id,
            user_id=user.id,
            display_name=label,
            # set only on local/test/CI runs (dev convenience); hosted members join by code
            sharing_consented_at=sharing_consented_at,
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
