"""DB access for training plans. Every query is scoped by `user_id`: there is no lookup by plan id
alone, so another member's plan can't be read by guessing its id."""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import DateTime, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import (
    PlanGenerationClaim,
    PlannedExerciseRecord,
    PlanSource,
    PlanStatus,
    TrainingPlanRecord,
    User,
)

# A claim this old is assumed to belong to a dead worker and may be taken over. Longer than the
# slowest legitimate generation (two provider calls, each up to LLM_TIMEOUT_S = 60 s, plus one
# in-request 429 wait of up to 10 s).
CLAIM_STALE_AFTER = timedelta(minutes=3)


def _now() -> Any:
    # clock_timestamp(), not now(): now() is the transaction's start, which in a long-lived
    # session (or a test's outer transaction) is not "now".
    return func.clock_timestamp(type_=DateTime(timezone=True))


# A claim is identified by (user_id, idempotency_key, claimed_at). The key alone is not enough: a
# takeover by a retry with the same Idempotency-Key has the same key but a newer `claimed_at`, and
# the original (slow) worker must neither release nor save under it.


def try_claim_generation(
    db: Session,
    user_id: uuid.UUID,
    key: str,
    stale_after: timedelta = CLAIM_STALE_AFTER,
) -> datetime | None:
    """Claim the member's one generation slot for `key`. Returns the claim's `claimed_at` (pass it
    to `lock_own_claim` / `release_claim`), or None when another generation holds the slot and
    its claim is not stale. Commit to make the claim visible to other requests."""
    claimed_at = PlanGenerationClaim.claimed_at
    stmt = (
        insert(PlanGenerationClaim)
        .values(user_id=user_id, idempotency_key=key, claimed_at=_now())
        .on_conflict_do_update(
            index_elements=["user_id"],
            set_={"idempotency_key": key, "claimed_at": _now()},
            where=claimed_at < _now() - stale_after,
        )
        .returning(PlanGenerationClaim.claimed_at)
    )
    return db.execute(stmt).scalar_one_or_none()


def lock_own_claim(db: Session, user_id: uuid.UUID, key: str, claimed_at: datetime) -> bool:
    """Lock the claim row if this exact claim still holds the slot (not taken over after going
    stale, even by the same key). Serialises the member's saves until the transaction ends."""
    held = db.scalar(
        select(PlanGenerationClaim.user_id)
        .where(
            PlanGenerationClaim.user_id == user_id,
            PlanGenerationClaim.idempotency_key == key,
            PlanGenerationClaim.claimed_at == claimed_at,
        )
        .with_for_update()
    )
    return held is not None


def release_claim(db: Session, user_id: uuid.UUID, key: str, claimed_at: datetime) -> None:
    """Drop the claim, only if it is still this exact claim (never a takeover's)."""
    db.execute(
        delete(PlanGenerationClaim).where(
            PlanGenerationClaim.user_id == user_id,
            PlanGenerationClaim.idempotency_key == key,
            PlanGenerationClaim.claimed_at == claimed_at,
        )
    )


def get_by_idempotency_key(db: Session, user_id: uuid.UUID, key: str) -> TrainingPlanRecord | None:
    return db.scalar(
        select(TrainingPlanRecord).where(
            TrainingPlanRecord.user_id == user_id, TrainingPlanRecord.idempotency_key == key
        )
    )


def recent_generation_times(
    db: Session, user_id: uuid.UUID, window: timedelta
) -> tuple[list[datetime], datetime]:
    """created_at of the member's generated plans (any status) made within `window`, oldest
    first, and the database clock's now (so the caller's arithmetic uses one clock). Changes the
    member, a rule or the assistant made are not generations and are counted separately."""
    return _recent_times(db, user_id, window, TrainingPlanRecord.source == PlanSource.generated)


def recent_modification_times(
    db: Session, user_id: uuid.UUID, window: timedelta, *, by_trainer: bool
) -> tuple[list[datetime], datetime]:
    """Like `recent_generation_times`, for versions that are changes to a plan, any status (a
    declined proposal still cost a row). Two separate counts: the trainer's changes
    (`by_trainer=True`, source `trainer`) and everyone else's (the member, the rules, the
    assistant), so neither uses up or is blocked by the other's daily allowance."""
    if by_trainer:
        which = TrainingPlanRecord.source == PlanSource.trainer
    else:
        which = TrainingPlanRecord.source.not_in((PlanSource.generated, PlanSource.trainer))
    return _recent_times(db, user_id, window, which)


