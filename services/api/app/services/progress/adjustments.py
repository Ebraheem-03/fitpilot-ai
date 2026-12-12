"""Rule-based plan adjustments from recorded history (FR-10, M4 S6).

Fixed rules look at what the member RECORDED against their current plan and may propose a small
change to one exercise's reps (or seconds). They never decide anything:

- A change is only a PROPOSAL, made through `modification.propose_modification` like the member's
  own edits and the assistant's, so it is validated like a generated plan and only the member's
  own accept (`POST /training-plans/{id}/confirm`) makes it their plan.
- Every suggestion names the sessions it used (ids and dates), so the member can check it.
- The copy states what was recorded and the number proposed. It never says the member got
  stronger or fitter, or anything about the body: a few sessions cannot show that (FR-10).

Rules (the evidence is the member's latest TWO completed sessions of the same plan day, linked to
the plan version that is active now; a free workout or a session of an earlier version has no
prescription to compare with, and a new version starts the evidence again):

- `progress.two_full_sessions`: in both, the exercise has at least the planned number of sets, each
  at or above the planned reps (or seconds), and neither session was reported as hard (9 or 10 out
  of 10). Proposes +1 rep (or +5 s).
- `ease.two_hard_sessions`: in both, the member reported 9 or 10 out of 10 for the exercise.
  Proposes -1 rep (or -5 s). Wins over the rule above.

Only offered when the plan limits allow the new number and the whole change set passes the plan
validator. A declined set of suggestions is not offered again until newer sessions change the
evidence. The idempotency key of the proposal is derived from the plan version and the cited
session ids, so asking twice replays the same proposal.

Logging (FR-13): ids and counts only.
"""

import hashlib
import logging
import uuid
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.models import PlanSource, PlanStatus, TrainingPlanRecord, User, WorkoutSession
from app.repositories import progress as repo
from app.repositories import training_plans as plans_repo
from app.schemas.plan import (
    DURATION_S,
    REPS,
    DayOfWeek,
    PlanEdit,
    PlannedExercise,
)
from app.schemas.progress import (
    MAX_SUGGESTIONS,
    SESSIONS_CITED,
    AdjustmentCitation,
    AdjustmentRuleId,
    AdjustmentSuggestion,
    AdjustmentSuggestions,
    CitedSession,
    PendingAdjustments,
)
from app.schemas.session import ExerciseSummary, SessionSummary
from app.services.catalog import load_catalog
from app.services.plans import modification
from app.services.plans import service as plans

logger = logging.getLogger("fitpilot.progress")

PROGRESS_RULE: AdjustmentRuleId = "progress.two_full_sessions"
EASE_RULE: AdjustmentRuleId = "ease.two_hard_sessions"
HARD_DIFFICULTY = 9
STEP_REPS = 1
STEP_SECONDS = 5
# Sessions of the active version read to find the latest two of each plan day.
MAX_SESSIONS_SCANNED = 200
KEY_PREFIX = "adjust:"


class NoAdjustments(Exception):
    """The rules have nothing to propose from the member's recorded history right now."""


@dataclass(frozen=True)
class Candidate:
    rule_id: AdjustmentRuleId
    day_of_week: DayOfWeek
    planned: PlannedExercise
    after: PlannedExercise
    sessions: tuple[WorkoutSession, ...]  # newest first
    summary: str

    @property
    def exercise_id(self) -> str:
        return self.planned.exercise_id

    @property
    def session_ids(self) -> list[str]:
        return sorted(str(s.id) for s in self.sessions)

    @property
    def identity(self) -> str:
        return f"{self.rule_id}:{self.day_of_week}:{self.exercise_id}:{','.join(self.session_ids)}"

    @property
    def edit(self) -> PlanEdit:
        return PlanEdit(
            kind="adjust",
            day_of_week=self.day_of_week,
            exercise_id=self.exercise_id,
            reps=self.after.reps if self.planned.reps is not None else None,
            duration_s=self.after.duration_s if self.planned.duration_s is not None else None,
        )


