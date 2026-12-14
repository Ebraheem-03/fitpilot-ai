"""Escalations: requests for a human review of a member's training (M5 S4, FR-06, FR-11, ADR-0016
§5).

Three sources, one table:
- `plan_needs_review` (the system): a generated plan for a member who shares their training with a
  gym (active membership with sharing consent) was rejected by the validator and saved as
  `needs_review`. `raise_for_needs_review` adds one escalation per such gym, in the SAME
  transaction as the plan, with the first issue code as `reason_code` and the plan id. No gym, no
  escalation.
- `member_request` ("ask my trainer"): needs an active, consenting membership with an assigned
  trainer whose own membership is active (else `NoTrainer`). One unresolved request per member and
  gym (partial unique index, migration 0011): asking again returns the open one.
- `trainer`: the assigned trainer raises one for their member.

Only the member's CURRENT assigned trainer sees and handles them (`access.trainer_members`): when
the assignment changes the new trainer gets the open ones and the old trainer loses them. Leaving
the gym deletes the membership and, by cascade, its escalations and their notes.

Privacy: notes are never logged or audited. Reason codes are not logged either (a member asking
about pain is a health signal, CLAUDE.md "Log privacy"): the linked `escalation.created` record is
the same for every reason, and a pain request is counted only in `privacy_counters`. Audit metadata
has ids, the source and resolution codes and whether there was a note; it leaves the reason code
out because gym admins read the trail.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import log_event, privacy_counters
from app.models import (
    Escalation,
    EscalationSource,
    EscalationStatus,
    TrainingPlanRecord,
    User,
    UserRole,
    UserStatus,
)
from app.repositories import escalations as repo
from app.repositories import gym_operations as gym_repo
from app.services.gym_operations import access, audit
from app.services.gym_operations.access import ScopeNotFound

logger = logging.getLogger("fitpilot.escalations")

SAFETY_REASON = "pain_or_discomfort"
# the counter a pain request increments instead of any per-event record
PAIN_COUNTER = "escalation.pain_or_discomfort"
MEMBER_LIST_LIMIT = 50
QUEUE_LIMIT = 200
TARGET = "escalation"


class NoTrainer(Exception):
    """The member has no assigned trainer who can see them (in the gym they named)."""


class EscalationClosed(Exception):
    """The escalation is resolved (or was resolved differently); `status` says what it is."""

    def __init__(self, status: str) -> None:
        super().__init__(f"escalation is {status}")
        self.status = status


@dataclass(frozen=True)
class Outcome:
    escalation: Escalation
    # False: nothing changed, the stored escalation is returned (idempotent repeat)
    changed: bool


def safety_notice(escalation: Escalation) -> bool:
    return escalation.reason_code == SAFETY_REASON


def _created(db: Session, escalation: Escalation, actor: User | None) -> None:
    audit.record(
        db,
        actor,
        "escalation.created",
        TARGET,
        escalation.id,
        escalation.gym_id,
        {
            "member_id": escalation.member_id,
            "source": escalation.source,
            "plan_id": escalation.plan_id,
            "has_note": escalation.note is not None,
        },
    )


def _log_created(escalation: Escalation) -> None:
    # identical for every reason: the reason code is never in a linked record
    log_event(
        logger,
        "escalation.created",
        escalation_id=str(escalation.id),
        source=escalation.source.value,
    )
    if escalation.reason_code == SAFETY_REASON:
        privacy_counters.increment(PAIN_COUNTER)


# --- the system: a gym member's plan needs review -----------------------------------------------


def raise_for_needs_review(db: Session, plan: TrainingPlanRecord) -> list[Escalation]:
    """Add one `plan_needs_review` escalation per gym the member shares their training with, in the
    caller's transaction (flushed, never committed). None when they share it with no gym."""
    codes = [i["code"] for i in plan.validation_issues if i.get("code")]
    reason = codes[0] if codes else "generation_failed"
    out: list[Escalation] = []
    for gym_id in repo.consenting_gym_ids(db, plan.user_id):
        escalation = gym_repo.add_escalation(
            db,
            gym_id=gym_id,
            member_id=plan.user_id,
            source=EscalationSource.plan_needs_review,
            reason_code=reason,
            plan_id=plan.id,
        )
        _created(db, escalation, None)
        out.append(escalation)
    return out


# --- members ------------------------------------------------------------------------------------


