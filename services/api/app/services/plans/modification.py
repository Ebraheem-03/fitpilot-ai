"""Controlled modification of the member's plan (M4 S5, FR-02, FR-10).

One entry point for everything that changes a plan after it was generated:

    propose_modification(db, user, edits=[...], source=..., reason=..., idempotency_key=...)

- The member's own edits (`source=member_modification`, from `POST /training-plans/modifications`),
- rule-based adjustments from recorded history (M4 S6, `adjustment_rule`), and
- the coaching assistant's plan-change tool (M4 S8, `assistant`)

all go through it, and so are validated identically. A change is a NEW plan version (a copy of the
active plan with the edits applied); the old version is never edited, so history is kept.

Proposed versus confirmed:
- `apply=False` stores the version as `proposed`: visible to the member with its source and reason,
  but not their plan. `confirm_proposal` (the member's explicit act) makes it `active` and
  supersedes the plan it was based on; `decline_proposal` closes it. At most one proposal is
  pending per member (409 `ProposalPending` otherwise). A proposal whose base plan is replaced
  first (regeneration) becomes `expired`.
- `apply=True` is only for the member's own edit and for their assigned trainer's change
  (`source=trainer`, ADR-0016 §4; the caller checks the assignment with
  `services/gym_operations/access.require_trainer_access` and writes the audit event): it saves the
  version as `active` at once. Rules and the assistant can only propose (ValueError), so nothing
  but the member or a human trainer ever changes the plan they follow, and the assistant can't
  claim a change happened that the member hasn't confirmed.

Validation is the generated plans' validator (`validation.validate_plan`: catalogue, equipment,
session length, medical wording) plus what an edit needs (target exists, prescription kind, no
repeat on a day, changes something). The result is judged on what the change INTRODUCES: a problem
the plan already had (equipment the member gave up since) does not block an unrelated edit.
Invalid changes raise `PlanChangeRejected` with the issues; nothing is fixed silently and nothing is
saved. At confirmation the proposal is validated again against the member's profile as it is then.

Concurrency: every step first takes `repo.lock_member`, so proposals, confirmations and
generations of one member run one after another.

Logging (FR-13): ids, version, source, status, counts, issue codes. Never reasons, progression
text, plan text or idempotency keys.
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.models import PlanSource, PlanStatus, TrainingPlanRecord, User
from app.repositories import profiles
from app.repositories import training_plans as repo
from app.schemas.exercise import ExerciseContract
from app.schemas.plan import (
    PlanChangeRecord,
    PlanEdit,
    PlannedExercise,
    PlanValidationIssue,
    TrainingDay,
    TrainingPlan,
)
from app.services.catalog import load_catalog
from app.services.llm import ValidationIssue
from app.services.plans import service as plans
from app.services.plans.inputs import PlanInputs
from app.services.plans.service import PlanNotFound, ProfileRequired
from app.services.plans.validation import medical_term_in, validate_plan

__all__ = [
    "Decided",
    "IdempotencyKeyReused",
    "ModificationError",
    "ModificationLimitReached",
    "PlanChangeRejected",
    "PlanNotFound",
    "ProfileRequired",
    "ProposalNotPending",
    "ProposalPending",
    "Proposed",
    "confirm_proposal",
    "decline_proposal",
    "issues_for_edits",
    "issues_introduced",
    "propose_modification",
]

logger = logging.getLogger("fitpilot.plans")

# Sources whose change may be applied at once (`apply=True`); everyone else only proposes.
APPLYING_SOURCES = frozenset({PlanSource.member_modification, PlanSource.trainer})

PROMPT_VERSION = "modification-v1"  # the "who made it" columns for versions no model produced
NO_PROVIDER = "none"
MODIFICATION_WINDOW = timedelta(hours=24)
# Stored in generation_metadata: what the request asked for, so a reused key can be told apart.
REQUEST_HASH_KEY = "request_hash"

# A swapped-in exercise needs a measure when the one it replaces had the other kind.
DEFAULT_REPS = 10
DEFAULT_DURATION_S = 30
DEFAULT_PROGRESSION = {
    "reps": "Add a rep or two each week once every set feels controlled.",
    "duration": "Add five seconds each week once every set feels controlled.",
}


class ModificationError(Exception):
    """Base of the ways a change can be refused (the router maps each to a 4xx)."""


class PlanChangeRejected(ModificationError):
    """The change would produce a plan that fails validation. Nothing was saved."""

    def __init__(self, issues: Sequence[ValidationIssue]) -> None:
        super().__init__("plan change rejected")
        self.issues = [PlanValidationIssue(code=i.code, message=i.message) for i in issues]


class ProposalPending(ModificationError):
    """The member already has a proposal waiting for their decision."""

    def __init__(self, plan_id: uuid.UUID) -> None:
        super().__init__("a proposal is already pending")
        self.plan_id = plan_id


class ProposalNotPending(ModificationError):
    """The version is not (or no longer) a pending proposal; `status` says what it is."""

    def __init__(self, status: str) -> None:
        super().__init__(f"not a pending proposal: {status}")
        self.status = status


class IdempotencyKeyReused(ModificationError):
    """The key was used for a different kind of version (a generated plan, another source)."""


class ModificationLimitReached(ModificationError):
    def __init__(self, retry_after_s: int) -> None:
        super().__init__("plan modification limit reached")
        self.retry_after_s = retry_after_s


@dataclass(frozen=True)
class Proposed:
    """The saved version: `proposed` (waiting for the member) or, for the member's own applied
    edit, `active`. `replayed`: the idempotency key had been used; nothing new was saved."""

    plan: TrainingPlanRecord
    replayed: bool


@dataclass(frozen=True)
class Decided:
    """The version after the member's decision. `replayed`: it had been decided the same way."""

    plan: TrainingPlanRecord
    replayed: bool


