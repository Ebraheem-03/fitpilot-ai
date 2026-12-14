"""Nutrition (FR-08, ADR-0013, blueprint §7). Thin: parse, call the service, map errors to HTTP.

- `GET|PUT /profiles/me/nutrition`: the caller's food preferences (404 until first saved).
  `PUT` with `allergies: []` clears the saved allergies; `DELETE` removes the whole profile.
- `POST /nutrition-plans/generate`: a meal plan, or a referral to a qualified professional.
- `GET /nutrition-plans/current`, `GET /nutrition-plans`, `GET /nutrition-plans/{id}`.
- `GET /nutrition/ingredients`: the approved ingredient table (for choosing excluded foods).

Error bodies are `{"detail": {"code": ..., "message": ...}}`: `nutrition_preferences_required`
(409), `generation_in_progress` (409), `meal_plan_limit_reached` (429 + Retry-After),
`coach_busy` (503 + Retry-After), `ai_unavailable` (503), `meal_plan_not_found` (404),
`unknown_ingredients` (422), `nutrition_preferences_not_found` (404).
"""

import math
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limited_route
from app.core.config import Settings, get_settings
from app.schemas.nutrition import (
    Ingredient,
    MealPlanOut,
    NutritionGenerateRequest,
    NutritionGenerateResult,
    NutritionPlanResult,
    NutritionPreferences,
    NutritionPreferencesOut,
)
from app.schemas.workout_session import IDEMPOTENCY_KEY_PATTERN
from app.services.llm import LLMBusy, LLMClient, LLMUnavailable, get_llm_client
from app.services.nutrition import service as nutrition
from app.services.nutrition.data import load_nutrition_data

# Bodies here are a few hundred bytes; refuse anything far larger before parsing it.
MAX_BODY_BYTES = 4096
preferences_router = APIRouter(route_class=limited_route(MAX_BODY_BYTES))
plans_router = APIRouter(route_class=limited_route(MAX_BODY_BYTES))
data_router = APIRouter()

LLM = Annotated[LLMClient, Depends(get_llm_client)]
IdempotencyKeyHeader = Annotated[
    str, Header(alias="Idempotency-Key", pattern=IDEMPOTENCY_KEY_PATTERN)
]
DEFAULT_BUSY_RETRY_S = 60
IN_PROGRESS_RETRY_S = 5


def _error(status_code: int, code: str, message: str, **headers: str) -> HTTPException:
    return HTTPException(
        status_code, detail={"code": code, "message": message}, headers=headers or None
    )


def _not_found() -> HTTPException:
    return _error(status.HTTP_404_NOT_FOUND, "meal_plan_not_found", "Meal plan not found")


# --- preferences ------------------------------------------------------------------------------


@preferences_router.get("", response_model=NutritionPreferencesOut)
def read_preferences(user: CurrentUser, db: DbSession) -> NutritionPreferencesOut:
    try:
        return NutritionPreferencesOut.model_validate(nutrition.get_preferences(db, user))
    except nutrition.PreferencesNotFound as e:
        raise _error(
            status.HTTP_404_NOT_FOUND,
            "nutrition_preferences_not_found",
            "Set your food preferences first",
        ) from e


@preferences_router.put("", response_model=NutritionPreferencesOut)
def save_preferences(
    body: NutritionPreferences, user: CurrentUser, db: DbSession
) -> NutritionPreferencesOut:
    """Create or replace the caller's food preferences. Allergies are stored as stated."""
    try:
        return NutritionPreferencesOut.model_validate(nutrition.save_preferences(db, user, body))
    except nutrition.UnknownIngredients as e:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "unknown_ingredients",
            f"Not approved ingredients: {', '.join(e.ids[:10])}",
        ) from e


