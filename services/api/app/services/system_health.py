"""System health for platform admins (FR-13, M5 S6): the in-process counters (`core/metrics.py`),
readiness (`services/readiness.py`), tracking reliability from saved sessions and the last finished
privacy-counter window. Aggregates only: nothing in the result names a member, session, request
or gym.
"""

from datetime import UTC, datetime, timedelta
from typing import get_args

from sqlalchemy.orm import Session

from app import __version__
from app.core.logging import privacy_counters
from app.core.metrics import Metrics
from app.repositories import system_health as repo
from app.schemas.session import TrackingDegradedReason
from app.schemas.system_health import (
    MAX_EXERCISES,
    SystemHealth,
    TrackingExerciseStats,
    TrackingReasonStats,
    TrackingStats,
)
from app.services import readiness
from app.services.session_rules import TRACKED_EVENT_TYPES

TRACKING_WINDOW_DAYS = 7
_REASONS = frozenset(get_args(TrackingDegradedReason))


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def tracking_stats(db: Session, now: datetime, days: int = TRACKING_WINDOW_DAYS) -> TrackingStats:
    since = now - timedelta(days=days)
    totals = repo.camera_totals(db, since, TRACKED_EVENT_TYPES)
    by_exercise = repo.camera_by_exercise(db, since, TRACKED_EVENT_TYPES)
    confidence = repo.avg_confidence_by_exercise(db, since)
    exercises = sorted(
        (
            TrackingExerciseStats(
                exercise_id=exercise_id,
                sessions_using_camera=c.sessions_using_camera,
                sessions_with_unreliable_tracking=c.sessions_with_unreliable_tracking,
                unreliable_share=_share(
                    c.sessions_with_unreliable_tracking, c.sessions_using_camera
                ),
                tracking_degraded_ms=c.tracking_degraded_ms,
                avg_tracking_confidence=(
                    round(confidence[exercise_id], 3) if exercise_id in confidence else None
                ),
            )
            for exercise_id, c in by_exercise.items()
        ),
        key=lambda e: (-e.sessions_using_camera, e.exercise_id),
    )[:MAX_EXERCISES]
    reasons = sorted(
        (
            TrackingReasonStats(reason=r.reason, spans=r.spans, duration_ms=r.duration_ms)
            for r in repo.degraded_reasons(db, since)
            if r.reason in _REASONS
        ),
        key=lambda r: (-r.spans, r.reason),
    )
    return TrackingStats(
        window_days=days,
        since=since,
        sessions_completed=repo.sessions_completed(db, since),
        sessions_using_camera=totals.sessions_using_camera,
        sessions_with_unreliable_tracking=totals.sessions_with_unreliable_tracking,
        unreliable_share=_share(
            totals.sessions_with_unreliable_tracking, totals.sessions_using_camera
        ),
        reasons=reasons,
        exercises=exercises,
    )


def build(db: Session, metrics: Metrics, env: str, now: datetime | None = None) -> SystemHealth:
    now = now or datetime.now(UTC)
    # The caller was authenticated against this database a moment ago, so it answers; readiness
    # here is mainly "are migrations at head".
    reason = readiness.not_ready_reason(db)
    snapshot = metrics.snapshot()
    tracking = tracking_stats(db, now)
    return SystemHealth.model_validate(
        {
            "service": {"name": "fitpilot-api", "version": __version__, "env": env[:32]},
            "generated_at": now,
            "started_at": datetime.fromtimestamp(metrics.started_at(), UTC),
            "uptime_s": max(0.0, metrics.uptime_s()),
            "readiness": {"status": "ready" if reason is None else "not_ready", "reason": reason},
            "window": snapshot["window"],
            "http": snapshot["http"],
            "llm": snapshot["llm"],
            "tracking": tracking,
            "privacy": {
                "window_s": privacy_counters.window_s,
                "last_window_counts": privacy_counters.last_window(),
            },
        }
    )
