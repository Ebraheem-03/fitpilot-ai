"""Workout sessions (FR-07, ADR-0011). Every operation is scoped to the calling member: a session
that is not theirs is indistinguishable from one that does not exist.

Logging (FR-13): ids, counts, event types, outcomes and timings only. Never measurement values,
notes, idempotency keys or payloads.
"""

import logging
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.models import (
    PerformanceRecord,
    SessionEventType,
    SessionStatus,
    User,
    WorkoutSession,
)
from app.repositories import workout_sessions as repo
from app.schemas.session import (
    RepCompletedEvent,
    SessionEvent,
    SessionEventBatch,
    SessionSummary,
    TrackingDegradedEvent,
)
from app.schemas.workout_session import (
    CompleteSession,
    EventIngestResult,
    ExerciseProgress,
    StartSession,
    WorkoutSessionBrief,
    WorkoutSessionOut,
    WorkoutSessionPage,
)
from app.services import profiles, session_rules
from app.services.catalog import load_catalog
from app.services.plans import service as training_plans
from app.services.session_summary import build_summary

logger = logging.getLogger("fitpilot.sessions")

# Abuse guard, not a product limit: a long workout is a few hundred events.
MAX_EVENTS_PER_SESSION = 5000

_EVENT = TypeAdapter(SessionEvent)


class SessionNotFound(Exception):
    pass


class SessionCompleted(Exception):
    pass


class SessionIdMismatch(Exception):
    pass


class TrackingConsentRequired(Exception):
    pass


class InvalidEvents(Exception):
    def __init__(self, errors: list[session_rules.EventError]) -> None:
        super().__init__("invalid events")
        self.errors = errors


class EventLimitReached(Exception):
    pass


class IdempotencyKeyReuse(Exception):
    pass


class PlanNotFound(Exception):
    """The referenced training plan doesn't exist or isn't the caller's."""


class PlanDayOutOfRange(Exception):
    """`plan_day_index` is not a day of that plan."""


def _without_nulls(payload: dict[str, Any]) -> dict[str, Any]:
    """Rows stored before optional fields stopped accepting null may still carry them."""
    return {k: v for k, v in payload.items() if v is not None}


def _owned(
    db: Session, user: User, session_id: uuid.UUID, action: str, *, for_update: bool = False
) -> WorkoutSession:
    session = repo.get_owned(db, user.id, session_id, for_update=for_update)
    if session is None:
        log_event(
            logger, "session.not_found", logging.WARNING, session_id=str(session_id), action=action
        )
        raise SessionNotFound
    return session


# --- lifecycle -------------------------------------------------------------------------------


def start(
    db: Session, user: User, data: StartSession, idempotency_key: str | None
) -> tuple[WorkoutSession, bool]:
    """Returns (session, created). The same Idempotency-Key returns the same session."""
    if idempotency_key is not None:
        existing = repo.get_by_start_key(db, user.id, idempotency_key)
        if existing is not None:
            return _replayed_start(existing, data), False

    if data.training_plan_id is not None:
        _check_plan_day(db, user, data.training_plan_id, data.plan_day_index)
    gyms = repo.active_gym_ids(db, user.id)
    session = repo.add(
        db,
        user_id=user.id,
        gym_id=gyms[0] if len(gyms) == 1 else None,
        training_plan_id=data.training_plan_id,
        plan_day_index=data.plan_day_index,
        start_idempotency_key=idempotency_key,
    )
    if session is None:  # lost a race on the key: the winner's session is the answer
        assert idempotency_key is not None
        winner = repo.get_by_start_key(db, user.id, idempotency_key)
        assert winner is not None
        return _replayed_start(winner, data), False
    db.commit()
    log_event(
        logger,
        "session.started",
        session_id=str(session.id),
        has_plan=data.training_plan_id is not None,
        has_gym=session.gym_id is not None,
    )
    return session, True


def _check_plan_day(db: Session, user: User, plan_id: uuid.UUID, day_index: int | None) -> None:
    """The plan must be the caller's (another member's is "not found") and the day must exist in
    it as the member sees it (days Monday first; a plan in review has none)."""
    try:
        plan = training_plans.get_own(db, user, plan_id, action="start_session")
    except training_plans.PlanNotFound as e:
        raise PlanNotFound from e
    if day_index is None or day_index >= training_plans.day_count(plan):
        log_event(logger, "session.start_rejected", logging.WARNING, reason="plan_day_out_of_range")
        raise PlanDayOutOfRange