# --- applying edits (pure) ----------------------------------------------------------------------


def _issue(code: str, message: str) -> ValidationIssue:
    return ValidationIssue(code, message)


def _edited(
    old: PlannedExercise,
    edit: PlanEdit,
    catalogue: Mapping[str, ExerciseContract],
    day: str,
) -> tuple[PlannedExercise | None, list[ValidationIssue]]:
    """`old` with one edit applied, or the reasons it can't be."""
    if edit.kind == "adjust":
        kind = "reps" if old.reps is not None else "duration"
        exercise_id = old.exercise_id
    else:
        assert edit.new_exercise_id is not None  # PlanEdit guarantees it
        exercise_id = edit.new_exercise_id
        entry = catalogue.get(exercise_id)
        if entry is None:
            return None, [
                _issue("catalogue", f"{day}: {exercise_id} is not in the approved catalogue")
            ]
        kind = entry.prescription

    issues: list[ValidationIssue] = []
    if kind == "reps" and edit.duration_s is not None:
        issues.append(
            _issue("prescription", f"{day}: {exercise_id} is reps-based: set reps, not duration_s")
        )
    if kind == "duration" and edit.reps is not None:
        issues.append(
            _issue(
                "prescription", f"{day}: {exercise_id} is duration-based: set duration_s, not reps"
            )
        )
    if issues:
        return None, issues

    if kind == "reps":
        reps = edit.reps or (old.reps if old.reps is not None else DEFAULT_REPS)
        duration = None
    else:
        reps = None
        duration = edit.duration_s or (
            old.duration_s if old.duration_s is not None else DEFAULT_DURATION_S
        )
    progression = old.progression
    if edit.kind == "swap":
        progression = edit.progression or DEFAULT_PROGRESSION[kind]
    return (
        PlannedExercise(
            exercise_id=exercise_id,
            sets=edit.sets or old.sets,
            reps=reps,
            duration_s=duration,
            rest_s=edit.rest_s or old.rest_s,
            progression=progression,
        ),
        [],
    )


