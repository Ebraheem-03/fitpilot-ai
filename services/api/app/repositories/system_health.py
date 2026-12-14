"""Platform-wide tracking aggregates for system health (FR-13, M5 S6). DB only, no rules.

Deliberately unscoped (a platform admin's view across every member), so every function returns
counts grouped by exercise or reason only: no member, session or gym id ever leaves this module.
Only COMPLETED sessions are read: their events are final and their performance records exist.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, distinct, func, select
from sqlalchemy.orm import Session

from app.models import (
    PerformanceRecord,
    SessionEventRow,
    SessionEventType,
    SessionStatus,
    WorkoutSession,
)

_DEGRADED = SessionEventType.tracking_degraded


@dataclass(frozen=True)
class CameraCounts:
    sessions_using_camera: int
    sessions_with_unreliable_tracking: int
    tracking_degraded_ms: int


@dataclass(frozen=True)
class ReasonCounts:
    reason: str
    spans: int
    duration_ms: int


def _completed_since(since: datetime) -> list[ColumnElement[bool]]:
    return [
        WorkoutSession.status == SessionStatus.completed,
        WorkoutSession.completed_at >= since,
    ]


def _camera_columns() -> list[Any]:
    degraded_ms = SessionEventRow.payload["duration_ms"].as_integer()
    return [
        func.count(distinct(SessionEventRow.session_id)),
        func.count(distinct(SessionEventRow.session_id)).filter(SessionEventRow.type == _DEGRADED),
        func.coalesce(func.sum(degraded_ms).filter(SessionEventRow.type == _DEGRADED), 0),
    ]


def sessions_completed(db: Session, since: datetime) -> int:
    stmt = select(func.count()).select_from(WorkoutSession).where(*_completed_since(since))
    return db.scalar(stmt) or 0


def camera_totals(db: Session, since: datetime, tracked_types: Collection[str]) -> CameraCounts:
    """Completed sessions with any camera event, and those with an unreliable-tracking span."""
    stmt = (
        select(*_camera_columns())
        .select_from(SessionEventRow)
        .join(WorkoutSession, WorkoutSession.id == SessionEventRow.session_id)
        .where(*_completed_since(since), SessionEventRow.type.in_(tracked_types))
    )
    row = db.execute(stmt).one()
    return CameraCounts(int(row[0]), int(row[1]), int(row[2]))


def camera_by_exercise(
    db: Session, since: datetime, tracked_types: Collection[str]
) -> dict[str, CameraCounts]:
    stmt = (
        select(SessionEventRow.exercise_id, *_camera_columns())
        .join(WorkoutSession, WorkoutSession.id == SessionEventRow.session_id)
        .where(*_completed_since(since), SessionEventRow.type.in_(tracked_types))
        .group_by(SessionEventRow.exercise_id)
    )
    return {
        str(row[0]): CameraCounts(int(row[1]), int(row[2]), int(row[3])) for row in db.execute(stmt)
    }


def degraded_reasons(db: Session, since: datetime) -> list[ReasonCounts]:
    reason = SessionEventRow.payload["reason"].as_string()
    duration = SessionEventRow.payload["duration_ms"].as_integer()
    stmt = (
        select(reason, func.count(), func.coalesce(func.sum(duration), 0))
        .join(WorkoutSession, WorkoutSession.id == SessionEventRow.session_id)
        .where(*_completed_since(since), SessionEventRow.type == _DEGRADED)
        .group_by(reason)
    )
    return [ReasonCounts(str(r[0]), int(r[1]), int(r[2])) for r in db.execute(stmt)]


def avg_confidence_by_exercise(db: Session, since: datetime) -> dict[str, float]:
    """Mean of the per-record confidence of counted reps; exercises with none are left out."""
    stmt = (
        select(PerformanceRecord.exercise_id, func.avg(PerformanceRecord.avg_tracking_confidence))
        .join(WorkoutSession, WorkoutSession.id == PerformanceRecord.session_id)
        .where(*_completed_since(since), PerformanceRecord.avg_tracking_confidence.is_not(None))
        .group_by(PerformanceRecord.exercise_id)
    )
    return {str(r[0]): float(r[1]) for r in db.execute(stmt)}