def _replayed_start(session: WorkoutSession, data: StartSession) -> WorkoutSession:
    if (session.training_plan_id, session.plan_day_index) != (
        data.training_plan_id,
        data.plan_day_index,
    ):
        log_event(logger, "session.start_rejected", logging.WARNING, reason="idempotency_key_reuse")
        raise IdempotencyKeyReuse
    log_event(logger, "session.start_replayed", session_id=str(session.id))
    return session


def get(db: Session, user: User, session_id: uuid.UUID) -> WorkoutSessionOut:
    return to_out(db, _owned(db, user, session_id, "get"))


def to_out(db: Session, session: WorkoutSession) -> WorkoutSessionOut:
    """The session resource; a started session carries its `progress`."""
    out = WorkoutSessionOut.model_validate(session)
    if session.status is SessionStatus.started:
        out = out.model_copy(update={"progress": _progress(db, session.id)})
    return out


def _progress(db: Session, session_id: uuid.UUID) -> dict[str, ExerciseProgress]:
    """Per exercise: stored set indexes, skipped, highest set index seen (stored events only).
    Lets the web runner resume after losing its local ledger."""
    stored_sets: dict[str, set[int]] = {}
    highest: dict[str, int] = {}
    skipped: set[str] = set()
    seen: set[str] = set()
    for exercise_id, type_, set_index in repo.set_progress_rows(db, session_id):
        seen.add(exercise_id)
        if type_ == SessionEventType.exercise_skipped.value:
            skipped.add(exercise_id)
            continue
        if set_index is None:
            continue
        highest[exercise_id] = max(highest.get(exercise_id, set_index), set_index)
        if type_ != SessionEventType.rep_completed.value:
            stored_sets.setdefault(exercise_id, set()).add(set_index)
    return {
        exercise_id: ExerciseProgress(
            set_indexes=sorted(stored_sets.get(exercise_id, ())),
            skipped=exercise_id in skipped,
            highest_set_index=highest.get(exercise_id),
        )
        for exercise_id in sorted(seen)
    }