def apply_edits(
    plan: TrainingPlan, edits: Sequence[PlanEdit], catalogue: Mapping[str, ExerciseContract]
) -> tuple[TrainingPlan | None, list[ValidationIssue]]:
    """The plan with the edits applied in order (later edits see the earlier ones), or the issues
    that stop them. Catalogue, equipment, session length and wording are the validator's job."""
    days = {d.day_of_week: list(d.exercises) for d in plan.days}
    issues: list[ValidationIssue] = []
    for edit in edits:
        day = edit.day_of_week
        exercises = days.get(day, [])
        index = next(
            (i for i, e in enumerate(exercises) if e.exercise_id == edit.exercise_id), None
        )
        if index is None:
            issues.append(
                _issue("edit_target", f"{day}: {edit.exercise_id} is not in the plan on that day")
            )
            continue
        old = exercises[index]
        new, found = _edited(old, edit, catalogue, day)
        issues.extend(found)
        if new is None:
            continue
        others = [e.exercise_id for i, e in enumerate(exercises) if i != index]
        if new.exercise_id in others:
            issues.append(
                _issue("duplicate_exercise", f"{day}: an exercise appears more than once")
            )
            continue
        if new == old:
            issues.append(
                _issue("no_change", f"{day}: the change to {old.exercise_id} leaves it as it is")
            )
            continue
        exercises[index] = new
    if issues:
        return None, issues
    return (
        TrainingPlan(
            days=[
                TrainingDay(day_of_week=d.day_of_week, focus=d.focus, exercises=days[d.day_of_week])
                for d in plan.days
            ],
            rationale=plan.rationale,
        ),
        [],
    )


def compute_changes(before: TrainingPlan, after: TrainingPlan) -> list[PlanChangeRecord]:
    """Which exercises differ between two versions of a plan with the same days and positions."""
    changes: list[PlanChangeRecord] = []
    for old_day, new_day in zip(before.days, after.days, strict=True):
        for old, new in zip(old_day.exercises, new_day.exercises, strict=True):
            if old != new:
                changes.append(
                    PlanChangeRecord(
                        kind="swap" if old.exercise_id != new.exercise_id else "adjust",
                        day_of_week=old_day.day_of_week,
                        before=old,
                        after=new,
                    )
                )
    return changes


def _introduced_issues(
    db: Session,
    user_id: uuid.UUID,
    before: TrainingPlan,
    after: TrainingPlan,
    catalogue: Mapping[str, ExerciseContract],
) -> list[ValidationIssue]:
    """What `after` gets wrong that `before` did not, judged against the member's profile now."""
    profile = profiles.get(db, user_id)
    if profile is None:
        raise ProfileRequired
    return issues_introduced(before, after, PlanInputs.from_profile(profile), catalogue)


def issues_introduced(
    before: TrainingPlan,
    after: TrainingPlan,
    inputs: PlanInputs,
    catalogue: Mapping[str, ExerciseContract],
) -> list[ValidationIssue]:
    """What `after` gets wrong that `before` did not, for a member with these inputs. Pure: the
    coaching assistant checks its proposed edits with it before asking for them (M4 S8)."""
    # The plan's own schedule stands: a profile edit since generation must not block every change.
    inputs = replace(inputs, days_per_week=len(before.days))
    known = {(i.code, i.message) for i in validate_plan(before, inputs, catalogue)}
    return [i for i in validate_plan(after, inputs, catalogue) if (i.code, i.message) not in known]


def issues_for_edits(
    db: Session,
    user: User,
    edits: Sequence[PlanEdit],
    catalogue: Mapping[str, ExerciseContract] | None = None,
) -> list[ValidationIssue]:
    """What `propose_modification` would refuse `edits` for, without saving anything: the issues
    of applying them to the member's active plan (empty: they would be accepted, barring a
    pending proposal or the daily limit). Lets a rule offer only changes that can be accepted.

    Raises PlanNotFound (no active plan), ProfileRequired.
    """
    base = repo.get_active(db, user.id)
    if base is None:
        raise PlanNotFound
    current = plans.plan_of(base)
    assert current is not None  # an active plan always parses
    catalogue = catalogue or load_catalog()
    changed, found = apply_edits(current, edits, catalogue)
    if changed is None:
        return found
    return found + _introduced_issues(db, user.id, current, changed, catalogue)