@dataclass(frozen=True)
class Found:
    plan: TrainingPlanRecord
    candidates: tuple[Candidate, ...]

    @property
    def key(self) -> str:
        digest = hashlib.sha256(
            "\n".join([str(self.plan.id), *sorted(c.identity for c in self.candidates)]).encode()
        ).hexdigest()
        return f"{KEY_PREFIX}{digest[:40]}"


# --- the rules (pure) ---------------------------------------------------------------------------


def _met_target(planned: PlannedExercise, summary: ExerciseSummary) -> bool:
    """Every planned set was recorded at or above its target."""
    if summary.status != "completed":
        return False
    if planned.reps is not None:
        reached = [s for s in summary.sets if s.reps is not None and s.reps >= planned.reps]
    else:
        assert planned.duration_s is not None
        reached = [
            s
            for s in summary.sets
            if s.duration_s is not None and s.duration_s >= planned.duration_s
        ]
    return len(reached) >= planned.sets


def _hard(summary: ExerciseSummary) -> bool:
    return (
        summary.perceived_difficulty is not None and summary.perceived_difficulty >= HARD_DIFFICULTY
    )


def _moved(planned: PlannedExercise, direction: int) -> PlannedExercise | None:
    """`planned` with one more (+1) or one less (-1) rep or step of seconds; None at the limit."""
    if planned.reps is not None:
        reps = planned.reps + direction * STEP_REPS
        if not REPS[0] <= reps <= REPS[1]:
            return None
        return planned.model_copy(update={"reps": reps})
    assert planned.duration_s is not None
    seconds = planned.duration_s + direction * STEP_SECONDS
    if not DURATION_S[0] <= seconds <= DURATION_S[1]:
        return None
    return planned.model_copy(update={"duration_s": seconds})


def _measure(planned: PlannedExercise, *, with_unit: bool = True) -> str:
    if planned.reps is not None:
        return f"{planned.reps} reps" if with_unit else str(planned.reps)
    return f"{planned.duration_s} seconds" if with_unit else str(planned.duration_s)


def _progress_text(name: str, day: str, planned: PlannedExercise, after: PlannedExercise) -> str:
    return (
        f"You recorded all {planned.sets} planned sets of {_measure(planned)} for {name} in your "
        f"last two {day.capitalize()} workouts. Proposed: {_measure(after)} per set."
    )


def _ease_text(
    name: str,
    day: str,
    planned: PlannedExercise,
    after: PlannedExercise,
    ratings: tuple[int, int],
) -> str:
    return (
        f"You rated {name} {ratings[0]} and {ratings[1]} out of 10 in your last two "
        f"{day.capitalize()} workouts. Proposed: {_measure(after)} per set, down from "
        f"{_measure(planned, with_unit=False)}."
    )


def _evaluate(
    day: DayOfWeek,
    planned: PlannedExercise,
    sessions: tuple[WorkoutSession, ...],
    summaries: tuple[SessionSummary, ...],
    name: str,
) -> Candidate | None:
    latest: list[ExerciseSummary] = []
    for summary in summaries:
        entry = next((e for e in summary.exercises if e.exercise_id == planned.exercise_id), None)
        if entry is None or entry.status != "completed":
            return None  # not recorded in that session: the run is broken
        latest.append(entry)

    if all(_hard(e) for e in latest):
        after = _moved(planned, -1)
        if after is None:
            return None
        ratings = (latest[0].perceived_difficulty or 0, latest[1].perceived_difficulty or 0)
        text = _ease_text(name, day, planned, after, ratings)
        return Candidate(EASE_RULE, day, planned, after, sessions, text)
    if all(_met_target(planned, e) and not _hard(e) for e in latest):
        after = _moved(planned, +1)
        if after is None:
            return None
        text = _progress_text(name, day, planned, after)
        return Candidate(PROGRESS_RULE, day, planned, after, sessions, text)
    return None


# --- reading the history ------------------------------------------------------------------------