def list_own(db: Session, user: User, limit: int, offset: int) -> WorkoutSessionPage:
    rows, total = repo.list_page(db, user.id, limit, offset)
    return WorkoutSessionPage(
        items=[WorkoutSessionBrief.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def delete(db: Session, user: User, session_id: uuid.UUID) -> None:
    session = _owned(db, user, session_id, "delete", for_update=True)
    repo.delete_session(db, session)
    db.commit()
    log_event(logger, "session.deleted", session_id=str(session_id))


# --- events ----------------------------------------------------------------------------------


def ingest_events(
    db: Session, user: User, session_id: uuid.UUID, batch: SessionEventBatch
) -> EventIngestResult:
    started = time.perf_counter()
    events = batch.events
    session = _owned(db, user, session_id, "ingest_events", for_update=True)

    def reject(reason: str, exc: Exception, **extra: int) -> Exception:
        log_event(
            logger,
            "session.events_rejected",
            logging.WARNING,
            session_id=str(session_id),
            reason=reason,
            received=len(events),
            **extra,
        )
        db.rollback()  # release the row lock
        return exc

    if any(e.session_id != session_id for e in events):
        raise reject("session_id_mismatch", SessionIdMismatch())
    if session.status is SessionStatus.completed:
        raise reject("session_completed", SessionCompleted())
    if any(e.type in session_rules.TRACKED_EVENT_TYPES for e in events) and not (
        profiles.has_tracking_consent(db, user)
    ):
        raise reject("tracking_consent_required", TrackingConsentRequired())

    errors = session_rules.validate_events(
        events, load_catalog(), repo.shown_cue_keys(db, session_id)
    )
    if errors:
        raise reject("invalid_events", InvalidEvents(errors), invalid_count=len(errors))

    keys = {e.idempotency_key for e in events}
    stored_before = repo.stored_payloads(db, session_id, keys)
    new_keys = keys - stored_before.keys()
    if repo.count_events(db, session_id) + len(new_keys) > MAX_EVENTS_PER_SESSION:
        raise reject("event_limit_reached", EventLimitReached())

    # A repeated key is a duplicate and the first stored event wins, even when the payload
    # differs; those are counted apart (a retrying client resends identical events).
    first_seen: dict[str, dict[str, Any]] = {}
    conflicting = 0
    rows = []
    for e in events:
        # Optional fields are omitted, never null (zod `.optional()`, PR #45 nit #1).
        payload = e.model_dump(mode="json", exclude_none=True)
        known = stored_before.get(e.idempotency_key) or first_seen.get(e.idempotency_key)
        if known is not None:
            if _without_nulls(known) != payload:
                conflicting += 1
            continue
        first_seen[e.idempotency_key] = payload
        rows.append(
            {
                "session_id": session_id,
                "idempotency_key": e.idempotency_key,
                "type": SessionEventType(e.type),
                "exercise_id": e.exercise_id,
                "occurred_at": e.occurred_at,
                "payload": payload,
            }
        )
    accepted = repo.insert_events(db, rows)
    db.commit()

    result = EventIngestResult(
        accepted=accepted, duplicates=len(events) - accepted, conflicting_duplicates=conflicting
    )
    if conflicting:
        log_event(
            logger,
            "session.events_conflicting_duplicates",
            logging.WARNING,
            session_id=str(session_id),
            count=conflicting,
        )
    log_event(
        logger,
        "session.events_ingested",
        session_id=str(session_id),
        received=len(events),
        accepted=result.accepted,
        duplicates=result.duplicates,
        conflicting_duplicates=result.conflicting_duplicates,
        type_counts=dict(Counter(e.type for e in events)),
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
    )
    return result


# --- completion ------------------------------------------------------------------------------


def complete(
    db: Session,
    user: User,
    session_id: uuid.UUID,
    data: CompleteSession | None,
    idempotency_key: str | None,
) -> SessionSummary:
    """Idempotent: the first call computes and stores the summary from the stored events; any
    later call (same Idempotency-Key or not, same body or not) returns that stored summary."""
    started = time.perf_counter()
    session = _owned(db, user, session_id, "complete", for_update=True)
    if session.status is SessionStatus.completed and session.summary is not None:
        db.rollback()
        log_event(logger, "session.completed", session_id=str(session_id), replayed=True)
        return SessionSummary.model_validate(session.summary)

    data = data or CompleteSession()
    rows = repo.stored_events(db, session_id)
    # Rows stored before optional fields stopped accepting null may still carry them.
    events = [
        _EVENT.validate_python({k: v for k, v in row.payload.items() if v is not None})
        for row in rows
    ]
    completed_at = datetime.now(UTC)
    summary, metrics = build_summary(
        session_id=session_id,
        started_at=session.started_at,
        completed_at=completed_at,
        events=events,
        catalog=load_catalog(),
        perceived_difficulty=data.perceived_difficulty,
        note=data.note,
    )
    stored = summary.model_dump(mode="json")
    repo.mark_completed(
        db,
        session,
        completed_at=completed_at,
        perceived_difficulty=data.perceived_difficulty,
        note=data.note,
        summary=stored,
    )
    repo.add_performance_records(
        db,
        (
            PerformanceRecord(
                session_id=session_id,
                user_id=user.id,
                gym_id=session.gym_id,
                exercise_id=m.exercise_id,
                skipped=m.skipped,
                tracked=m.tracked,
                set_count=m.set_count,
                total_reps=m.total_reps,
                total_duration_s=m.total_duration_s,
                avg_tracking_confidence=m.avg_tracking_confidence,
                tracking_degraded_ms=m.tracking_degraded_ms,
                cue_count=m.cue_count,
                cue_counts=m.cue_counts,
            )
            for m in metrics
        ),
    )
    db.commit()
    _log_tracking_failure(session_id, events)
    log_event(
        logger,
        "session.completed",
        session_id=str(session_id),
        replayed=False,
        has_idempotency_key=idempotency_key is not None,
        event_count=len(events),
        exercise_count=len(summary.exercises),
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
    )
    return SessionSummary.model_validate(stored)


def _log_tracking_failure(session_id: uuid.UUID, events: list[SessionEvent]) -> None:
    """FR-13 acceptance: a pose-tracking failure is a diagnosable event. One per completed session
    with any span of unreliable tracking: catalogue exercise ids, reason codes, span count and
    duration, and how many reps the camera still counted. Never measurement values or notes."""
    spans = [e for e in events if isinstance(e, TrackingDegradedEvent)]
    if not spans:
        return
    log_event(
        logger,
        "session.tracking_unreliable",
        logging.WARNING,
        session_id=str(session_id),
        spans=len(spans),
        degraded_ms=sum(e.duration_ms for e in spans),
        reasons=dict(sorted(Counter(e.reason for e in spans).items())),
        exercise_ids=sorted({e.exercise_id for e in spans}),
        counted_reps=sum(1 for e in events if isinstance(e, RepCompletedEvent)),
    )
