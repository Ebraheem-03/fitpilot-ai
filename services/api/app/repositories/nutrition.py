"""DB access for nutrition preferences and meal plans. Every query is scoped by `user_id`: there is
no lookup by plan id alone, so another member's plan can't be read by guessing its id.

The generation claim follows app/repositories/training_plans.py exactly (same rules, own table):
a claim is identified by (user_id, idempotency_key, claimed_at).
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import DateTime, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import (
    MealPlanGenerationClaim,
    MealPlanRecord,
    MemberNutritionProfile,
    PlanStatus,
)
from app.repositories.training_plans import CLAIM_STALE_AFTER


def _now() -> Any:
    return func.clock_timestamp(type_=DateTime(timezone=True))


# --- preferences ------------------------------------------------------------------------------


def get_preferences(db: Session, user_id: uuid.UUID) -> MemberNutritionProfile | None:
    return db.get(MemberNutritionProfile, user_id)


def upsert_preferences(
    db: Session, user_id: uuid.UUID, fields: dict[str, Any]
) -> MemberNutritionProfile:
    row = db.get(MemberNutritionProfile, user_id)
    if row is None:
        row = MemberNutritionProfile(user_id=user_id, **fields)
        db.add(row)
    else:
        for name, value in fields.items():
            setattr(row, name, value)
    db.flush()
    return row


def delete_preferences(db: Session, user_id: uuid.UUID) -> bool:
    result = db.execute(
        delete(MemberNutritionProfile).where(MemberNutritionProfile.user_id == user_id)
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


# --- generation claim (one in flight per member) ------------------------------------------------


def try_claim_generation(
    db: Session, user_id: uuid.UUID, key: str, stale_after: timedelta = CLAIM_STALE_AFTER
) -> datetime | None:
    claimed_at = MealPlanGenerationClaim.claimed_at
    stmt = (
        insert(MealPlanGenerationClaim)
        .values(user_id=user_id, idempotency_key=key, claimed_at=_now())
        .on_conflict_do_update(
            index_elements=["user_id"],
            set_={"idempotency_key": key, "claimed_at": _now()},
            where=claimed_at < _now() - stale_after,
        )
        .returning(MealPlanGenerationClaim.claimed_at)
    )
    return db.execute(stmt).scalar_one_or_none()


def lock_own_claim(db: Session, user_id: uuid.UUID, key: str, claimed_at: datetime) -> bool:
    held = db.scalar(
        select(MealPlanGenerationClaim.user_id)
        .where(
            MealPlanGenerationClaim.user_id == user_id,
            MealPlanGenerationClaim.idempotency_key == key,
            MealPlanGenerationClaim.claimed_at == claimed_at,
        )
        .with_for_update()
    )
    return held is not None


def release_claim(db: Session, user_id: uuid.UUID, key: str, claimed_at: datetime) -> None:
    db.execute(
        delete(MealPlanGenerationClaim).where(
            MealPlanGenerationClaim.user_id == user_id,
            MealPlanGenerationClaim.idempotency_key == key,
            MealPlanGenerationClaim.claimed_at == claimed_at,
        )
    )


# --- meal plans ----------------------------------------------------------------------------------


def get_by_idempotency_key(db: Session, user_id: uuid.UUID, key: str) -> MealPlanRecord | None:
    return db.scalar(
        select(MealPlanRecord).where(
            MealPlanRecord.user_id == user_id, MealPlanRecord.idempotency_key == key
        )
    )


def recent_generation_times(
    db: Session, user_id: uuid.UUID, window: timedelta
) -> tuple[list[datetime], datetime]:
    now = db.scalar(select(_now()))
    assert now is not None
    created = list(
        db.scalars(
            select(MealPlanRecord.created_at)
            .where(MealPlanRecord.user_id == user_id, MealPlanRecord.created_at > now - window)
            .order_by(MealPlanRecord.created_at)
        )
    )
    return created, now


def get_owned(db: Session, user_id: uuid.UUID, plan_id: uuid.UUID) -> MealPlanRecord | None:
    return db.scalar(
        select(MealPlanRecord).where(
            MealPlanRecord.user_id == user_id, MealPlanRecord.id == plan_id
        )
    )


def get_active(db: Session, user_id: uuid.UUID) -> MealPlanRecord | None:
    return db.scalar(
        select(MealPlanRecord).where(
            MealPlanRecord.user_id == user_id, MealPlanRecord.status == PlanStatus.active
        )
    )


def list_owned(db: Session, user_id: uuid.UUID, limit: int) -> list[MealPlanRecord]:
    return list(
        db.scalars(
            select(MealPlanRecord)
            .where(MealPlanRecord.user_id == user_id)
            .order_by(MealPlanRecord.version.desc())
            .limit(limit)
        )
    )


def next_version(db: Session, user_id: uuid.UUID) -> int:
    current = db.scalar(
        select(func.max(MealPlanRecord.version)).where(MealPlanRecord.user_id == user_id)
    )
    return (current or 0) + 1


def supersede_active(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(MealPlanRecord)
        .where(MealPlanRecord.user_id == user_id, MealPlanRecord.status == PlanStatus.active)
        .values(status=PlanStatus.superseded)
        .execution_options(synchronize_session="fetch")
    )


def add(db: Session, **fields: Any) -> MealPlanRecord:
    plan = MealPlanRecord(**fields)
    db.add(plan)
    db.flush()
    return plan
