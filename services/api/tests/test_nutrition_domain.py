"""FR-08 domain rules without a database (ADR-0013): approved data, referral, eligibility,
policy validation, the computed view, and generate → validate → repair → escalate with the fake
provider."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from app.schemas.nutrition import MealPlan, NutritionScreening, Recipe
from app.services.llm import FakeReply
from app.services.nutrition import fake_planner, policy, prompts
from app.services.nutrition.data import derive, load_nutrition_data
from app.services.nutrition.generator import generate_meal_plan, wire_schema
from app.services.nutrition.inputs import MealInputs
from app.services.nutrition.presentation import build_view
from app.services.nutrition.validation import (
    exact_value_in,
    medical_term_in,
    validate_meal_plan,
)
from tests.llm_helpers import fake_client

DATA = load_nutrition_data()
NO = NutritionScreening(
    medical_condition=False, pregnant_or_breastfeeding=False, eating_disorder=False
)


def inputs(**changes: Any) -> MealInputs:
    base: dict[str, Any] = {
        "dietary_pattern": "omnivore",
        "allergies": (),
        "excluded_ingredients": (),
        "budget_level": "moderate",
        "meals_per_day": 3,
        "energy_target_kcal": None,
    }
    base.update(changes)
    return MealInputs(**base)


def planned(i: MealInputs) -> MealPlan:
    band = i.energy_band
    ids = list(policy.eligible_recipes(DATA, i))
    return fake_planner.build_meal_plan(ids, i.slots, band.min_kcal, band.max_kcal, DATA)


def codes(plan: MealPlan | dict[str, Any], i: MealInputs) -> list[str]:
    parsed = plan if isinstance(plan, MealPlan) else MealPlan.model_validate(plan)
    return sorted({x.code for x in validate_meal_plan(parsed, i, DATA)})


# --- data ---------------------------------------------------------------------------------------


def test_the_table_is_the_approved_source() -> None:
    assert len(DATA.ingredients) >= 140
    assert DATA.table.values_source == "USDA FoodData Central, transcribed; verify before hosting"
    assert len(DATA.recipes) >= 30


def test_energy_matches_macronutrients_for_every_ingredient() -> None:
    """Catches transcription slips: 4 kcal/g protein and available carbohydrate, 2 kcal/g fibre,
    9 kcal/g fat, within ±25 % or 20 kcal (high-fibre spices and vinegar sit near the edge)."""
    off = []
    for i in DATA.ingredients.values():
        n = i.per_100g
        fibre = min(n.fibre_g, n.carbohydrate_g)
        atwater = 4 * n.protein_g + 4 * (n.carbohydrate_g - fibre) + 2 * fibre + 9 * n.fat_g
        if abs(atwater - n.energy_kcal) > max(0.25 * n.energy_kcal, 20):
            off.append(i.id)
    assert off == []


def test_recipe_facts_are_derived_from_ingredients() -> None:
    pitta = DATA.recipes["hummus_veggie_pitta"]
    assert pitta.allergens == {"gluten", "milk", "sesame"}
    assert "vegan" not in pitta.diet_tags and "vegetarian" in pitta.diet_tags
    assert DATA.recipes["ham_cheese_sandwich"].diet_tags == frozenset()
    assert DATA.recipes["salmon_sweet_potato"].cost_tier == "high"
    # 15 g of almonds doesn't make a snack high-cost
    assert DATA.recipes["nuts_and_raisins"].cost_tier == "low"


def test_a_recipe_with_an_unapproved_ingredient_is_refused() -> None:
    raw = json.loads(
        (
            Path(__file__).resolve().parents[3] / "data/nutrition/recipes/apple_peanut_butter.json"
        ).read_text()
    )
    raw["ingredients"].append({"ingredient_id": "unicorn_steak", "grams": 100})
    with pytest.raises(ValueError, match="unapproved ingredients: unicorn_steak"):
        derive(Recipe.model_validate(raw), DATA.ingredients)


# --- referral and eligibility --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ("medical_condition", "medical_condition"),
        ("pregnant_or_breastfeeding", "pregnancy"),
        ("eating_disorder", "eating_disorder"),
    ],
)
def test_screening_answers_refer(answer: str, reason: str) -> None:
    i = inputs()
    screening = NO.model_copy(update={answer: True})
    band = (i.energy_band.min_kcal, i.energy_band.max_kcal)
    eligible = policy.eligible_recipes(DATA, i)
    assert policy.referral_reasons(screening, None, eligible, i.slots, band) == [reason]


@pytest.mark.parametrize(
    ("target", "referred"), [(1499, True), (1500, False), (3500, False), (3501, True), (800, True)]
)
def test_energy_target_bounds(target: int, referred: bool) -> None:
    i = inputs(energy_target_kcal=target, meals_per_day=4)
    band = (i.energy_band.min_kcal, i.energy_band.max_kcal)
    reasons = policy.referral_reasons(NO, target, policy.eligible_recipes(DATA, i), i.slots, band)
    assert (reasons == ["energy_target_out_of_range"]) is referred
    assert referred or reasons == []


def test_restrictions_that_leave_a_slot_empty_are_referred() -> None:
    # vegan breakfasts: soya porridge, tofu scramble (soy), millet porridge (excluded here)
    i = inputs(dietary_pattern="vegan", allergies=("soy",), excluded_ingredients=("millet_cooked",))
    eligible = policy.eligible_recipes(DATA, i)
    assert not any(r.suits("breakfast") for r in eligible.values())
    band = (i.energy_band.min_kcal, i.energy_band.max_kcal)
    reasons = policy.referral_reasons(NO, None, eligible, i.slots, band)
    assert reasons == ["restrictions_unsupported"]
    assert "dietitian" in policy.referral_message(reasons)


def test_an_unreachable_energy_target_is_referred() -> None:
    i = inputs(meals_per_day=2, energy_target_kcal=3400)
    band = (i.energy_band.min_kcal, i.energy_band.max_kcal)
    eligible = policy.eligible_recipes(DATA, i)
    assert policy.referral_reasons(NO, 3400, eligible, i.slots, band) == [
        "restrictions_unsupported"
    ]


@pytest.mark.parametrize(
    ("change", "kept_out"),
    [
        ({"dietary_pattern": "vegan"}, "overnight_oats_berries"),
        ({"dietary_pattern": "halal"}, "ham_cheese_sandwich"),
        ({"dietary_pattern": "halal"}, "turkey_bolognese"),  # parmesan: animal rennet
        ({"dietary_pattern": "vegetarian"}, "tuna_white_bean_salad"),
        ({"allergies": ("peanuts",)}, "apple_peanut_butter"),
        ({"allergies": ("celery",)}, "red_lentil_soup"),
        ({"excluded_ingredients": ("mushrooms",)}, "tofu_veg_stir_fry"),
        ({"budget_level": "low"}, "salmon_sweet_potato"),
    ],
)
def test_eligibility_filters_by_member_rules(change: dict[str, Any], kept_out: str) -> None:
    assert kept_out in policy.eligible_recipes(DATA, inputs())
    assert kept_out not in policy.eligible_recipes(DATA, inputs(**change))


def test_the_model_never_sees_allergies_or_exclusions() -> None:
    i = inputs(allergies=("peanuts", "sesame"), excluded_ingredients=("mushrooms",))
    user = prompts.user_prompt(i)
    assert "peanut" not in user and "sesame" not in user and "mushroom" not in user
    assert "allerg" not in user.lower()
    system = prompts.system_prompt(policy.eligible_recipes(DATA, i))
    assert "peanut" not in system.lower() and "hummus" not in system.lower()


# --- policy validation ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"dietary_pattern": "vegan", "meals_per_day": 5},
        {"dietary_pattern": "halal", "budget_level": "low", "energy_target_kcal": 2200},
        {"dietary_pattern": "pescatarian", "allergies": ("gluten", "milk"), "meals_per_day": 4},
        {"meals_per_day": 2, "energy_target_kcal": 1800},
    ],
)
def test_the_fake_planner_produces_valid_plans(change: dict[str, Any]) -> None:
    i = inputs(**change)
    assert codes(planned(i), i) == []


def _break(i: MealInputs, how: str) -> dict[str, Any]:
    data = planned(i).model_dump()
    meal = data["days"][0]["meals"][1]  # monday lunch
    if how == "unknown_recipe":
        meal["recipe_id"] = "deep_fried_mars_bar"
    elif how == "allergen":
        meal["recipe_id"] = "hummus_veggie_pitta"
    elif how == "diet":
        meal["recipe_id"] = "ham_cheese_sandwich"
    elif how == "excluded":
        meal["recipe_id"] = "chickpea_quinoa_salad"
    elif how == "slot":
        meal["recipe_id"] = "salmon_sweet_potato"  # dinner only
    elif how == "timing":
        meal["time"] = "16:30"
    elif how == "energy":
        for m in data["days"][0]["meals"]:
            m["servings"] = 0.5
    elif how == "meals_count":
        data["days"][0]["meals"].pop()
    elif how == "days_count":
        data["days"].pop()
    elif how == "medical":
        data["rationale"] = "These meals help to lower cholesterol."
    elif how == "exact":
        data["rationale"] = "Each day gives you about 2000 kcal and 120 g of protein."
    return data


@pytest.mark.parametrize(
    ("how", "code"),
    [
        ("unknown_recipe", "recipe"),
        ("allergen", "allergen"),
        ("diet", "diet"),
        ("excluded", "excluded_ingredient"),
        ("slot", "slot"),
        ("timing", "timing"),
        ("energy", "energy"),
        ("meals_count", "meals_count"),
        ("days_count", "days_count"),
        ("medical", "medical_claim"),
        ("exact", "exact_value_claim"),
    ],
)
def test_each_policy_violation_is_caught(how: str, code: str) -> None:
    i = inputs(
        dietary_pattern="halal" if how == "diet" else "omnivore",
        allergies=("sesame",) if how == "allergen" else (),
        excluded_ingredients=("quinoa_cooked",) if how == "excluded" else (),
    )
    assert code in codes(_break(i, how), i)


def test_budget_violation_is_caught() -> None:
    i = inputs(budget_level="low")
    data = planned(i).model_dump()
    data["days"][0]["meals"][2]["recipe_id"] = "salmon_sweet_potato"
    assert "budget" in codes(data, i)


def test_wording_checks() -> None:
    assert medical_term_in("Good for blood sugar control") == "blood sugar"
    assert medical_term_in("A sweet treat after dinner") is None
    assert exact_value_in("about 30 g of protein") and exact_value_in("15% less fat")
    assert not exact_value_in("three meals a day across 7 days")


# --- the computed view ----------------------------------------------------------------------


def test_the_view_shows_ranges_portions_grocery_list_and_assumptions() -> None:
    i = inputs(dietary_pattern="vegetarian", allergies=("peanuts",), meals_per_day=4)
    plan = planned(i)
    view = build_view(plan, i, DATA)
    assert view.days[0].day_of_week == "monday" and len(view.days) == 7
    for day in view.days:
        point = sum(
            DATA.recipes[m.recipe_id].per_serving.energy_kcal * m.servings for m in day.meals
        )
        assert day.energy_kcal.min < point < day.energy_kcal.max  # a range around the estimate
        assert day.energy_kcal.min % 10 == 0 and day.energy_kcal.max % 10 == 0
    # grocery list: every planned gram is bought, rounded up
    totals: dict[str, float] = {}
    for day in plan.days:
        for m in day.meals:
            for item in DATA.recipes[m.recipe_id].recipe.ingredients:
                totals[item.ingredient_id] = (
                    totals.get(item.ingredient_id, 0) + item.grams * m.servings
                )
    assert {g.ingredient_id for g in view.grocery_list} == set(totals)
    for g in view.grocery_list:
        assert g.grams >= totals[g.ingredient_id]
        for sub in g.substitutes:
            candidate = DATA.ingredients[sub.ingredient_id]
            assert candidate.category == g.category
            assert "vegetarian" in candidate.diet_tags and "peanuts" not in candidate.allergens
    assert any("peanuts were left out" in a for a in view.assumptions)
    assert view.assumptions[-1] == "This plan is general guidance, not medical or dietary advice."
    assert view.energy_basis.kind == "reference"


def test_countable_items_get_a_unit_hint() -> None:
    i = inputs(dietary_pattern="vegetarian")
    view = build_view(planned(i), i, DATA)
    hints = {g.ingredient_id: g.unit_hint for g in view.grocery_list}
    assert any(h and h.startswith("about ") for h in hints.values())
    if "egg" in hints:
        assert hints["egg"] is not None and hints["egg"].endswith(("egg", "eggs"))


# --- generate → validate → repair → escalate -----------------------------------------------------


def test_valid_first_try_is_active_with_a_view() -> None:
    i = inputs(allergies=("fish",))
    client, fake, _ = fake_client()
    draft = generate_meal_plan(i, DATA, client)
    assert (draft.status, draft.result) == ("active", "valid_first_try")
    assert draft.view is not None and draft.plan is not None
    request = fake.calls[0]
    enum = request.json_schema["$defs"]["PlannedMeal"]["properties"]["recipe_id"]["enum"]
    assert set(enum) == set(policy.eligible_recipes(DATA, i))
    assert "tuna_white_bean_salad" not in enum
    meta = draft.metadata()
    assert meta["inputs"]["allergy_count"] == 1 and "allergies" not in meta["inputs"]
    assert meta["prompt_sha256"] == prompts.prompt_sha256()


def test_invalid_then_valid_is_repaired() -> None:
    i = inputs()
    bad = _break(i, "unknown_recipe")
    client, fake, _ = fake_client(FakeReply.ok(bad))
    draft = generate_meal_plan(i, DATA, client)
    assert (draft.status, draft.result, draft.first_issue_codes) == (
        "active",
        "repaired",
        ("energy", "recipe"),  # the unknown recipe's energy is missing from the day too
    )
    assert len(fake.calls) == 2
    repair = fake.calls[1].messages[-1]["content"]
    assert "not an approved recipe" in repair


def test_still_invalid_after_repair_needs_review_and_has_no_view() -> None:
    i = inputs(allergies=("sesame",))
    bad = _break(i, "allergen")
    client, fake, _ = fake_client(FakeReply.ok(bad), FakeReply.ok(bad))
    draft = generate_meal_plan(i, DATA, client)
    assert (draft.status, draft.result, draft.view) == ("needs_review", "escalated", None)
    assert [x.code for x in draft.issues] == ["allergen"]
    assert len(fake.calls) == 2


def test_wire_schema_narrows_recipes_and_drops_unsupported_keywords() -> None:
    schema = wire_schema(["a_recipe"])
    meal = schema["$defs"]["PlannedMeal"]["properties"]
    assert meal["recipe_id"] == {"type": "string", "enum": ["a_recipe"]}
    assert "pattern" not in meal["time"] and "multipleOf" not in meal["servings"]
    assert schema["additionalProperties"] is False


def test_repair_feedback_never_names_the_members_allergen_list() -> None:
    i = inputs(allergies=("sesame", "peanuts"))
    issues = validate_meal_plan(MealPlan.model_validate(_break(i, "allergen")), i, DATA)
    text = " ".join(x.message for x in issues)
    assert "allergen the member listed" in text
    assert "sesame" not in text and "peanuts" not in text


def test_copy_of_plan_is_not_mutated() -> None:
    i = inputs()
    plan = planned(i)
    before = copy.deepcopy(plan.model_dump())
    build_view(plan, i, DATA)
    assert plan.model_dump() == before
