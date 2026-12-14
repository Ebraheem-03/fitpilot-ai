"""Nutrition preferences and meal plans for the calling member (FR-08, ADR-0013).

Scoping: every read and write goes through the member's own id; another member's plan is
"not found".

Generation (mirrors app/services/plans/service.py, ADR-0004 amendment):
1. Same Idempotency-Key ⇒ the stored plan, no model call.
2. Preferences required.
3. **Referral first** (ADR-0013 §5): screening answers, energy target bounds, or restrictions the
   approved recipes can't cover ⇒ a referral to a qualified professional. No model call, nothing
   stored; the screening answers are never stored or logged.
4. Daily cap, then a claim row (one generation per member, no transaction held during the call).
5. generate → validate → repair once → `needs_review`. A valid plan becomes `active` and
   supersedes the previous one; `needs_review` leaves the active plan alone.

Logging (FR-13, ADR-0013 §8): every record carries the member id, so a referral and the reason a
plan needed review (an allergen, say) must not be readable next to it. A referral is only counted
(`privacy_counters["nutrition.referred"]`, aggregated hourly). A generated plan logs one identical
`nutrition.generated` with the ids whatever its status; its status, result, issue codes and the
model's `llm.call` records are logged UNLINKED (no member, no request id, no plan id). Never
preference values, allergies, screening answers, prompts, plan text or idempotency keys.
"""

import logging
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import log_event, privacy_counters, unlinked
from app.models import MealPlanRecord, MemberNutritionProfile, PlanStatus, User
from app.repositories import nutrition as repo
from app.schemas.nutrition import (
    MealPlanOut,
    MealPlanValidationIssue,
    MealPlanView,
    NutritionPreferences,
    NutritionReferral,
    NutritionScreening,
)
from app.services.llm import LLMBusy, LLMClient, LLMUnavailable
from app.services.nutrition import (
    fake_planner,  # noqa: F401  (registers the fake responder)
    policy,
)
from app.services.nutrition.data import NutritionData, load_nutrition_data
from app.services.nutrition.generator import MealPlanDraft, generate_meal_plan
from app.services.nutrition.inputs import MealInputs

logger = logging.getLogger("fitpilot.nutrition")

GENERATION_WINDOW = timedelta(hours=24)


class PreferencesRequired(Exception):
    pass


class PreferencesNotFound(Exception):
    pass


class UnknownIngredients(Exception):
    def __init__(self, ids: Sequence[str]) -> None:
        super().__init__("unknown ingredients")
        self.ids = list(ids)


class GenerationInProgress(Exception):
    pass


class MealPlanLimitReached(Exception):
    def __init__(self, retry_after_s: int) -> None:
        super().__init__("meal plan generation limit reached")
        self.retry_after_s = retry_after_s


class MealPlanNotFound(Exception):
    pass


# --- preferences ------------------------------------------------------------------------------


def get_preferences(db: Session, user: User) -> MemberNutritionProfile:
    row = repo.get_preferences(db, user.id)
    if row is None:
        raise PreferencesNotFound
    return row


def save_preferences(
    db: Session, user: User, prefs: NutritionPreferences, data: NutritionData | None = None
) -> MemberNutritionProfile:
    """Create or replace the member's preferences. Excluded foods must be approved ingredients."""
    known = (data or load_nutrition_data()).ingredients
    unknown = [i for i in prefs.excluded_ingredients if i not in known]
    if unknown:
        raise UnknownIngredients(unknown)
    row = repo.upsert_preferences(db, user.id, prefs.model_dump(mode="json"))
    db.commit()
    db.refresh(row)
    log_event(logger, "nutrition.preferences_saved")
    return row


def delete_preferences(db: Session, user: User) -> None:
    """Delete the member's saved food preferences, allergies included (FR-08, ADR-0013). Meal
    plans already made stay (they hold no allergy list); a new one needs preferences again.
    Idempotent: deleting nothing is fine."""
    repo.delete_preferences(db, user.id)
    db.commit()
    log_event(logger, "nutrition.preferences_deleted")


