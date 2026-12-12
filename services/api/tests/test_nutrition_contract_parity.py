"""The pydantic nutrition models must match the zod contract exported to JSON Schema (FR-08,
ADR-0013), and enforce the same invariants as packages/exercise-contracts/test/nutrition.test.ts."""

import copy
import json
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.schemas import nutrition as n
from tests.schema_parity import schema_facets

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "data" / "exercise-catalog" / "_schema"


def _zod(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / name).read_text())
    return schema


@pytest.mark.parametrize(
    ("file", "model"),
    [
        ("ingredient-table.schema.json", n.IngredientTable),
        ("recipe.schema.json", n.Recipe),
        ("nutrition-preferences.schema.json", n.NutritionPreferences),
        ("nutrition-preferences-resource.schema.json", n.NutritionPreferencesOut),
        ("meal-plan.schema.json", n.MealPlan),
        ("meal-plan-resource.schema.json", n.MealPlanOut),
        ("nutrition-generate-request.schema.json", n.NutritionGenerateRequest),
        ("nutrition-generate-result.schema.json", n.NutritionGenerateResult),
    ],
)
def test_mirror_matches_the_zod_contract(file: str, model: Any) -> None:
    mirror = TypeAdapter(model).json_schema(mode="validation")
    assert schema_facets(mirror) == schema_facets(_zod(file))


def test_enums_match() -> None:
    resource = _zod("meal-plan-resource.schema.json")
    codes = resource["properties"]["validation_issues"]["items"]["properties"]["code"]["enum"]
    assert codes == list(get_args(n.MealPlanIssueCode))
    prefs = _zod("nutrition-preferences.schema.json")["properties"]
    assert prefs["dietary_pattern"]["enum"] == list(n.DIETARY_PATTERNS)
    assert prefs["allergies"]["items"]["enum"] == list(get_args(n.Allergen))
    assert len(get_args(n.Allergen)) == n.ALLERGEN_COUNT
    assert n.MEAL_SLOTS == get_args(n.MealSlot)
    assert n.DIETARY_PATTERNS == get_args(n.DietaryPattern)


def _meal(recipe_id: str, slot: str = "lunch", time: str = "12:30", servings: float = 1) -> Any:
    return {"slot": slot, "time": time, "recipe_id": recipe_id, "servings": servings}


PLAN: dict[str, Any] = {
    "days": [
        {
            "day_of_week": "monday",
            "meals": [
                _meal("overnight_oats_berries", "breakfast", "07:30"),
                _meal("chickpea_quinoa_salad"),
            ],
        }
    ],
    "rationale": "Simple vegetarian meals built from approved recipes.",
}


def _errors(model: type[BaseModel], data: Any) -> list[str]:
    try:
        model.model_validate(data)
    except ValidationError as e:
        return [err["type"] for err in e.errors()]
    return []


def test_accepts_a_valid_plan() -> None:
    assert _errors(n.MealPlan, PLAN) == []


@pytest.mark.parametrize(
    ("servings", "ok"),
    [(0.5, True), (1.25, True), (2, True), (0.25, False), (1.1, False), (2.5, False)],
)
def test_servings_in_quarters(servings: float, ok: bool) -> None:
    plan = copy.deepcopy(PLAN)
    plan["days"][0]["meals"][0]["servings"] = servings
    assert (_errors(n.MealPlan, plan) == []) is ok


def test_contract_invariants_raise_their_own_codes() -> None:
    twice_day = copy.deepcopy(PLAN)
    twice_day["days"].append(copy.deepcopy(PLAN["days"][0]))
    assert _errors(n.MealPlan, twice_day) == ["days_distinct"]
    twice_recipe = copy.deepcopy(PLAN)
    twice_recipe["days"][0]["meals"][1]["recipe_id"] = "overnight_oats_berries"
    assert _errors(n.MealPlan, twice_recipe) == ["duplicate_recipe"]
    assert _errors(n.MealPlan, {**PLAN, "calories": 2000}) == ["extra_forbidden"]
    bad_time = copy.deepcopy(PLAN)
    bad_time["days"][0]["meals"][0]["time"] = "7:30"
    assert _errors(n.MealPlan, bad_time) == ["string_pattern_mismatch"]


def test_preferences_reject_unknown_and_repeated_allergens() -> None:
    prefs = {
        "dietary_pattern": "vegetarian",
        "allergies": ["peanuts"],
        "excluded_ingredients": [],
        "budget_level": "low",
        "meals_per_day": 3,
        "energy_target_kcal": None,
    }
    assert _errors(n.NutritionPreferences, prefs) == []
    assert _errors(n.NutritionPreferences, {**prefs, "allergies": ["strawberries"]}) != []
    assert _errors(n.NutritionPreferences, {**prefs, "allergies": ["milk", "milk"]}) == [
        "value_error"
    ]
    assert _errors(n.NutritionPreferences, {**prefs, "energy_target_kcal": 100}) != []
    assert _errors(n.NutritionPreferences, {**prefs, "user_id": "x"}) == ["extra_forbidden"]


def test_referral_needs_a_reason() -> None:
    adapter: TypeAdapter[Any] = TypeAdapter(n.NutritionGenerateResult)
    ok = {"type": "referral", "reasons": ["pregnancy"], "message": "Talk to a professional."}
    assert isinstance(adapter.validate_python(ok), n.NutritionReferral)
    with pytest.raises(ValidationError):
        adapter.validate_python({**ok, "reasons": []})
