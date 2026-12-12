"""Everything a member sees in a meal plan, computed from the approved table (FR-08, ADR-0013 §3-4):
portions in grams, energy and macronutrients as ranges, the weekly grocery list, substitutions and
the assumptions behind the plan. The model contributes only its recipe choices and the rationale
(which passed validation).
"""

import math
from collections.abc import Mapping
from typing import get_args

from app.schemas.nutrition import (
    DataSource,
    EnergyBasis,
    EstimateRange,
    GroceryItem,
    Ingredient,
    IngredientCategory,
    MealPlan,
    MealPlanView,
    PortionedIngredient,
    PresentedDay,
    PresentedMeal,
    Substitute,
)
from app.schemas.plan import DAYS_OF_WEEK
from app.services.nutrition import policy
from app.services.nutrition.data import Nutrients, NutritionData
from app.services.nutrition.inputs import MealInputs

ALLERGEN_LABELS: Mapping[str, str] = {
    "gluten": "gluten",
    "crustaceans": "crustaceans",
    "eggs": "eggs",
    "fish": "fish",
    "peanuts": "peanuts",
    "soy": "soya",
    "milk": "milk",
    "tree_nuts": "tree nuts",
    "celery": "celery",
    "mustard": "mustard",
    "sesame": "sesame",
    "sulphites": "sulphites",
    "lupin": "lupin",
    "molluscs": "molluscs",
}


def _range(value: float, step: float) -> EstimateRange:
    low = math.floor(value * (1 - policy.UNCERTAINTY) / step) * step
    high = math.ceil(value * (1 + policy.UNCERTAINTY) / step) * step
    return EstimateRange(min=max(0, low), max=max(0, high))


def _estimates(n: Nutrients) -> dict[str, EstimateRange]:
    return {
        "energy_kcal": _range(n.energy_kcal, 10),
        "protein_g": _range(n.protein_g, 1),
        "carbohydrate_g": _range(n.carbohydrate_g, 1),
        "fat_g": _range(n.fat_g, 1),
    }


def _portion(grams: float) -> float:
    # half grams below 10 g (spices), whole grams above
    return round(grams * 2) / 2 if grams < 10 else float(round(grams))


def _plural(name: str, n: int) -> str:
    if n == 1:
        return name
    if name.endswith(("s", "x", "ch", "sh", "o")):
        return name + "es"
    return name + "s"


def _grocery_grams(total: float) -> int:
    return max(1, math.ceil(total)) if total < 5 else math.ceil(total / 5) * 5


def _fits(candidate: Ingredient, inputs: MealInputs) -> bool:
    tag = policy.PATTERN_TAG[inputs.dietary_pattern]
    return (
        (tag is None or tag in candidate.diet_tags)
        and not set(candidate.allergens) & set(inputs.allergies)
        and candidate.id not in inputs.excluded_ingredients
    )


def substitutes(
    ingredient: Ingredient, inputs: MealInputs, data: NutritionData, limit: int = 3
) -> list[Substitute]:
    """Approved ingredients of the same category that fit the member's diet, allergies and
    exclusions, closest in energy density first."""
    if ingredient.category == "condiment":
        return []  # spices and sauces aren't swapped like-for-like
    kcal = ingredient.per_100g.energy_kcal
    options = [
        c
        for c in data.ingredients.values()
        if c.id != ingredient.id and c.category == ingredient.category and _fits(c, inputs)
    ]
    options.sort(key=lambda c: (abs(c.per_100g.energy_kcal - kcal), c.id))
    return [Substitute(ingredient_id=c.id, name=c.name) for c in options[:limit]]