# --- generation ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Generated:
    plan: MealPlanRecord | None
    referral: NutritionReferral | None
    replayed: bool


def _check_cap(db: Session, user_id: uuid.UUID, max_per_day: int) -> None:
    created, now = repo.recent_generation_times(db, user_id, GENERATION_WINDOW)
    if len(created) < max_per_day:
        return
    blocking = created[len(created) - max_per_day]
    retry = max(1, math.ceil((blocking + GENERATION_WINDOW - now).total_seconds()))
    log_event(logger, "nutrition.generation_rejected", logging.WARNING, reason="daily_limit")
    raise MealPlanLimitReached(retry)


def generate_for_member(
    db: Session,
    user: User,
    idempotency_key: str,
    screening: NutritionScreening,
    client: LLMClient,
    data: NutritionData | None = None,
    max_per_day: int = 5,
) -> Generated:
    user_id = user.id
    # Phase 1, short transaction. Order as in plans/service.py: replay -> claim -> replay.
    existing = repo.get_by_idempotency_key(db, user_id, idempotency_key)
    if existing is not None:
        return _replayed(existing)
    prefs = repo.get_preferences(db, user_id)
    if prefs is None:
        db.rollback()
        raise PreferencesRequired
    inputs = MealInputs.from_preferences(prefs)
    data = data or load_nutrition_data()
    eligible = policy.eligible_recipes(data, inputs)
    band = inputs.energy_band
    reasons = policy.referral_reasons(
        screening, inputs.energy_target_kcal, eligible, inputs.slots, (band.min_kcal, band.max_kcal)
    )
    if reasons:
        db.rollback()
        # nothing is logged: a referral, let alone its reason, is health data tied to the member's
        # id. It is counted, with no per-event record (ADR-0013 §8)
        privacy_counters.increment("nutrition.referred")
        referral = NutritionReferral(
            type="referral", reasons=reasons, message=policy.referral_message(reasons)
        )
        return Generated(None, referral, replayed=False)
    try:
        _check_cap(db, user_id, max_per_day)
    except MealPlanLimitReached:
        db.rollback()
        raise
    claimed_at = repo.try_claim_generation(db, user_id, idempotency_key)
    if claimed_at is None:
        db.rollback()
        log_event(logger, "nutrition.generation_rejected", logging.WARNING, reason="in_progress")
        raise GenerationInProgress
    finished = repo.get_by_idempotency_key(db, user_id, idempotency_key)
    if finished is not None:
        repo.release_claim(db, user_id, idempotency_key, claimed_at)
        db.commit()
        return _replayed(finished)
    try:
        _check_cap(db, user_id, max_per_day)
    except MealPlanLimitReached:
        repo.release_claim(db, user_id, idempotency_key, claimed_at)
        db.commit()
        raise
    db.commit()  # the claim is visible; nothing is held past here

    # Phase 2: the provider call, with no database session in use.
    try:
        # unlinked: the model's `llm.call` records carry issue codes (ADR-0013 §8)
        with unlinked():
            draft = generate_meal_plan(inputs, data, client)
    except (LLMBusy, LLMUnavailable) as e:
        _release_claim(db, user_id, idempotency_key, claimed_at)
        log_event(
            logger,
            "nutrition.generation_failed",
            logging.WARNING,
            reason="coach_busy" if isinstance(e, LLMBusy) else "ai_unavailable",
            cause=e.reason,
            provider=client.provider_name,
            model=client.model,
        )
        raise
    except BaseException:
        _release_claim(db, user_id, idempotency_key, claimed_at)
        raise

    # Phase 3, short transaction: persist, supersede, drop the claim.
    return _persist(db, user_id, idempotency_key, claimed_at, draft)


def _replayed(plan: MealPlanRecord) -> Generated:
    log_event(logger, "nutrition.replayed", meal_plan_id=str(plan.id), version=plan.version)
    return Generated(plan, None, replayed=True)


def _release_claim(db: Session, user_id: uuid.UUID, key: str, claimed_at: datetime) -> None:
    try:
        db.rollback()
        repo.release_claim(db, user_id, key, claimed_at)
        db.commit()
    except Exception:
        db.rollback()
        log_event(logger, "nutrition.claim_release_failed", logging.ERROR)


