"""What a trainer sees of and does with their assigned members (M5 S3, FR-11, FR-10, FR-02;
ADR-0016 §3-§4).

Everything goes through `access.py`: the member list is `access.trainer_members`, a member is
reached only through `access.require_trainer_access`, and anything else is `ScopeNotFound` (404).

A trainer sees training data only: plan versions (source and reason), completed workout summaries
(without the member's free-text session and set notes: those are the member's own) and the
progress view. Never nutrition preferences, allergies, meal plans, chats, consent records
or the profile's constraints; the response models have no field for them.

A trainer's plan change is `propose_modification(source=trainer, apply=True)`: validated like any
change and saved as the new active version with the trainer's reason (the member's plan resource
shows `source: trainer` and the reason). A pending proposal from the member, a rule or the
assistant expires: it was based on the plan the trainer just replaced. The audit event
`plan.modified_by_trainer` is written in the same transaction with plan ids and the edit count
only, never the reason.
"""

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.models import PlanSource, PlanStatus, TrainingPlanRecord, User
from app.repositories import escalations as escalation_repo
from app.repositories import trainer as repo
from app.repositories import training_plans as plans_repo
from app.schemas.gym import (
    PLAN_VERSIONS,
    RECENT_SESSIONS,
    SESSION_WINDOW_DAYS,
    PlanVersionSummary,
    TrainerMemberDetail,
    TrainerMemberSummary,
    TrainerPlanStatus,
    TrainerSessionSummary,
)
from app.schemas.plan import PlanEdit
from app.schemas.progress import DEFAULT_WEEKS
from app.schemas.session import SessionSummary
from app.services.gym_operations import access, audit
from app.services.gym_operations.access import MemberScope, ScopeNotFound
from app.services.gym_operations.escalations import require_trainer
from app.services.plans import modification
from app.services.plans import service as plans
from app.services.progress import summary as progress

logger = logging.getLogger("fitpilot.trainer")


def _plan_status(state: repo.PlanState | None) -> TrainerPlanStatus:
    if state is None:
        return "none"
    review = state.newest_generated_status is PlanStatus.needs_review and (
        state.active_version is None or (state.newest_generated_version or 0) > state.active_version
    )
    if review:
        return "needs_review"
    return "active" if state.active_version is not None else "none"


def _summaries(
    db: Session, scopes: Sequence[MemberScope], now: datetime
) -> list[TrainerMemberSummary]:
    ids = [s.member_id for s in scopes]
    stats = repo.session_stats(db, ids, now - timedelta(days=SESSION_WINDOW_DAYS))
    states = repo.plan_states(db, ids)
    open_counts = escalation_repo.unresolved_counts(db, [(s.gym_id, s.member_id) for s in scopes])
    out = []
    for scope in scopes:
        stat = stats.get(scope.member_id)
        out.append(
            TrainerMemberSummary(
                member_id=scope.member_id,
                gym_id=scope.gym_id,
                display_name=scope.display_name,
                # access only ever grants active memberships
                membership_status="active",
                assigned_at=scope.assigned_at,
                last_completed_at=stat.last_completed_at if stat else None,
                sessions_last_30_days=stat.completed_since if stat else 0,
                open_escalations=open_counts.get((scope.gym_id, scope.member_id), 0),
                plan_status=_plan_status(states.get(scope.member_id)),
            )
        )
    return out


def list_members(db: Session, trainer: User) -> list[TrainerMemberSummary]:
    """The trainer's assigned members (oldest assignment first). 404 for a non-trainer."""
    require_trainer(trainer)
    scopes = access.trainer_members(db, trainer)
    result = _summaries(db, scopes, datetime.now(UTC))
    log_event(logger, "trainer.members_listed", members=len(result))
    return result


def _member(db: Session, trainer: User, member_id: uuid.UUID) -> tuple[MemberScope, User]:
    require_trainer(trainer)
    scope = access.require_trainer_access(db, trainer, member_id)
    member = db.get(User, member_id)
    if member is None:  # pragma: no cover - the membership's FK makes this impossible
        raise ScopeNotFound
    return scope, member


def _version(record: TrainingPlanRecord) -> PlanVersionSummary:
    return PlanVersionSummary(
        id=record.id,
        version=record.version,
        source=record.source.value,
        reason=record.reason,
        created_at=record.created_at,
        status=record.status.value,
    )


def member_detail(db: Session, trainer: User, member_id: uuid.UUID) -> TrainerMemberDetail:
    scope, member = _member(db, trainer, member_id)
    active = plans_repo.get_active(db, member.id)
    sessions = repo.recent_completed(db, member.id, RECENT_SESSIONS)
    detail = TrainerMemberDetail(
        member=_summaries(db, [scope], datetime.now(UTC))[0],
        current_plan=plans.to_out(active) if active is not None else None,
        plan_versions=[_version(r) for r in plans_repo.list_owned(db, member.id, PLAN_VERSIONS)],
        recent_sessions=[
            TrainerSessionSummary.of(SessionSummary.model_validate(s.summary))
            for s in sessions
            if s.summary is not None
        ],
        progress=progress.build_progress(db, member, DEFAULT_WEEKS),
    )
    log_event(logger, "trainer.member_viewed", member_id=str(member.id), gym_id=str(scope.gym_id))
    return detail


def change_plan(
    db: Session,
    trainer: User,
    member_id: uuid.UUID,
    *,
    edits: Sequence[PlanEdit],
    reason: str,
    idempotency_key: str,
    max_per_day: int,
) -> modification.Proposed:
    """Apply the trainer's edits to the member's active plan as a new active version.

    Raises ScopeNotFound, and everything `propose_modification` raises (PlanNotFound,
    ProfileRequired, PlanChangeRejected, IdempotencyKeyReused, ModificationLimitReached).
    """
    scope, member = _member(db, trainer, member_id)

    def audited(record: TrainingPlanRecord, expired: uuid.UUID | None) -> None:
        audit.record(
            db,
            trainer,
            "plan.modified_by_trainer",
            "training_plan",
            record.id,
            scope.gym_id,
            {
                "member_id": member.id,
                "plan_id": record.id,
                "parent_plan_id": record.parent_plan_id,
                "expired_proposal_id": expired,
                "edit_count": len(edits),
            },
        )

    result = modification.propose_modification(
        db,
        member,
        edits=edits,
        source=PlanSource.trainer,
        reason=reason,
        idempotency_key=idempotency_key,
        apply=True,
        max_per_day=max_per_day,
        on_saved=audited,
    )
    log_event(
        logger,
        "trainer.plan_changed",
        member_id=str(member.id),
        plan_id=str(result.plan.id),
        replayed=result.replayed,
    )
    return result
