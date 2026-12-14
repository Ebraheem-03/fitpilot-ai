"""Gym operations persistence (FR-11, ADR-0016): gyms, memberships, trainer assignments, audit
events and escalations. DB only, no rules: who may see what is decided in
`services/gym_operations/access.py`, which is the only caller that should turn these queries into
access decisions. Nothing here commits; callers own the transaction.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.models import (
    AuditActorRole,
    AuditEvent,
    Escalation,
    EscalationSource,
    EscalationStatus,
    Gym,
    GymMembership,
    MembershipStatus,
    TrainerAssignment,
)

# --- gyms ---------------------------------------------------------------------------------------


def get_gym(db: Session, gym_id: uuid.UUID) -> Gym | None:
    return db.get(Gym, gym_id)


def get_gym_by_name(db: Session, name: str) -> Gym | None:
    """The oldest gym with this exact name (names aren't unique; used by the demo seed)."""
    return db.scalars(
        select(Gym).where(Gym.name == name).order_by(Gym.created_at, Gym.id).limit(1)
    ).first()


def get_gym_by_join_code(db: Session, join_code: str) -> Gym | None:
    return db.scalars(select(Gym).where(Gym.join_code == join_code)).one_or_none()


def add_gym(db: Session, name: str) -> Gym:
    gym = Gym(name=name)
    db.add(gym)
    db.flush()
    return gym


# --- memberships --------------------------------------------------------------------------------


def get_membership(db: Session, gym_id: uuid.UUID, user_id: uuid.UUID) -> GymMembership | None:
    return db.scalars(
        select(GymMembership).where(
            GymMembership.gym_id == gym_id, GymMembership.user_id == user_id
        )
    ).one_or_none()


def add_membership(
    db: Session,
    *,
    gym_id: uuid.UUID,
    user_id: uuid.UUID,
    display_name: str | None,
    sharing_consented_at: datetime | None,
    status: MembershipStatus = MembershipStatus.active,
) -> GymMembership:
    membership = GymMembership(
        gym_id=gym_id,
        user_id=user_id,
        display_name=display_name,
        sharing_consented_at=sharing_consented_at,
        status=status,
    )
    db.add(membership)
    db.flush()
    return membership


def gym_ids_with_membership(
    db: Session, user_id: uuid.UUID, status: MembershipStatus = MembershipStatus.active
) -> list[uuid.UUID]:
    return list(
        db.scalars(
            select(GymMembership.gym_id)
            .where(GymMembership.user_id == user_id, GymMembership.status == status)
            .order_by(GymMembership.created_at, GymMembership.gym_id)
        )
    )


# --- trainer assignments ------------------------------------------------------------------------


def active_assignment(
    db: Session, gym_id: uuid.UUID, member_id: uuid.UUID
) -> TrainerAssignment | None:
    """The member's current assignment in the gym (at most one: partial unique index)."""
    return db.scalars(
        select(TrainerAssignment).where(
            TrainerAssignment.gym_id == gym_id,
            TrainerAssignment.member_id == member_id,
            TrainerAssignment.ended_at.is_(None),
        )
    ).one_or_none()


def add_assignment(
    db: Session, *, gym_id: uuid.UUID, trainer_id: uuid.UUID, member_id: uuid.UUID
) -> TrainerAssignment:
    assignment = TrainerAssignment(gym_id=gym_id, trainer_id=trainer_id, member_id=member_id)
    db.add(assignment)
    db.flush()
    return assignment


def end_assignment(db: Session, assignment: TrainerAssignment, at: datetime) -> None:
    assignment.ended_at = at
    db.flush()


@dataclass(frozen=True)
class TrainerLink:
    """One active assignment whose trainer and member memberships are both in good standing."""

    gym_id: uuid.UUID
    member_id: uuid.UUID
    assignment_id: uuid.UUID
    display_name: str | None
    assigned_at: datetime


def trainer_links(
    db: Session,
    trainer_id: uuid.UUID,
    *,
    gym_id: uuid.UUID | None = None,
    member_id: uuid.UUID | None = None,
) -> list[TrainerLink]:
    """Active assignments of `trainer_id` where the trainer's membership is active and the
    member's membership is active with sharing consent (ADR-0016 §2), oldest first."""
    trainer_ms = aliased(GymMembership)
    member_ms = aliased(GymMembership)
    stmt = (
        select(
            TrainerAssignment.gym_id,
            TrainerAssignment.member_id,
            TrainerAssignment.id,
            member_ms.display_name,
            TrainerAssignment.created_at,
        )
        .join(
            trainer_ms,
            (trainer_ms.gym_id == TrainerAssignment.gym_id)
            & (trainer_ms.user_id == TrainerAssignment.trainer_id),
        )
        .join(
            member_ms,
            (member_ms.gym_id == TrainerAssignment.gym_id)
            & (member_ms.user_id == TrainerAssignment.member_id),
        )
        .where(
            TrainerAssignment.trainer_id == trainer_id,
            TrainerAssignment.ended_at.is_(None),
            trainer_ms.status == MembershipStatus.active,
            member_ms.status == MembershipStatus.active,
            member_ms.sharing_consented_at.is_not(None),
        )
        .order_by(TrainerAssignment.created_at, TrainerAssignment.id)
    )
    if gym_id is not None:
        stmt = stmt.where(TrainerAssignment.gym_id == gym_id)
    if member_id is not None:
        stmt = stmt.where(TrainerAssignment.member_id == member_id)
    return [TrainerLink(*row) for row in db.execute(stmt).all()]


# --- audit events -------------------------------------------------------------------------------


def add_audit_event(
    db: Session,
    *,
    actor_id: uuid.UUID | None,
    actor_role: AuditActorRole,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    gym_id: uuid.UUID | None,
    details: dict[str, Any],
) -> AuditEvent:
    event = AuditEvent(
        actor_id=actor_id,
        actor_role=actor_role,
        action=action,
        target_type=target_type,
        target_id=target_id,
        gym_id=gym_id,
        details=details,
    )
    db.add(event)
    db.flush()
    return event


def list_audit_events(
    db: Session, gym_id: uuid.UUID, *, limit: int = 100, before: datetime | None = None
) -> Sequence[AuditEvent]:
    """The gym's events, newest first."""
    stmt = select(AuditEvent).where(AuditEvent.gym_id == gym_id)
    if before is not None:
        stmt = stmt.where(AuditEvent.created_at < before)
    return db.scalars(stmt.order_by(AuditEvent.created_at.desc(), AuditEvent.id).limit(limit)).all()


# --- escalations --------------------------------------------------------------------------------


def add_escalation(
    db: Session,
    *,
    gym_id: uuid.UUID,
    member_id: uuid.UUID,
    source: EscalationSource,
    reason_code: str,
    note: str | None = None,
    plan_id: uuid.UUID | None = None,
) -> Escalation:
    escalation = Escalation(
        gym_id=gym_id,
        member_id=member_id,
        source=source,
        reason_code=reason_code,
        note=note,
        plan_id=plan_id,
    )
    db.add(escalation)
    db.flush()
    return escalation


def unresolved_member_request(
    db: Session, gym_id: uuid.UUID, member_id: uuid.UUID
) -> Escalation | None:
    return db.scalars(
        select(Escalation).where(
            Escalation.gym_id == gym_id,
            Escalation.member_id == member_id,
            Escalation.source == EscalationSource.member_request,
            Escalation.status != EscalationStatus.resolved,
        )
    ).one_or_none()
