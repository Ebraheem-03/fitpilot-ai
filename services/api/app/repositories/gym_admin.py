"""Queries for joining a gym and running it (FR-11, ADR-0016; M5 S2). DB only, no rules: the
rules live in `services/gym_operations/membership.py` and `admin.py`, which call `access.py` first.
Kept apart from `gym_operations.py` (shared with the trainer and escalation slices). Nothing here
commits; callers own the transaction.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session, aliased

from app.models import (
    Escalation,
    EscalationStatus,
    Gym,
    GymMembership,
    MembershipStatus,
    SessionStatus,
    TrainerAssignment,
    User,
    UserRole,
    WorkoutSession,
)

# --- users --------------------------------------------------------------------------------------


def get_user(db: Session, user_id: uuid.UUID) -> User | None:
    return db.get(User, user_id)


def lock_user(db: Session, user_id: uuid.UUID) -> None:
    """Serialise gym membership changes of one user (join, leave, appointment) for the rest of the
    transaction, so two concurrent joins can't both pass the one-gym check. FOR NO KEY UPDATE, like
    `training_plans.lock_member`: it doesn't block the KEY SHARE locks foreign keys take."""
    db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


def set_role(db: Session, user: User, role: UserRole) -> None:
    user.role = role
    db.flush()


# --- gyms ---------------------------------------------------------------------------------------


def list_gyms(db: Session, gym_ids: Sequence[uuid.UUID] | None = None) -> Sequence[Gym]:
    stmt = select(Gym).order_by(Gym.created_at, Gym.id)
    if gym_ids is not None:
        stmt = stmt.where(Gym.id.in_(gym_ids))
    return db.scalars(stmt).all()


def set_join_code(db: Session, gym: Gym, code: str) -> None:
    gym.join_code = code
    db.flush()


# --- memberships --------------------------------------------------------------------------------


def memberships_of(db: Session, user_id: uuid.UUID) -> Sequence[GymMembership]:
    """All of a user's memberships, any status, oldest first."""
    return db.scalars(
        select(GymMembership)
        .where(GymMembership.user_id == user_id)
        .order_by(GymMembership.created_at, GymMembership.id)
    ).all()


def delete_membership(db: Session, membership: GymMembership) -> None:
    db.delete(membership)
    db.flush()


def set_status(db: Session, membership: GymMembership, status: MembershipStatus) -> None:
    membership.status = status
    db.flush()


def set_consent(db: Session, membership: GymMembership, at: datetime) -> None:
    membership.sharing_consented_at = at
    db.flush()


def display_names(
    db: Session, gym_id: uuid.UUID, user_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, str | None]:
    """The display names of those of `user_ids` who are members of the gym now (any status)."""
    if not user_ids:
        return {}
    rows = db.execute(
        select(GymMembership.user_id, GymMembership.display_name).where(
            GymMembership.gym_id == gym_id, GymMembership.user_id.in_(user_ids)
        )
    ).all()
    return {user_id: name for user_id, name in rows}


# --- trainer assignments ------------------------------------------------------------------------


def assignments_involving(db: Session, gym_id: uuid.UUID, user_id: uuid.UUID) -> int:
    """Active assignments in the gym where the user is the trainer or the member."""
    return (
        db.scalar(
            select(func.count())
            .select_from(TrainerAssignment)
            .where(
                TrainerAssignment.gym_id == gym_id,
                TrainerAssignment.ended_at.is_(None),
                (TrainerAssignment.trainer_id == user_id)
                | (TrainerAssignment.member_id == user_id),
            )
        )
        or 0
    )


def active_assignments_of_trainer(
    db: Session, trainer_id: uuid.UUID
) -> Sequence[TrainerAssignment]:
    return db.scalars(
        select(TrainerAssignment)
        .where(TrainerAssignment.trainer_id == trainer_id, TrainerAssignment.ended_at.is_(None))
        .order_by(TrainerAssignment.created_at, TrainerAssignment.id)
    ).all()


@dataclass(frozen=True)
class AssignedTrainerRow:
    member_id: uuid.UUID
    trainer_id: uuid.UUID
    assignment_id: uuid.UUID
    assigned_at: datetime
    display_name: str | None