def _recent_times(
    db: Session, user_id: uuid.UUID, window: timedelta, which: Any
) -> tuple[list[datetime], datetime]:
    now = db.scalar(select(_now()))
    assert now is not None
    created = list(
        db.scalars(
            select(TrainingPlanRecord.created_at)
            .where(
                TrainingPlanRecord.user_id == user_id,
                TrainingPlanRecord.created_at > now - window,
                which,
            )
            .order_by(TrainingPlanRecord.created_at)
        )
    )
    return created, now


def lock_member(db: Session, user_id: uuid.UUID) -> None:
    """Serialise changes to the member's plan versions (propose, confirm, decline, and the save
    step of a generation) for the rest of the transaction. FOR NO KEY UPDATE: it conflicts with
    itself but not with the FOR KEY SHARE the plan rows' foreign key takes."""
    db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


def get_owned(db: Session, user_id: uuid.UUID, plan_id: uuid.UUID) -> TrainingPlanRecord | None:
    return db.scalar(
        select(TrainingPlanRecord).where(
            TrainingPlanRecord.user_id == user_id, TrainingPlanRecord.id == plan_id
        )
    )


def get_active(db: Session, user_id: uuid.UUID) -> TrainingPlanRecord | None:
    return db.scalar(
        select(TrainingPlanRecord).where(
            TrainingPlanRecord.user_id == user_id,
            TrainingPlanRecord.status == PlanStatus.active,
        )
    )


def get_pending_proposal(db: Session, user_id: uuid.UUID) -> TrainingPlanRecord | None:
    return db.scalar(
        select(TrainingPlanRecord).where(
            TrainingPlanRecord.user_id == user_id,
            TrainingPlanRecord.status == PlanStatus.proposed,
        )
    )


def list_owned(db: Session, user_id: uuid.UUID, limit: int) -> list[TrainingPlanRecord]:
    return list(
        db.scalars(
            select(TrainingPlanRecord)
            .where(TrainingPlanRecord.user_id == user_id)
            .order_by(TrainingPlanRecord.version.desc())
            .limit(limit)
        )
    )


def list_changes_from(
    db: Session, user_id: uuid.UUID, parent_id: uuid.UUID, source: PlanSource
) -> list[TrainingPlanRecord]:
    """Every change of `source` that was made from the version `parent_id`, any status."""
    return list(
        db.scalars(
            select(TrainingPlanRecord)
            .where(
                TrainingPlanRecord.user_id == user_id,
                TrainingPlanRecord.parent_plan_id == parent_id,
                TrainingPlanRecord.source == source,
            )
            .order_by(TrainingPlanRecord.version.desc())
        )
    )


def next_version(db: Session, user_id: uuid.UUID) -> int:
    current = db.scalar(
        select(func.max(TrainingPlanRecord.version)).where(TrainingPlanRecord.user_id == user_id)
    )
    return (current or 0) + 1


def supersede_active(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(TrainingPlanRecord)
        .where(
            TrainingPlanRecord.user_id == user_id,
            TrainingPlanRecord.status == PlanStatus.active,
        )
        .values(status=PlanStatus.superseded)
        .execution_options(synchronize_session="fetch")
    )


def expire_proposals(db: Session, user_id: uuid.UUID) -> None:
    """The plan the pending proposals were based on is being replaced: they can no longer apply."""
    db.execute(
        update(TrainingPlanRecord)
        .where(
            TrainingPlanRecord.user_id == user_id,
            TrainingPlanRecord.status == PlanStatus.proposed,
        )
        .values(status=PlanStatus.expired)
        .execution_options(synchronize_session="fetch")
    )


def add(
    db: Session,
    *,
    user_id: uuid.UUID,
    exercises: list[dict[str, Any]],
    **fields: Any,
) -> TrainingPlanRecord:
    plan = TrainingPlanRecord(user_id=user_id, **fields)
    plan.exercises = [PlannedExerciseRecord(**e) for e in exercises]
    db.add(plan)
    db.flush()
    return plan
