"""Policy validation of a parsed MealPlan against the approved data and the member (FR-08,
ADR-0013 §7). Runs before anything is saved or shown; a plan that fails is repaired once, then
saved as `needs_review` (ADR-0004).

The contract (app/schemas/nutrition.py) already guarantees bounds, quarter servings, HH:MM times,
distinct days and no repeated recipe in a day. Messages are ours (never model text), so they are
safe to store, show and send back to the model on repair. They never name the member's allergens
or exclusions to the model beyond the recipe that broke them.
"""

import re
from collections import Counter

from app.schemas.nutrition import MAX_MEAL_PLAN_ISSUES, MealPlan
from app.schemas.plan import DAYS_OF_WEEK
from app.services.llm import ValidationIssue
from app.services.nutrition import policy
from app.services.nutrition.data import NutritionData
from app.services.nutrition.inputs import MealInputs
from app.services.plans.validation import MEDICAL_TERMS

# Medical or therapeutic wording in the rationale (shown to members). Whole words, any case. A
# backstop for the prompt rule, not a classifier: it catches the obvious wording.
NUTRITION_MEDICAL_TERMS: frozenset[str] = MEDICAL_TERMS | frozenset(
    {
        "diabetes",
        "diabetic",
        "cholesterol",
        "hypertension",
        "blood pressure",
        "blood sugar",
        "insulin",
        "disease",
        "diseases",
        "detox",
        "cleanse",
        "therapeutic",
        "therapy",
        "treatment",
        "heal",
        "heals",
        "deficiency",
        "inflammation",
        "anti-inflammatory",
        "immunity",
        "prescribe",
        "prescription",
    }
)
_MEDICAL_RE = re.compile(
    r"\b("
    + "|".join(re.escape(t) for t in sorted(NUTRITION_MEDICAL_TERMS, key=len, reverse=True))
    + r")\b",
    re.IGNORECASE,
)
# A number with a nutrition unit: "2000 kcal", "30 g", "120 grams", "15%". The app shows computed
# ranges only, so the model may not state values (FR-08: no uncertain estimate as exact).
_EXACT_VALUE_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:k?cals?\b|calories\b|kj\b|g\b|grams?\b|mg\b|mcg\b|µg\b|%|per\s?cent\b)",
    re.IGNORECASE,
)


def medical_term_in(text: str) -> str | None:
    match = _MEDICAL_RE.search(text)
    return match.group(1).lower() if match else None


def exact_value_in(text: str) -> bool:
    return _EXACT_VALUE_RE.search(text) is not None


def validate_meal_plan(
    plan: MealPlan, inputs: MealInputs, data: NutritionData
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    days = {d.day_of_week for d in plan.days}
    if days != set(DAYS_OF_WEEK):
        missing = [d for d in DAYS_OF_WEEK if d not in days]
        issues.append(
            ValidationIssue(
                "days_count",
                f"the plan has {len(plan.days)} days; it needs all seven"
                + (f" (missing {', '.join(missing)})" if missing else ""),
            )
        )
    term = medical_term_in(plan.rationale)
    if term is not None:
        issues.append(
            ValidationIssue(
                "medical_claim",
                f"rationale: contains the medical term '{term}'. Don't diagnose, treat or make "
                "health claims; describe the meals only",
            )
        )
    if exact_value_in(plan.rationale):
        issues.append(
            ValidationIssue(
                "exact_value_claim",
                "rationale: states a nutrition number (kcal, grams or a percentage). Leave all "
                "numbers out; the app shows computed ranges",
            )
        )

    band = inputs.energy_band
    want = list(inputs.slots)
    for day in plan.days:
        name = day.day_of_week
        got = [m.slot for m in day.meals]
        if Counter(got) != Counter(want):
            issues.append(
                ValidationIssue(
                    "meals_count",
                    f"{name}: meals must be {', '.join(want)} (in that order); got "
                    f"{', '.join(got)}",
                )
            )
        elif got != want:
            issues.append(
                ValidationIssue("timing", f"{name}: meals must be in the order {', '.join(want)}")
            )
        energy = 0.0
        previous: int | None = None
        for meal in day.meals:
            where = f"{name} {meal.slot} {meal.recipe_id}"
            facts = data.recipes.get(meal.recipe_id)
            if facts is None:
                issues.append(ValidationIssue("recipe", f"{where}: not an approved recipe"))
            else:
                unapproved = [i for i in facts.ingredient_ids if i not in data.ingredients]
                if unapproved:  # unreachable: the loader refuses such recipes
                    issues.append(ValidationIssue("ingredient", f"{where}: unapproved ingredient"))
                for code, detail in policy.recipe_conflicts(facts, inputs):
                    issues.append(ValidationIssue(code, f"{where}: {detail}"))
                if not facts.suits(meal.slot):
                    slots = ", ".join(facts.recipe.meal_slots)
                    issues.append(
                        ValidationIssue("slot", f"{where}: this recipe is for {slots} only")
                    )
                energy += facts.per_serving.energy_kcal * meal.servings
            start, end = policy.SLOT_WINDOWS[meal.slot]
            at = policy.minutes(meal.time)
            if not policy.minutes(start) <= at <= policy.minutes(end):
                issues.append(
                    ValidationIssue("timing", f"{where}: {meal.slot} must be {start}-{end}")
                )
            if previous is not None and at - previous < policy.MIN_GAP_MINUTES:
                issues.append(
                    ValidationIssue(
                        "timing",
                        f"{where}: at least {policy.MIN_GAP_MINUTES} minutes after the meal "
                        "before, in time order",
                    )
                )
            previous = at
        if not band.min_kcal <= energy <= band.max_kcal:
            issues.append(
                ValidationIssue(
                    "energy",
                    f"{name}: about {energy:.0f} kcal from the table's per-serving values; it must "
                    f"be {band.min_kcal}-{band.max_kcal} kcal. Adjust servings",
                )
            )
    return issues[:MAX_MEAL_PLAN_ISSUES]