def _persist(
    db: Session, user_id: uuid.UUID, key: str, claimed_at: datetime, draft: MealPlanDraft
) -> Generated:
    try:
        if not repo.lock_own_claim(db, user_id, key, claimed_at):
            db.rollback()
            winner = repo.get_by_idempotency_key(db, user_id, key)
            if winner is not None:
                return _replayed(winner)
            log_event(logger, "nutrition.claim_lost", logging.WARNING)
            raise GenerationInProgress
        active = draft.status == "active"
        if active:
            repo.supersede_active(db, user_id)
        record = repo.add(
            db,
            user_id=user_id,
            version=repo.next_version(db, user_id),
            status=PlanStatus.active if active else PlanStatus.needs_review,
            idempotency_key=key,
            prompt_version=draft.prompt_version,
            provider=draft.provider,
            model=draft.model,
            draft=draft.plan.model_dump(mode="json") if draft.plan else None,
            presentation=draft.view.model_dump(mode="json") if active and draft.view else None,
            generation_metadata=draft.metadata(),
            validation_issues=[{"code": i.code, "message": i.message} for i in draft.issues],
        )
        repo.release_claim(db, user_id, key, claimed_at)
        db.commit()
    except GenerationInProgress:
        raise
    except BaseException as e:
        _release_claim(db, user_id, key, claimed_at)
        if isinstance(e, IntegrityError):
            winner = repo.get_by_idempotency_key(db, user_id, key)
            if winner is not None:
                return _replayed(winner)
        raise
    _log_generated(record, draft)
    return Generated(record, None, replayed=False)


def _log_generated(record: MealPlanRecord, draft: MealPlanDraft) -> None:
    """The same linked record whatever the plan's status; the detail is unlinked (ADR-0013 §8)."""
    log_event(logger, "nutrition.generated", meal_plan_id=str(record.id), version=record.version)
    meta = draft.metadata()
    fields = {
        "status": record.status.value,
        "result": draft.result,
        "attempts": len(draft.calls),
        "first_issue_codes": list(draft.first_issue_codes),
        "prompt_version": draft.prompt_version,
        "provider": draft.provider,
        "model": draft.model,
        "eligible_recipes": draft.eligible_recipes,
        "tokens_in": meta["tokens_in"],
        "tokens_out": meta["tokens_out"],
        "latency_ms": meta["latency_ms"],
        "cost_usd": meta["cost_usd"],
    }
    needs_review = record.status is PlanStatus.needs_review
    with unlinked():
        log_event(
            logger,
            "nutrition.plan_stats",
            logging.WARNING if needs_review else logging.INFO,
            issue_codes=sorted({i.code for i in draft.issues}),
            **fields,
        )


# --- reads ---------------------------------------------------------------------------------


def get_current(db: Session, user: User) -> MealPlanRecord:
    plan = repo.get_active(db, user.id)
    if plan is None:
        raise MealPlanNotFound
    return plan


def list_versions(db: Session, user: User, limit: int) -> list[MealPlanRecord]:
    return repo.list_owned(db, user.id, limit)


def get_own(db: Session, user: User, plan_id: uuid.UUID) -> MealPlanRecord:
    plan = repo.get_owned(db, user.id, plan_id)
    if plan is None:
        log_event(logger, "nutrition.not_found", logging.WARNING, meal_plan_id=str(plan_id))
        raise MealPlanNotFound
    return plan


def to_out(record: MealPlanRecord) -> MealPlanOut:
    """A rejected draft is never shown: `plan` is null while the plan needs review."""
    review = record.status is PlanStatus.needs_review
    return MealPlanOut(
        id=record.id,
        version=record.version,
        status=record.status.value,
        prompt_version=record.prompt_version,
        model=record.model,
        created_at=record.created_at,
        validation_issues=[
            MealPlanValidationIssue.model_validate(i) for i in record.validation_issues
        ],
        plan=None if review else MealPlanView.model_validate(record.presentation),
    )