def _latest_two_by_day(
    db: Session, user_id: uuid.UUID, plan: TrainingPlanRecord
) -> dict[int, list[tuple[WorkoutSession, SessionSummary]]]:
    """Per plan day index, the latest two completed sessions of this plan version (newest first)
    with their stored summaries. Days with fewer than two are left out."""
    per_day: dict[int, list[tuple[WorkoutSession, SessionSummary]]] = {}
    for session in repo.completed_for_plan(db, user_id, plan.id, MAX_SESSIONS_SCANNED):
        if session.plan_day_index is None or session.summary is None:
            continue
        rows = per_day.setdefault(session.plan_day_index, [])
        if len(rows) >= SESSIONS_CITED:
            continue
        try:
            rows.append((session, SessionSummary.model_validate(session.summary)))
        except ValidationError:
            continue  # unreadable summary: not evidence
    return {day: rows for day, rows in per_day.items() if len(rows) == SESSIONS_CITED}


def _already_declined(
    db: Session, user_id: uuid.UUID, plan: TrainingPlanRecord
) -> set[tuple[str, str, str, tuple[str, ...]]]:
    """(rule, day, exercise, sorted session ids) of every suggestion the member declined for
    this plan version."""
    declined: set[tuple[str, str, str, tuple[str, ...]]] = set()
    for record in plans_repo.list_changes_from(db, user_id, plan.id, PlanSource.adjustment_rule):
        if record.status is not PlanStatus.declined:
            continue
        for item in record.generation_metadata.get("adjustments", []):
            declined.add(
                (
                    item["rule_id"],
                    item["day_of_week"],
                    item["exercise_id"],
                    tuple(sorted(item["session_ids"])),
                )
            )
    return declined


def find(db: Session, user: User) -> Found | None:
    """What the rules would propose for the member's active plan now, or None without a plan.
    Only changes that the plan validator accepts together are included, at most
    `MAX_SUGGESTIONS`, in plan order."""
    plan_record = plans_repo.get_active(db, user.id)
    if plan_record is None:
        return None
    plan = plans.plan_of(plan_record)
    if plan is None:
        return None
    catalogue = load_catalog()
    evidence = _latest_two_by_day(db, user.id, plan_record)
    declined = _already_declined(db, user.id, plan_record)

    chosen: list[Candidate] = []
    for index, day in enumerate(plan.days):
        rows = evidence.get(index)
        if rows is None:
            continue
        sessions = tuple(r[0] for r in rows)
        summaries = tuple(r[1] for r in rows)
        for planned in day.exercises:
            if len(chosen) >= MAX_SUGGESTIONS:
                break
            entry = catalogue.get(planned.exercise_id)
            name = entry.name if entry is not None else planned.exercise_id
            candidate = _evaluate(day.day_of_week, planned, sessions, summaries, name)
            if candidate is None:
                continue
            key = (
                candidate.rule_id,
                candidate.day_of_week,
                candidate.exercise_id,
                tuple(candidate.session_ids),
            )
            if key in declined:
                continue
            try:
                refused = modification.issues_for_edits(
                    db, user, [c.edit for c in (*chosen, candidate)], catalogue
                )
            except plans.ProfileRequired:
                return Found(plan_record, ())
            if refused:
                continue
            chosen.append(candidate)
    return Found(plan_record, tuple(chosen))


# --- what the API returns -----------------------------------------------------------------------


def _cited(session: WorkoutSession, exercise_id: str) -> CitedSession | None:
    if session.summary is None or session.completed_at is None:
        return None
    try:
        summary = SessionSummary.model_validate(session.summary)
    except ValidationError:
        return None
    entry = next((e for e in summary.exercises if e.exercise_id == exercise_id), None)
    if entry is None:
        return None
    return CitedSession(
        session_id=session.id,
        completed_at=session.completed_at,
        sets_recorded=len(entry.sets),
        total_reps=entry.total_reps,
        total_duration_s=entry.total_duration_s,
        perceived_difficulty=entry.perceived_difficulty,
    )


