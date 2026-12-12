"""Nutrition (FR-08, ADR-0013 §8).

- `member_nutrition_profiles`: what the member states about food. Kept apart from
  `member_profiles`, so training-plan generation never reads food or allergy data, and the
  allergies (health data) live in exactly one place.
- `meal_plans`: versioned like training plans (at most one `active`; `superseded` kept as
  history; `needs_review` keeps the rejected draft for review, never shown). A plan stores the
  validated model output (`draft`) and the computed view (`presentation`) as a snapshot, so later
  edits to the data don't change history.
- `meal_plan_generation_claims`: one in-flight generation per member (as migration 0005).
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Timestamps, str_enum
from app.models.plan import PlanStatus


class DietaryPattern(StrEnum):
    omnivore = "omnivore"
    pescatarian = "pescatarian"
    vegetarian = "vegetarian"
    vegan = "vegan"
    halal = "halal"


class BudgetLevel(StrEnum):
    low = "low"
    moderate = "moderate"
    flexible = "flexible"


class MemberNutritionProfile(Timestamps, Base):
    __tablename__ = "member_nutrition_profiles"
    __table_args__ = (
        CheckConstraint("meals_per_day BETWEEN 2 AND 5", name="meals_per_day_range"),
        CheckConstraint("energy_target_kcal BETWEEN 500 AND 6000", name="energy_target_kcal_range"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    dietary_pattern: Mapped[DietaryPattern] = mapped_column(
        str_enum(DietaryPattern, "dietary_pattern")
    )
    # EU-14 allergen codes, exactly as the member stated them (never inferred)
    allergies: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), default=list, server_default=text("'{}'")
    )
    # approved ingredient ids the member doesn't want
    excluded_ingredients: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), default=list, server_default=text("'{}'")
    )
    budget_level: Mapped[BudgetLevel] = mapped_column(str_enum(BudgetLevel, "budget_level"))
    meals_per_day: Mapped[int] = mapped_column(SmallInteger)
    energy_target_kcal: Mapped[int | None] = mapped_column(SmallInteger)


class MealPlanRecord(Timestamps, Base):
    __tablename__ = "meal_plans"
    __table_args__ = (
        UniqueConstraint("user_id", "version"),
        UniqueConstraint("user_id", "idempotency_key"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "(status = 'needs_review') = (presentation IS NULL)",
            name="presentation_unless_needs_review",
        ),
        Index(
            "uq_meal_plans_one_active_per_member",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    # 1, 2, 3… per member: one per generation, needs_review ones included
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[PlanStatus] = mapped_column(str_enum(PlanStatus, "meal_plan_status"))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    prompt_version: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    # the validated MealPlan (or the last parsed draft when needs_review; null if none parsed)
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # the MealPlanView shown to the member; null exactly when needs_review
    presentation: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # MealPlanDraft.metadata(): counts, attempts, tokens, latency, cost. No prompt, model text
    # or allergy list.
    generation_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    validation_issues: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )


class MealPlanGenerationClaim(Base):
    """An in-flight meal-plan generation. One row per member; a stale claim may be taken over."""

    __tablename__ = "meal_plan_generation_claims"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128))
    claimed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()")
    )