# --- propose ------------------------------------------------------------------------------------


def propose_modification(
    db: Session,
    user: User,
    *,
    edits: Sequence[PlanEdit],
    source: PlanSource,
    reason: str | None,
    idempotency_key: str,
    apply: bool = False,
    catalogue: Mapping[str, ExerciseContract] | None = None,
    max_per_day: int = 30,
    metadata: Mapping[str, Any] | None = None,
    on_saved: Callable[[TrainingPlanRecord, uuid.UUID | None], None] | None = None,
) -> Proposed:
    """Validate `edits` against the member's ACTIVE plan and save the result as a new version.

    Returns the saved version: `proposed` (the default; not active until `confirm_proposal`) or,
    with `apply=True`, `active` straight away. `source` must not be `generated`; `apply=True` is
    only for `member_modification` (the member's own request) and `trainer` (ADR-0016 §4). A
    change from anyone but the member (rule, assistant, trainer) needs a non-empty `reason` (shown
    to the member).

    The same `idempotency_key` replays the stored version (`replayed=True`), whatever happened to
    it since; a key that made another kind of version raises `IdempotencyKeyReused`.

    `metadata` is stored with the version (`generation_metadata`) for whoever made it to say what
    it was based on, e.g. the sessions a rule cited (FR-10). Ids and counts only, never text.

    `on_saved(record, expired_proposal_id)` runs in the same transaction, after the version is
    saved and before the commit (the trainer endpoint writes its audit event there); it is not
    called for a replay.

    A trainer's change (`source=trainer`) wins over a pending proposal from the member, a rule or
    the assistant: that proposal was based on the plan the trainer is replacing, so it becomes
    `expired` (like a regeneration does) and its id is passed to `on_saved`. Every other source
    gets ProposalPending.

    `max_per_day` is counted per source class: the trainer's changes to this member on their own,
    everything else (member, rules, assistant) together. So a trainer's change neither uses up the
    member's allowance nor is blocked by it.

    Raises PlanNotFound (no active plan), ProfileRequired, ProposalPending, ModificationLimitReached
    (only for new versions), PlanChangeRejected (issues; nothing saved).
    """
    if source is PlanSource.generated:
        raise ValueError("a plan change can't have the source 'generated'")
    if apply and source not in APPLYING_SOURCES:
        raise ValueError(
            "only the member or their trainer can apply a change; rules and the assistant propose"
        )
    reason = (reason or "").strip() or None
    if source is not PlanSource.member_modification and reason is None:
        raise ValueError("a change from a rule, the assistant or a trainer needs a reason")

    user_id = user.id
    fingerprint = request_hash(edits, reason, apply)
    replay = _replay(db, user_id, idempotency_key, source, fingerprint)
    if replay is not None:
        return replay
    repo.lock_member(db, user_id)
    # a twin finished while we waited
    replay = _replay(db, user_id, idempotency_key, source, fingerprint)
    if replay is not None:
        return replay

    try:
        record, expired = _propose(
            db,
            user_id,
            edits,
            source,
            reason,
            idempotency_key,
            apply,
            catalogue,
            max_per_day,
            {**(metadata or {}), REQUEST_HASH_KEY: fingerprint},
        )
        if on_saved is not None:
            on_saved(record, expired)
    except BaseException:
        db.rollback()  # also releases the member lock
        raise
    db.commit()
    log_event(
        logger,
        "plan.modification_proposed",
        plan_id=str(record.id),
        version=record.version,
        status=record.status.value,
        source=record.source.value,
        edits=len(edits),
        changes=len(record.changes),
    )
    return Proposed(record, replayed=False)


