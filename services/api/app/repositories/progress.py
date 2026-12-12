"""Reads for the progress view and the adjustment rules (FR-10). Every query is scoped by the
owning `user_id`; no function takes a session or record id without it. No business rules here."""

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PerformanceRecord, SessionStatus, WorkoutSession


def sessions_started_since(
    db: Session, user_id: uuid.UUID, since: datetime
) -> Sequence[WorkoutSession]:
    """The member's sessions started at or after `since`, oldest first (uses
    `ix_workout_sessions_user_id_started_at`)."""
    return db.scalars(
        select(WorkoutSession)
        .where(WorkoutSession.user_id == user_id, WorkoutSession.started_at >= since)
        .order_by(WorkoutSession.started_at, WorkoutSession.id)
    ).all()


def performance_for_sessions(
    db: Session, user_id: uuid.UUID, session_ids: Collection[uuid.UUID]
) -> Sequence[PerformanceRecord]:
    if not session_ids:
        return []
    return db.scalars(
        select(PerformanceRecord).where(
            PerformanceRecord.user_id == user_id, PerformanceRecord.session_id.in_(session_ids)
        )
    ).all()


def completed_for_plan(
    db: Session, user_id: uuid.UUID, plan_id: uuid.UUID, limit: int
) -> Sequence[WorkoutSession]:
    """Completed sessions that followed the plan version `plan_id`, newest first."""
    return db.scalars(
        select(WorkoutSession)
        .where(
            WorkoutSession.user_id == user_id,
            WorkoutSession.training_plan_id == plan_id,
            WorkoutSession.status == SessionStatus.completed,
            WorkoutSession.completed_at.is_not(None),
        )
        .order_by(WorkoutSession.completed_at.desc(), WorkoutSession.id.desc())
        .limit(limit)
    ).all()


def completed_by_ids(
    db: Session, user_id: uuid.UUID, session_ids: Collection[uuid.UUID]
) -> Sequence[WorkoutSession]:
    if not session_ids:
        return []
    return db.scalars(
        select(WorkoutSession).where(
            WorkoutSession.user_id == user_id,
            WorkoutSession.id.in_(session_ids),
            WorkoutSession.status == SessionStatus.completed,
        )
    ).all()
