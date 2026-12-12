"""The member's progress view (FR-10): consistency, completion and per-exercise totals over a
window of weeks, from `performance_records` and their sessions.

It reports what was recorded and nothing else: sessions, sets, reps, seconds, cue counts and the
difficulty the member reported. It never compares those numbers to a physical change.

Weeks run Monday to Sunday in UTC, and the window starts on the Monday `weeks - 1` weeks before
this week. Sessions are those STARTED in the window; a session counts as completed on the day it
was completed.

Logging (FR-13): ids and counts only.
"""

import logging
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.models import PerformanceRecord, SessionStatus, User, WorkoutSession
from app.repositories import progress as repo
from app.repositories import training_plans as plans_repo
from app.schemas.progress import (
    POINTS_PER_EXERCISE,
    Completion,
    Consistency,
    ExerciseProgress,
    ProgressPoint,
    ProgressSummary,
    ProgressWeek,
)
from app.services.plans import service as plans

logger = logging.getLogger("fitpilot.progress")


def window_start(now: datetime, weeks: int) -> datetime:
    """Midnight UTC on the Monday of the first week of the window."""
    monday = now.astimezone(UTC).date() - timedelta(days=now.astimezone(UTC).weekday())
    return datetime.combine(monday - timedelta(weeks=weeks - 1), time.min, tzinfo=UTC)


def _week_of(moment: datetime) -> date:
    day = moment.astimezone(UTC).date()
    return day - timedelta(days=day.weekday())


def exercise_difficulties(session: WorkoutSession) -> dict[str, int]:
    """exercise_id -> the difficulty the member reported for it, from the stored summary."""
    summary: dict[str, Any] = session.summary or {}
    return {
        e["exercise_id"]: e["perceived_difficulty"]
        for e in summary.get("exercises", [])
        if e.get("perceived_difficulty") is not None
    }


def build_progress(
    db: Session, user: User, weeks: int, *, now: datetime | None = None
) -> ProgressSummary:
    now = now or datetime.now(UTC)
    since = window_start(now, weeks)
    sessions = repo.sessions_started_since(db, user.id, since)
    completed = [s for s in sessions if s.status is SessionStatus.completed and s.completed_at]
    records = repo.performance_for_sessions(db, user.id, [s.id for s in completed])
    by_session = {s.id: s for s in completed}

    consistency = _consistency(db, user, completed, since, now, weeks)
    exercises = _exercises(records, by_session)
    result = ProgressSummary(
        weeks=weeks,
        since=since,
        until=now,
        consistency=consistency,
        completion=Completion(
            sessions_started=len(sessions),
            sessions_completed=len(completed),
            exercises_recorded=sum(1 for r in records if not r.skipped),
            exercises_skipped=sum(1 for r in records if r.skipped),
        ),
        exercises=exercises,
    )
    log_event(
        logger,
        "progress.viewed",
        weeks=weeks,
        sessions_completed=len(completed),
        exercises=len(exercises),
    )
    return result


def _consistency(
    db: Session,
    user: User,
    completed: list[WorkoutSession],
    since: datetime,
    now: datetime,
    weeks: int,
) -> Consistency:
    per_week: dict[date, int] = defaultdict(int)
    days: set[date] = set()
    for session in completed:
        assert session.completed_at is not None
        per_week[_week_of(session.completed_at)] += 1
        days.add(session.completed_at.astimezone(UTC).date())
    starts = [since.date() + timedelta(weeks=i) for i in range(weeks)]
    detail = [ProgressWeek(week_start=s, sessions_completed=per_week.get(s, 0)) for s in starts]

    active = plans_repo.get_active(db, user.id)
    target = plans.day_count(active) if active is not None else None
    if not target:
        target = None
    return Consistency(
        sessions_completed=len(completed),
        active_days=len(days),
        target_days_per_week=target,
        weeks_at_target=(
            sum(1 for w in detail if w.sessions_completed >= target) if target is not None else None
        ),
        weeks_detail=detail,
    )


def _exercises(
    records: list[PerformanceRecord] | Any, sessions: dict[Any, WorkoutSession]
) -> list[ExerciseProgress]:
    difficulty = {sid: exercise_difficulties(s) for sid, s in sessions.items()}
    grouped: dict[str, list[tuple[datetime, PerformanceRecord]]] = defaultdict(list)
    for record in records:
        session = sessions[record.session_id]
        assert session.completed_at is not None
        grouped[record.exercise_id].append((session.completed_at, record))

    out: list[tuple[datetime, ExerciseProgress]] = []
    for exercise_id, rows in grouped.items():
        rows.sort(key=lambda pair: (pair[0], str(pair[1].session_id)))
        cue_counts: dict[str, int] = defaultdict(int)
        for _, record in rows:
            for rule_id, count in record.cue_counts.items():
                cue_counts[rule_id] += count
        points = [
            ProgressPoint(
                session_id=record.session_id,
                completed_at=completed_at,
                skipped=record.skipped,
                tracked=record.tracked,
                set_count=record.set_count,
                total_reps=record.total_reps,
                total_duration_s=record.total_duration_s,
                cue_count=record.cue_count,
                perceived_difficulty=difficulty[record.session_id].get(exercise_id),
            )
            for completed_at, record in rows
        ]
        out.append(
            (
                rows[-1][0],
                ExerciseProgress(
                    exercise_id=exercise_id,
                    sessions_done=sum(1 for _, r in rows if not r.skipped),
                    sessions_skipped=sum(1 for _, r in rows if r.skipped),
                    total_sets=sum(r.set_count for _, r in rows),
                    total_reps=sum(r.total_reps for _, r in rows),
                    total_duration_s=sum(r.total_duration_s for _, r in rows),
                    cue_count=sum(r.cue_count for _, r in rows),
                    cue_counts=dict(cue_counts),
                    points=points[-POINTS_PER_EXERCISE:],
                ),
            )
        )
    out.sort(key=lambda pair: (pair[0], pair[1].exercise_id), reverse=True)
    return [progress for _, progress in out]