def _citation(candidate: Candidate) -> AdjustmentCitation:
    cited = (_cited(s, candidate.exercise_id) for s in candidate.sessions)
    return AdjustmentCitation(
        rule_id=candidate.rule_id,
        exercise_id=candidate.exercise_id,
        day_of_week=candidate.day_of_week,
        sessions=[c for c in cited if c is not None],
    )


def _suggestion(candidate: Candidate) -> AdjustmentSuggestion:
    return AdjustmentSuggestion(
        **_citation(candidate).model_dump(),
        before=candidate.planned,
        after=candidate.after,
        summary=candidate.summary,
    )


def _pending(db: Session, user_id: uuid.UUID, record: TrainingPlanRecord) -> PendingAdjustments:
    """What a stored rule-based proposal cited, looked up now: sessions the member has deleted
    since are simply no longer listed."""
    items = record.generation_metadata.get("adjustments", [])
    ids = {uuid.UUID(sid) for item in items for sid in item["session_ids"]}
    sessions = {s.id: s for s in repo.completed_by_ids(db, user_id, ids)}
    citations: list[AdjustmentCitation] = []
    for item in items:
        found = [sessions.get(uuid.UUID(sid)) for sid in item["session_ids"]]
        cited = [
            c
            for s in sorted(
                (s for s in found if s is not None),
                key=lambda s: (s.completed_at or s.started_at, str(s.id)),
                reverse=True,
            )
            if (c := _cited(s, item["exercise_id"])) is not None
        ]
        citations.append(
            AdjustmentCitation(
                rule_id=item["rule_id"],
                exercise_id=item["exercise_id"],
                day_of_week=item["day_of_week"],
                sessions=cited,
            )
        )
    return PendingAdjustments(plan_id=record.id, citations=citations)


def overview(db: Session, user: User) -> AdjustmentSuggestions:
    """GET /progress/adjustments: the suggestions now, and the rule-based proposal waiting for the
    member, if any."""
    found = find(db, user)
    pending = plans_repo.get_pending_proposal(db, user.id)
    result = AdjustmentSuggestions(
        plan_id=found.plan.id if found else None,
        suggestions=[_suggestion(c) for c in found.candidates] if found else [],
        pending=(
            _pending(db, user.id, pending)
            if pending is not None and pending.source is PlanSource.adjustment_rule
            else None
        ),
        blocked=pending is not None,
    )
    log_event(
        logger,
        "progress.adjustments_viewed",
        suggestions=len(result.suggestions),
        pending=result.pending is not None,
    )
    return result


# --- proposing ----------------------------------------------------------------------------------


def reason_for(count: int) -> str:
    return (
        f"From your last two recorded workouts for {count} exercise{'' if count == 1 else 's'}. "
        "Rule-based; the Progress page lists the sessions it used."
    )


def propose(db: Session, user: User, *, max_per_day: int) -> modification.Proposed:
    """Store the current suggestions as ONE proposal (`source=adjustment_rule`, never applied).

    Raises NoAdjustments (nothing to propose, or the member declined this evidence), and what
    `propose_modification` raises: ProposalPending, ModificationLimitReached, PlanChangeRejected.
    The same evidence replays the stored proposal (the key is derived from it).
    """
    found = find(db, user)
    if found is None or not found.candidates:
        raise NoAdjustments
    result = modification.propose_modification(
        db,
        user,
        edits=[c.edit for c in found.candidates],
        source=PlanSource.adjustment_rule,
        reason=reason_for(len(found.candidates)),
        idempotency_key=found.key,
        apply=False,
        max_per_day=max_per_day,
        metadata={
            "adjustments": [
                {
                    "rule_id": c.rule_id,
                    "day_of_week": c.day_of_week,
                    "exercise_id": c.exercise_id,
                    "session_ids": c.session_ids,
                }
                for c in found.candidates
            ]
        },
    )
    log_event(
        logger,
        "progress.adjustments_proposed",
        plan_id=str(result.plan.id),
        suggestions=len(found.candidates),
        replayed=result.replayed,
    )
    return result


__all__ = ["NoAdjustments", "find", "overview", "propose"]