@preferences_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_preferences(user: CurrentUser, db: DbSession) -> Response:
    """Delete the caller's food preferences, allergies included. 204 even if none were saved."""
    nutrition.delete_preferences(db, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- meal plans ---------------------------------------------------------------------------------


@plans_router.post(
    "/generate",
    response_model=NutritionGenerateResult,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"description": "A referral (no plan made), or a replay of the same key"},
        202: {"description": "Saved as needs_review"},
        409: {"description": "nutrition_preferences_required or generation_in_progress"},
        429: {"description": "meal_plan_limit_reached (with Retry-After)"},
        503: {"description": "coach_busy (with Retry-After) or ai_unavailable"},
    },
)
def generate_meal_plan(
    body: NutritionGenerateRequest,
    user: CurrentUser,
    db: DbSession,
    llm: LLM,
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
    idempotency_key: IdempotencyKeyHeader,
) -> Any:
    """201: a valid plan, now `active`. 202: still invalid after one repair, saved as
    `needs_review`. 200: a referral to a qualified professional (nothing generated or stored), or
    the plan this Idempotency-Key already produced (`Idempotent-Replayed: true`)."""
    try:
        result = nutrition.generate_for_member(
            db,
            user,
            idempotency_key,
            body.screening,
            llm,
            max_per_day=settings.nutrition_plans_per_day,
        )
    except nutrition.PreferencesRequired as e:
        raise _error(
            status.HTTP_409_CONFLICT,
            "nutrition_preferences_required",
            "Set your food preferences first",
        ) from e
    except nutrition.GenerationInProgress as e:
        raise _error(
            status.HTTP_409_CONFLICT,
            "generation_in_progress",
            "A meal plan is already being generated",
            **{"Retry-After": str(IN_PROGRESS_RETRY_S)},
        ) from e
    except nutrition.MealPlanLimitReached as e:
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "meal_plan_limit_reached",
            "You have reached today's limit for new meal plans. Try again later.",
            **{"Retry-After": str(e.retry_after_s)},
        ) from e
    except LLMBusy as e:
        retry = math.ceil(e.retry_after_s) if e.retry_after_s else DEFAULT_BUSY_RETRY_S
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "coach_busy",
            "The coach is busy right now. Try again later.",
            **{"Retry-After": str(retry)},
        ) from e
    except LLMUnavailable as e:
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "ai_unavailable",
            "Meal planning is unavailable right now.",
        ) from e

    if result.referral is not None:
        response.status_code = status.HTTP_200_OK
        return result.referral
    assert result.plan is not None
    out = nutrition.to_out(result.plan)
    if result.replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    elif out.status == "needs_review":
        response.status_code = status.HTTP_202_ACCEPTED
    return NutritionPlanResult(type="plan", meal_plan=out)


@plans_router.get("/current", response_model=MealPlanOut)
def current_meal_plan(user: CurrentUser, db: DbSession) -> MealPlanOut:
    try:
        return nutrition.to_out(nutrition.get_current(db, user))
    except nutrition.MealPlanNotFound as e:
        raise _not_found() from e


@plans_router.get("", response_model=list[MealPlanOut])
def list_meal_plans(
    user: CurrentUser, db: DbSession, limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> list[MealPlanOut]:
    """Every version the caller has, newest first."""
    return [nutrition.to_out(p) for p in nutrition.list_versions(db, user, limit)]


@plans_router.get("/{plan_id}", response_model=MealPlanOut)
def get_meal_plan(plan_id: uuid.UUID, user: CurrentUser, db: DbSession) -> MealPlanOut:
    try:
        return nutrition.to_out(nutrition.get_own(db, user, plan_id))
    except nutrition.MealPlanNotFound as e:
        raise _not_found() from e


# --- approved data ------------------------------------------------------------------------------


@data_router.get("/ingredients", response_model=list[Ingredient])
def list_ingredients(_user: CurrentUser) -> list[Ingredient]:
    """The approved ingredient table (USDA FoodData Central, ADR-0013)."""
    return list(load_nutrition_data().ingredients.values())
