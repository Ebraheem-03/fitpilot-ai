"""Reads for the trainer's member views (M5 S3, FR-11, FR-10). DB only, no rules: callers pass
member ids they already got from `services/gym_operations/access.py`. Nothing here commits."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    PlanSource,
    PlanStatus,
    SessionStatus,
    TrainingPlanRecord,
    WorkoutSession,
)


@dataclass(frozen=True)
class SessionStats:
    last_completed_at: datetime | None
    completed_since: int


def session_stats(
    db: Session, member_ids: Collection[uuid.UUID], since: datetime
) -> dict[uuid.UUID, SessionStats]:
    """member_id -> latest completion and how many sessions were completed at or after `since`."""
    if not member_ids:
        return {}
    rows = db.execute(
        select(
            WorkoutSession.user_id,
            func.max(WorkoutSession.completed_at),
            func.count().filter(WorkoutSession.completed_at >= since),
        )
        .where(
            WorkoutSession.user_id.in_(list(member_ids)),
            WorkoutSession.status == SessionStatus.completed,
        )
        .group_by(WorkoutSession.user_id)
    ).all()
    return {user_id: SessionStats(last, count) for user_id, last, count in rows}


@dataclass(frozen=True)
class PlanState:
    active_version: int | None
    newest_generated_version: int | None
    newest_generated_status: PlanStatus | None


def plan_states(db: Session, member_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, PlanState]:
    """member_id -> the active version and the newest generated version with its status."""
    if not member_ids:
        return {}
    ids = list(member_ids)
    active: dict[uuid.UUID, int] = {
        user_id: version
        for user_id, version in db.execute(
            select(TrainingPlanRecord.user_id, TrainingPlanRecord.version).where(
                TrainingPlanRecord.user_id.in_(ids),
                TrainingPlanRecord.status == PlanStatus.active,
            )
        ).all()
    }
    newest = (
        select(
            TrainingPlanRecord.user_id.label("user_id"),
            func.max(TrainingPlanRecord.version).label("version"),
        )
        .where(
            TrainingPlanRecord.user_id.in_(ids),
            TrainingPlanRecord.source == PlanSource.generated,
        )
        .group_by(TrainingPlanRecord.user_id)
        .subquery()
    )
    generated = {
        user_id: (version, status)
        for user_id, version, status in db.execute(
            select(
                TrainingPlanRecord.user_id, TrainingPlanRecord.version, TrainingPlanRecord.status
            ).join(
                newest,
                (newest.c.user_id == TrainingPlanRecord.user_id)
                & (newest.c.version == TrainingPlanRecord.version),
            )
        ).all()
    }
    out: dict[uuid.UUID, PlanState] = {}
    for member_id in ids:
        version, status = generated.get(member_id, (None, None))
        out[member_id] = PlanState(active.get(member_id), version, status)
    return out


def recent_completed(db: Session, member_id: uuid.UUID, limit: int) -> Sequence[WorkoutSession]:
    """The member's completed sessions, most recently completed first."""
    return db.scalars(
        select(WorkoutSession)
        .where(
            WorkoutSession.user_id == member_id,
            WorkoutSession.status == SessionStatus.completed,
        )
        .order_by(WorkoutSession.completed_at.desc(), WorkoutSession.id)
        .limit(limit)
    ).all()