def assumptions(inputs: MealInputs) -> list[str]:
    band = inputs.energy_band
    out = [
        "Energy and nutrients are estimates calculated from USDA FoodData Central values, shown "
        "as ranges of about ±15 %. Brands, ripeness, cooking and portion size change them.",
    ]
    if band.kind == "target":
        out.append(
            f"Each day aims for about {inputs.energy_target_kcal} kcal, the target you set "
            "(within ±10 %). The app doesn't check whether that target suits you."
        )
    else:
        out.append(
            f"You haven't set an energy target, and the app doesn't know your size, age or "
            f"activity, so each day aims for a typical adult range of {band.min_kcal} to "
            f"{band.max_kcal} kcal. A registered dietitian can give you a personal target."
        )
    out.append(
        "Meat, fish and vegetables are weighed raw. Rice, pasta, grains and beans marked cooked "
        "are weighed cooked."
    )
    if inputs.allergies:
        listed = ", ".join(ALLERGEN_LABELS[a] for a in inputs.allergies)
        out.append(
            f"Recipes containing {listed} were left out, based on what you told us. Always check "
            "labels: products can contain traces."
        )
    else:
        out.append(
            "You told us you have no food allergies. If that changes, update your preferences "
            "before following this plan."
        )
    if inputs.dietary_pattern in ("vegetarian", "halal"):
        out.append("Cheese is assumed to be made with microbial (vegetarian) rennet; check labels.")
    if inputs.dietary_pattern == "halal":
        out.append("Buy halal-certified meat and poultry.")
    if inputs.budget_level == "low":
        out.append(
            "On a low budget, recipes built on high-cost ingredients (such as salmon or prawns) "
            "are left out."
        )
    out.append("This plan is general guidance, not medical or dietary advice.")
    return out


def build_view(plan: MealPlan, inputs: MealInputs, data: NutritionData) -> MealPlanView:
    """The member-facing plan. `plan` must have passed validate_meal_plan."""
    order = {d: i for i, d in enumerate(DAYS_OF_WEEK)}
    totals: dict[str, float] = {}
    days: list[PresentedDay] = []
    for day in sorted(plan.days, key=lambda d: order[d.day_of_week]):
        meals: list[PresentedMeal] = []
        day_total = Nutrients()
        for meal in day.meals:
            facts = data.recipes[meal.recipe_id]
            portions = []
            for item in facts.recipe.ingredients:
                grams = item.grams * meal.servings
                totals[item.ingredient_id] = totals.get(item.ingredient_id, 0.0) + grams
                ingredient = data.ingredients[item.ingredient_id]
                portions.append(
                    PortionedIngredient(
                        ingredient_id=ingredient.id, name=ingredient.name, grams=_portion(grams)
                    )
                )
            n = facts.per_serving.scaled(meal.servings)
            day_total = day_total + n
            meals.append(
                PresentedMeal(
                    slot=meal.slot,
                    time=meal.time,
                    recipe_id=facts.id,
                    recipe_name=facts.recipe.name,
                    servings=meal.servings,
                    prep_minutes=facts.recipe.prep_minutes,
                    ingredients=portions,
                    steps=list(facts.recipe.steps),
                    **_estimates(n),
                )
            )
        days.append(PresentedDay(day_of_week=day.day_of_week, meals=meals, **_estimates(day_total)))

    grocery = []
    categories = get_args(IngredientCategory)
    by_category = sorted(
        totals.items(),
        key=lambda kv: (
            categories.index(data.ingredients[kv[0]].category),
            data.ingredients[kv[0]].name,
        ),
    )
    for ingredient_id, total in by_category:
        ingredient = data.ingredients[ingredient_id]
        hint = None
        if ingredient.unit is not None:
            count = max(1, math.ceil(total / ingredient.unit.grams))
            hint = f"about {count} {_plural(ingredient.unit.name, count)}"
        grocery.append(
            GroceryItem(
                ingredient_id=ingredient.id,
                name=ingredient.name,
                category=ingredient.category,
                grams=_grocery_grams(total),
                unit_hint=hint,
                substitutes=substitutes(ingredient, inputs, data),
            )
        )
    band = inputs.energy_band
    return MealPlanView(
        days=days,
        grocery_list=grocery,
        assumptions=assumptions(inputs),
        energy_basis=EnergyBasis(kind=band.kind, min_kcal=band.min_kcal, max_kcal=band.max_kcal),
        rationale=plan.rationale,
        data_source=DataSource(
            table_version=data.table.table_version, values_source=data.table.values_source
        ),
    )