def ask_trainer(
    db: Session,
    member: User,
    *,
    reason_code: str,
    note: str | None,
    gym_id: uuid.UUID | None = None,
) -> Outcome:
    """The member asks their assigned trainer for a review. Returns the open request instead when
    one exists in that gym (`changed=False`). Raises NoTrainer."""
    gyms = repo.gyms_with_reachable_trainer(db, member.id) if _active(member) else []
    if gym_id is not None:
        gyms = [g for g in gyms if g == gym_id]
    if not gyms:
        db.rollback()
        log_event(logger, "escalation.rejected", logging.WARNING, reason="no_trainer")
        raise NoTrainer
    chosen = gyms[0]

    existing = gym_repo.unresolved_member_request(db, chosen, member.id)
    if existing is not None:
        db.commit()
        log_event(logger, "escalation.replayed", escalation_id=str(existing.id))
        return Outcome(existing, changed=False)
    try:
        with db.begin_nested():
            escalation = gym_repo.add_escalation(
                db,
                gym_id=chosen,
                member_id=member.id,
                source=EscalationSource.member_request,
                reason_code=reason_code,
                note=note,
            )
    except IntegrityError:
        # a twin request won the partial unique index; it is the answer
        twin = gym_repo.unresolved_member_request(db, chosen, member.id)
        if twin is None:
            raise
        db.commit()
        log_event(logger, "escalation.replayed", escalation_id=str(twin.id))
        return Outcome(twin, changed=False)
    _created(db, escalation, member)
    db.commit()
    _log_created(escalation)
    return Outcome(escalation, changed=True)


def list_mine(db: Session, member: User) -> Sequence[Escalation]:
    return repo.list_for_member(db, member.id, MEMBER_LIST_LIMIT)


# --- trainers -----------------------------------------------------------------------------------


def _active(user: User) -> bool:
    return user.status is UserStatus.active


def require_trainer(user: User) -> None:
    """Trainer endpoints answer 404 to anyone who isn't an active trainer."""
    if user.role is not UserRole.trainer or not _active(user):
        raise ScopeNotFound


def _scopes(db: Session, trainer: User) -> set[tuple[uuid.UUID, uuid.UUID]]:
    require_trainer(trainer)
    return {(s.gym_id, s.member_id) for s in access.trainer_members(db, trainer)}


def queue(db: Session, trainer: User, status: EscalationStatus | None) -> Sequence[Escalation]:
    """Escalations of the trainer's currently assigned members, newest first, at most
    QUEUE_LIMIT: open and acknowledged by default, one status when asked (resolved only then)."""
    return repo.list_for_members(db, _scopes(db, trainer), status, QUEUE_LIMIT)


def _owned_locked(db: Session, trainer: User, escalation_id: uuid.UUID) -> Escalation:
    escalation = repo.get_in_scopes(db, escalation_id, _scopes(db, trainer), for_update=True)
    if escalation is None:
        db.rollback()
        raise ScopeNotFound
    return escalation


def acknowledge(db: Session, trainer: User, escalation_id: uuid.UUID) -> Outcome:
    """open -> acknowledged. A repeat is a no-op; a resolved one raises EscalationClosed."""
    escalation = _owned_locked(db, trainer, escalation_id)
    if escalation.status is EscalationStatus.acknowledged:
        db.commit()
        return Outcome(escalation, changed=False)
    if escalation.status is EscalationStatus.resolved:
        db.rollback()
        raise EscalationClosed(EscalationStatus.resolved.value)
    repo.acknowledge(db, escalation)
    audit.record(
        db,
        trainer,
        "escalation.acknowledged",
        TARGET,
        escalation.id,
        escalation.gym_id,
        {"member_id": escalation.member_id},
    )
    db.commit()
    log_event(logger, "escalation.acknowledged", escalation_id=str(escalation.id))
    return Outcome(escalation, changed=True)


def resolve(
    db: Session,
    trainer: User,
    escalation_id: uuid.UUID,
    *,
    resolution_code: str,
    note: str | None,
) -> Outcome:
    """open or acknowledged -> resolved. Repeating the same resolution is a no-op; a different one
    on a resolved escalation raises EscalationClosed."""
    escalation = _owned_locked(db, trainer, escalation_id)
    if escalation.status is EscalationStatus.resolved:
        if (escalation.resolution_code, escalation.resolution_note) != (resolution_code, note):
            db.rollback()
            raise EscalationClosed(EscalationStatus.resolved.value)
        db.commit()
        return Outcome(escalation, changed=False)
    repo.resolve(
        db,
        escalation,
        resolution_code=resolution_code,
        resolution_note=note,
        resolved_by=trainer.id,
        at=datetime.now(UTC),
    )
    audit.record(
        db,
        trainer,
        "escalation.resolved",
        TARGET,
        escalation.id,
        escalation.gym_id,
        {
            "member_id": escalation.member_id,
            "resolution_code": resolution_code,
            "has_note": note is not None,
        },
    )
    db.commit()
    log_event(logger, "escalation.resolved", escalation_id=str(escalation.id))
    return Outcome(escalation, changed=True)


def raise_for_member(
    db: Session, trainer: User, member_id: uuid.UUID, *, reason_code: str, note: str | None
) -> Escalation:
    """The assigned trainer raises an escalation for their member (`source=trainer`)."""
    require_trainer(trainer)
    scope = access.require_trainer_access(db, trainer, member_id)
    escalation = gym_repo.add_escalation(
        db,
        gym_id=scope.gym_id,
        member_id=member_id,
        source=EscalationSource.trainer,
        reason_code=reason_code,
        note=note,
    )
    _created(db, escalation, trainer)
    db.commit()
    _log_created(escalation)
    return escalation
