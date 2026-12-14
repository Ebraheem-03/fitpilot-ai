"""Builders for gym-operations tests (M5, ADR-0016): users with a role, gyms, memberships and
trainer assignments, straight into the per-test transaction."""

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models import (
    Gym,
    GymMembership,
    MembershipStatus,
    TrainerAssignment,
    User,
    UserRole,
)

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def user(db: Session, role: UserRole = UserRole.member) -> User:
    row = User(id=uuid.uuid4(), role=role)
    db.add(row)
    db.flush()
    return row


def gym(db: Session, name: str = "Test Gym") -> Gym:
    row = Gym(name=name)
    db.add(row)
    db.flush()
    return row


def join(
    db: Session,
    gym_id: uuid.UUID,
    who: User,
    *,
    status: MembershipStatus = MembershipStatus.active,
    consented: bool = True,
    display_name: str | None = "Sam",
) -> GymMembership:
    row = GymMembership(
        gym_id=gym_id,
        user_id=who.id,
        status=status,
        display_name=display_name,
        sharing_consented_at=NOW if consented else None,
    )
    db.add(row)
    db.flush()
    return row


def assign(
    db: Session, gym_id: uuid.UUID, trainer: User, member: User, *, ended: bool = False
) -> TrainerAssignment:
    row = TrainerAssignment(
        gym_id=gym_id,
        trainer_id=trainer.id,
        member_id=member.id,
        ended_at=datetime.now(UTC) if ended else None,
    )
    db.add(row)
    db.flush()
    return row