def request_hash(edits: Sequence[PlanEdit], reason: str | None, apply: bool) -> str:
    """A stable fingerprint of what a request asks for: the edits in order (unset fields left
    out, so an explicit null equals an omitted field), the trimmed reason and the apply flag."""
    canonical = json.dumps(
        {
            "v": 1,
            "edits": [e.model_dump(mode="json", exclude_none=True) for e in edits],
            "reason": (reason or "").strip() or None,
            "apply": apply,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _replay(
    db: Session, user_id: uuid.UUID, key: str, source: PlanSource, fingerprint: str
) -> Proposed | None:
    existing = repo.get_by_idempotency_key(db, user_id, key)
    if existing is None:
        return None
    db.commit()  # release the member lock, if we hold it
    # A version saved before the fingerprint existed has none: it replays on the source alone.
    stored = existing.generation_metadata.get(REQUEST_HASH_KEY)
    if existing.source is not source or (stored is not None and stored != fingerprint):
        log_event(logger, "plan.modification_rejected", logging.WARNING, reason="key_reused")
        raise IdempotencyKeyReused
    log_event(
        logger, "plan.modification_replayed", plan_id=str(existing.id), version=existing.version
    )
    return Proposed(existing, replayed=True)


def _propose(
    db: Session,
    user_id: uuid.UUID,
    edits: Sequence[PlanEdit],
    source: PlanSource,
    reason: str | None,
    key: str,
    apply: bool,
    catalogue: Mapping[str, ExerciseContract] | None,
    max_per_day: int,
    metadata: Mapping[str, Any],
) -> tuple[TrainingPlanRecord, uuid.UUID | None]:
    """The saved version and the id of the pending proposal a trainer's change expired."""
    base = repo.get_active(db, user_id)
    if base is None:
        raise PlanNotFound
    current = plans.plan_of(base)
    assert current is not None  # an active plan always parses
    pending = repo.get_pending_proposal(db, user_id)
    if pending is not None and source is not PlanSource.trainer:
        log_event(logger, "plan.modification_rejected", logging.WARNING, reason="proposal_pending")
        raise ProposalPending(pending.id)
    # counted per source class: a trainer's change neither uses up nor is blocked by the member's
    # own daily allowance; the trainer has the same number for each member (M5 review)
    created, now = repo.recent_modification_times(
        db, user_id, MODIFICATION_WINDOW, by_trainer=source is PlanSource.trainer
    )
    retry = plans.retry_after_s(created, now, max_per_day)
    if retry is not None:
        log_event(logger, "plan.modification_rejected", logging.WARNING, reason="daily_limit")
        raise ModificationLimitReached(retry)

    catalogue = catalogue or load_catalog()
    issues: list[ValidationIssue] = []
    if reason is not None:
        term = medical_term_in(reason)
        if term is not None:
            issues.append(
                _issue(
                    "medical_claim",
                    f"reason: contains the medical term '{term}'. Describe training only",
                )
            )
    changed, found = apply_edits(current, edits, catalogue)
    issues.extend(found)
    if changed is not None:
        issues.extend(_introduced_issues(db, user_id, current, changed, catalogue))
    if issues or changed is None:
        _rejected(issues, source, len(edits))
    assert changed is not None

    expired = None
    if pending is not None:
        # only a trainer gets here: their change replaces the plan the proposal was based on
        repo.expire_proposals(db, user_id)
        expired = pending.id
    if apply:
        repo.supersede_active(db, user_id)
    record = repo.add(
        db,
        user_id=user_id,
        exercises=plans.exercise_rows(changed),
        version=repo.next_version(db, user_id),
        status=PlanStatus.active if apply else PlanStatus.proposed,
        source=source,
        reason=reason,
        parent_plan_id=base.id,
        changes=[c.model_dump(mode="json") for c in compute_changes(current, changed)],
        decided_at=datetime.now(UTC) if apply else None,
        idempotency_key=key,
        prompt_version=PROMPT_VERSION,
        provider=NO_PROVIDER,
        model=NO_PROVIDER,
        rationale=base.rationale,
        day_focus=dict(base.day_focus),
        generation_metadata={**metadata, "parent_version": base.version},
        validation_issues=[],
    )
    return record, expired


def _rejected(issues: Sequence[ValidationIssue], source: PlanSource, edits: int) -> None:
    log_event(
        logger,
        "plan.modification_rejected",
        logging.WARNING,
        reason="invalid",
        source=source.value,
        edits=edits,
        issue_codes=sorted({i.code for i in issues}),
    )
    raise PlanChangeRejected(issues)


# --- confirm / decline --------------------------------------------------------------------------


def _own_locked(
    db: Session, user_id: uuid.UUID, plan_id: uuid.UUID, action: str
) -> TrainingPlanRecord:
    repo.lock_member(db, user_id)
    record = repo.get_owned(db, user_id, plan_id)
    if record is None:
        db.rollback()
        log_event(logger, "plan.not_found", logging.WARNING, plan_id=str(plan_id), action=action)
        raise PlanNotFound
    return record


def _was_confirmed(record: TrainingPlanRecord) -> bool:
    return (
        record.source is not PlanSource.generated
        and record.decided_at is not None
        and record.status in (PlanStatus.active, PlanStatus.superseded)
    )


def confirm_proposal(
    db: Session,
    user: User,
    plan_id: uuid.UUID,
    catalogue: Mapping[str, ExerciseContract] | None = None,
) -> Decided:
    """The member accepts a pending proposal: it becomes their active plan and the plan it was
    based on is superseded. Validated again against the profile as it is now (422 issues; the
    proposal stays pending, so the member can decline it). A repeat confirmation replays.

    Raises PlanNotFound (also for another member's plan), ProposalNotPending (declined, expired,
    or not a proposal), PlanChangeRejected.
    """
    user_id = user.id
    record = _own_locked(db, user_id, plan_id, "confirm")
    if _was_confirmed(record):
        db.commit()
        return Decided(record, replayed=True)
    if record.status is not PlanStatus.proposed:
        status = record.status.value
        db.rollback()
        raise ProposalNotPending(status)

    base = repo.get_active(db, user_id)
    parent = repo.get_owned(db, user_id, record.parent_plan_id) if record.parent_plan_id else None
    if base is None or parent is None or base.id != parent.id:
        # defensive: replacing the active plan expires proposals, so this should not happen
        record.status = PlanStatus.expired
        db.commit()
        raise ProposalNotPending(PlanStatus.expired.value)
    before, after = plans.plan_of(parent), plans.plan_of(record)
    assert before is not None and after is not None
    try:
        found = _introduced_issues(db, user_id, before, after, catalogue or load_catalog())
        if found:
            _rejected(found, record.source, len(record.changes))
        repo.supersede_active(db, user_id)
        record.status = PlanStatus.active
        record.decided_at = datetime.now(UTC)
        db.flush()
    except BaseException:
        db.rollback()
        raise
    db.commit()
    log_event(
        logger,
        "plan.modification_confirmed",
        plan_id=str(record.id),
        version=record.version,
        source=record.source.value,
    )
    return Decided(record, replayed=False)


def decline_proposal(db: Session, user: User, plan_id: uuid.UUID) -> Decided:
    """The member rejects a pending proposal; the plan stays as it is. A repeat replays."""
    record = _own_locked(db, user.id, plan_id, "decline")
    if record.status is PlanStatus.declined:
        db.commit()
        return Decided(record, replayed=True)
    if record.status is not PlanStatus.proposed:
        status = record.status.value
        db.rollback()
        raise ProposalNotPending(status)
    record.status = PlanStatus.declined
    record.decided_at = datetime.now(UTC)
    db.commit()
    log_event(
        logger,
        "plan.modification_declined",
        plan_id=str(record.id),
        version=record.version,
        source=record.source.value,
    )
    return Decided(record, replayed=False)