def active_trainers(
    db: Session, gym_id: uuid.UUID, member_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, AssignedTrainerRow]:
    """member id -> their active assignment in the gym, with the trainer's display name."""
    if not member_ids:
        return {}
    trainer_ms = aliased(GymMembership)
    rows = db.execute(
        select(
            TrainerAssignment.member_id,
            TrainerAssignment.trainer_id,
            TrainerAssignment.id,
            TrainerAssignment.created_at,
            trainer_ms.display_name,
        )
        .join(
            trainer_ms,
            (trainer_ms.gym_id == TrainerAssignment.gym_id)
            & (trainer_ms.user_id == TrainerAssignment.trainer_id),
        )
        .where(
            TrainerAssignment.gym_id == gym_id,
            TrainerAssignment.member_id.in_(member_ids),
            TrainerAssignment.ended_at.is_(None),
        )
    ).all()
    return {row[0]: AssignedTrainerRow(*row) for row in rows}


# --- the admin's member list --------------------------------------------------------------------


@dataclass(frozen=True)
class MemberRow:
    membership: GymMembership
    role: UserRole
    sessions_recent: int
    last_workout_at: datetime | None


def member_page(
    db: Session, gym_id: uuid.UUID, *, since: datetime, limit: int, offset: int
) -> tuple[list[MemberRow], int]:
    """One page of the gym's memberships (oldest first) with the user's role and their completed
    workouts recorded in THIS gym: the count since `since` and the latest. Plus the total."""
    recent = (
        select(
            WorkoutSession.user_id.label("user_id"),
            func.count().filter(WorkoutSession.completed_at >= since).label("recent"),
            func.max(WorkoutSession.completed_at).label("last"),
        )
        .where(
            WorkoutSession.gym_id == gym_id,
            WorkoutSession.status == SessionStatus.completed,
        )
        .group_by(WorkoutSession.user_id)
        .subquery()
    )
    rows = db.execute(
        select(GymMembership, User.role, recent.c.recent, recent.c.last)
        .join(User, User.id == GymMembership.user_id)
        .outerjoin(recent, recent.c.user_id == GymMembership.user_id)
        .where(GymMembership.gym_id == gym_id)
        .order_by(GymMembership.created_at, GymMembership.id)
        .limit(limit)
        .offset(offset)
    ).all()
    total = db.scalar(
        select(func.count()).select_from(GymMembership).where(GymMembership.gym_id == gym_id)
    )
    page = [MemberRow(m, role, count or 0, last) for m, role, count, last in rows]
    return page, total or 0


# --- analytics ----------------------------------------------------------------------------------


def status_counts(db: Session, gym_id: uuid.UUID) -> dict[MembershipStatus, int]:
    rows = db.execute(
        select(GymMembership.status, func.count())
        .where(GymMembership.gym_id == gym_id)
        .group_by(GymMembership.status)
    ).all()
    return {status: count for status, count in rows}


def active_with_role(db: Session, gym_id: uuid.UUID, role: UserRole) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(GymMembership)
            .join(User, User.id == GymMembership.user_id)
            .where(
                GymMembership.gym_id == gym_id,
                GymMembership.status == MembershipStatus.active,
                User.role == role,
            )
        )
        or 0
    )


def active_members_without_trainer(db: Session, gym_id: uuid.UUID) -> int:
    assigned = select(TrainerAssignment.id).where(
        TrainerAssignment.gym_id == gym_id,
        TrainerAssignment.member_id == GymMembership.user_id,
        TrainerAssignment.ended_at.is_(None),
    )
    return (
        db.scalar(
            select(func.count())
            .select_from(GymMembership)
            .join(User, User.id == GymMembership.user_id)
            .where(
                GymMembership.gym_id == gym_id,
                GymMembership.status == MembershipStatus.active,
                User.role == UserRole.member,
                ~assigned.exists(),
            )
        )
        or 0
    )


def completed_per_week(db: Session, gym_id: uuid.UUID, since: datetime) -> dict[date, int]:
    """Completed workouts recorded in the gym since `since`, by the Monday (UTC) of their week,
    counting only people who are members of the gym now (leaving takes their workouts out)."""
    week = cast(func.date_trunc("week", func.timezone("UTC", WorkoutSession.completed_at)), Date)
    rows = db.execute(
        select(week, func.count())
        .join(
            GymMembership,
            (GymMembership.gym_id == WorkoutSession.gym_id)
            & (GymMembership.user_id == WorkoutSession.user_id),
        )
        .where(
            WorkoutSession.gym_id == gym_id,
            WorkoutSession.status == SessionStatus.completed,
            WorkoutSession.completed_at >= since,
        )
        .group_by(week)
    ).all()
    return {monday: count for monday, count in rows}


def unresolved_escalations(db: Session, gym_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Escalation)
            .where(Escalation.gym_id == gym_id, Escalation.status != EscalationStatus.resolved)
        )
        or 0
    )
