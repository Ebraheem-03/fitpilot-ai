"""Escalation persistence (FR-11, FR-06, ADR-0016 §5). DB only, no rules: who may see or change an
escalation is decided in `services/gym_operations/` through `access.py`. Nothing here commits.

Creating a row and the "one unresolved member request" lookup live in
`repositories/gym_operations.py` (S1); this module adds the reads and state changes the trainer
and member endpoints need.
"""

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session, aliased

from app.models import (
    Escalation,
    EscalationStatus,
    GymMembership,
    MembershipStatus,
    TrainerAssignment,
    User,
    UserRole,
    UserStatus,
)

UNRESOLVED = (EscalationStatus.open, EscalationStatus.acknowledged)


def consenting_gym_ids(db: Session, member_id: uuid.UUID) -> list[uuid.UUID]:
    """Gyms where `member_id` holds an ACTIVE membership with sharing consent, oldest first."""
    return list(
        db.scalars(
            select(GymMembership.gym_id)
            .where(
                GymMembership.user_id == member_id,
                GymMembership.status == MembershipStatus.active,
                GymMembership.sharing_consented_at.is_not(None),
            )
            .order_by(GymMembership.created_at, GymMembership.gym_id)
        )
    )


def gyms_with_reachable_trainer(db: Session, member_id: uuid.UUID) -> list[uuid.UUID]:
    """Gyms where the member could be seen by an assigned trainer right now: the member's
    membership is active with consent, an assignment is active, the trainer's membership is
    active and the trainer's account is an active `trainer` (the same conditions as
    `access.trainer_members`), oldest membership first."""
    member_ms = aliased(GymMembership)
    trainer_ms = aliased(GymMembership)
    trainer = aliased(User)
    return list(
        db.scalars(
            select(member_ms.gym_id)
            .join(
                TrainerAssignment,
                (TrainerAssignment.gym_id == member_ms.gym_id)
                & (TrainerAssignment.member_id == member_ms.user_id)
                & TrainerAssignment.ended_at.is_(None),
            )
            .join(
                trainer_ms,
                (trainer_ms.gym_id == TrainerAssignment.gym_id)
                & (trainer_ms.user_id == TrainerAssignment.trainer_id),
            )
            .join(trainer, trainer.id == TrainerAssignment.trainer_id)
            .where(
                member_ms.user_id == member_id,
                member_ms.status == MembershipStatus.active,
                member_ms.sharing_consented_at.is_not(None),
                trainer_ms.status == MembershipStatus.active,
                trainer.role == UserRole.trainer,
                trainer.status == UserStatus.active,
            )
            .order_by(member_ms.created_at, member_ms.gym_id)
        )
    )


def list_for_member(db: Session, member_id: uuid.UUID, limit: int) -> Sequence[Escalation]:
    """The member's own escalations in every gym, newest first."""
    return db.scalars(
        select(Escalation)
        .where(Escalation.member_id == member_id)
        .order_by(Escalation.created_at.desc(), Escalation.id)
        .limit(limit)
    ).all()


def list_for_members(
    db: Session,
    scopes: Collection[tuple[uuid.UUID, uuid.UUID]],
    status: EscalationStatus | None,
    limit: int,
) -> Sequence[Escalation]:
    """Escalations of the given (gym_id, member_id) pairs, newest first, at most `limit`.
    `status=None` means the unresolved ones (open and acknowledged); resolved ones come only when
    asked for, so they can never push a new request past the limit."""
    if not scopes:
        return []
    wanted = UNRESOLVED if status is None else (status,)
    stmt = select(Escalation).where(
        tuple_(Escalation.gym_id, Escalation.member_id).in_(list(scopes)),
        Escalation.status.in_(wanted),
    )
    order = (Escalation.created_at.desc(), Escalation.id.desc())
    return db.scalars(stmt.order_by(*order).limit(limit)).all()


def get_in_scopes(
    db: Session,
    escalation_id: uuid.UUID,
    scopes: Collection[tuple[uuid.UUID, uuid.UUID]],
    *,
    for_update: bool = False,
) -> Escalation | None:
    """The escalation if it belongs to one of the (gym_id, member_id) pairs, else None."""
    if not scopes:
        return None
    stmt = select(Escalation).where(
        Escalation.id == escalation_id,
        tuple_(Escalation.gym_id, Escalation.member_id).in_(list(scopes)),
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return db.scalars(stmt).one_or_none()


def unresolved_counts(
    db: Session, scopes: Collection[tuple[uuid.UUID, uuid.UUID]]
) -> dict[tuple[uuid.UUID, uuid.UUID], int]:
    """(gym_id, member_id) -> open or acknowledged escalations."""
    if not scopes:
        return {}
    rows = db.execute(
        select(Escalation.gym_id, Escalation.member_id, func.count())
        .where(
            tuple_(Escalation.gym_id, Escalation.member_id).in_(list(scopes)),
            Escalation.status.in_(UNRESOLVED),
        )
        .group_by(Escalation.gym_id, Escalation.member_id)
    ).all()
    return {(gym_id, member_id): count for gym_id, member_id, count in rows}


def acknowledge(db: Session, escalation: Escalation) -> None:
    escalation.status = EscalationStatus.acknowledged
    db.flush()


def resolve(
    db: Session,
    escalation: Escalation,
    *,
    resolution_code: str,
    resolution_note: str | None,
    resolved_by: uuid.UUID,
    at: datetime,
) -> None:
    escalation.status = EscalationStatus.resolved
    escalation.resolution_code = resolution_code
    escalation.resolution_note = resolution_note
    escalation.resolved_by = resolved_by
    escalation.resolved_at = at
    db.flush()
