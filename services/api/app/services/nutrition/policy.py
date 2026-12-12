"""Nutrition policy (FR-08, ADR-0013 §5-7): who gets a referral instead of a plan, which recipes a
member may be offered, and the bounds every plan must meet.

The numbers here are **product policy, uncalibrated**: deliberately conservative because the app
knows nothing about the member's body. Changing them is an owner decision (ADR-0013).
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol

from app.schemas.nutrition import SERVINGS, MealSlot, NutritionScreening, ReferralReason
from app.services.nutrition.data import NutritionData, RecipeFacts

# A stated target outside this band is referred, not planned (kcal/day).
SAFE_ENERGY_KCAL = (1500, 3500)
# When the member set no target: a typical adult band (kcal/day). The plan says so.
REFERENCE_ENERGY_KCAL = (1600, 2800)
# A day's estimated energy must be within this fraction of the target.
TARGET_TOLERANCE = 0.10
# Shown ranges: the computed estimate ±15 % (transcription, natural variation, cooking).
UNCERTAINTY = 0.15

# The meals of a day, in order, per meals_per_day. Main slots appear at most once.
SLOT_PLAN: Mapping[int, tuple[MealSlot, ...]] = {
    2: ("lunch", "dinner"),
    3: ("breakfast", "lunch", "dinner"),
    4: ("breakfast", "lunch", "snack", "dinner"),
    5: ("breakfast", "snack", "lunch", "snack", "dinner"),
}
# Allowed times per slot ("HH:MM", inclusive), and the minimum gap between consecutive meals.
SLOT_WINDOWS: Mapping[MealSlot, tuple[str, str]] = {
    "breakfast": ("05:00", "10:30"),
    "lunch": ("11:00", "15:00"),
    "dinner": ("17:00", "22:00"),
    "snack": ("09:00", "21:30"),
}
MIN_GAP_MINUTES = 60

# The diet tag each pattern needs on every ingredient; omnivore needs none.
PATTERN_TAG: Mapping[str, str | None] = {
    "omnivore": None,
    "pescatarian": "pescatarian",
    "vegetarian": "vegetarian",
    "vegan": "vegan",
    "halal": "halal_compatible",
}
# A low budget leaves out recipes whose main ingredients are high-cost.
EXCLUDED_COST_TIERS: Mapping[str, frozenset[str]] = {
    "low": frozenset({"high"}),
    "moderate": frozenset(),
    "flexible": frozenset(),
}

REFERRAL_MESSAGE = (
    "We can't make a meal plan for you here. What you told us needs advice that fits you, "
    "from a qualified professional such as your doctor or a registered dietitian. "
    "Your training plan is not affected."
)
RESTRICTIONS_MESSAGE = (
    "Our approved recipes can't cover every meal under your diet, allergies, excluded foods, "
    "meals per day and energy target yet. A registered dietitian can plan around them with you. "
    "You can also change your preferences and try again."
)


class MemberFoodRules(Protocol):
    @property
    def dietary_pattern(self) -> str: ...
    @property
    def allergies(self) -> tuple[str, ...]: ...
    @property
    def excluded_ingredients(self) -> tuple[str, ...]: ...
    @property
    def budget_level(self) -> str: ...


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def recipe_conflicts(facts: RecipeFacts, member: MemberFoodRules) -> list[tuple[str, str]]:
    """Why this recipe can't be offered to the member: (issue code, detail) pairs. Empty = fits."""
    out: list[tuple[str, str]] = []
    tag = PATTERN_TAG[member.dietary_pattern]
    if tag is not None and tag not in facts.diet_tags:
        out.append(("diet", f"is not {member.dietary_pattern}"))
    # The detail never names the allergen or the food: these messages go back to the model on
    # repair, and the member's allergies and exclusions never leave the API (ADR-0013 §6).
    if set(member.allergies) & facts.allergens:
        out.append(("allergen", "contains an allergen the member listed; use another recipe"))
    if set(member.excluded_ingredients) & facts.ingredient_ids:
        out.append(("excluded_ingredient", "uses a food the member excluded; use another recipe"))
    if facts.cost_tier in EXCLUDED_COST_TIERS[member.budget_level]:
        out.append(("budget", f"is {facts.cost_tier}-cost, over a {member.budget_level} budget"))
    return out


def eligible_recipes(data: NutritionData, member: MemberFoodRules) -> dict[str, RecipeFacts]:
    return {rid: f for rid, f in data.recipes.items() if not recipe_conflicts(f, member)}


def covers(recipes: Iterable[RecipeFacts], slots: Sequence[MealSlot]) -> bool:
    """Can one day's slots be filled with distinct recipes? (a small bipartite matching)"""
    pool = list(recipes)

    def assign(i: int, used: frozenset[str]) -> bool:
        if i == len(slots):
            return True
        return any(
            assign(i + 1, used | {r.id}) for r in pool if r.id not in used and r.suits(slots[i])
        )

    return assign(0, frozenset())


def energy_reachable(
    recipes: Iterable[RecipeFacts], slots: Sequence[MealSlot], band: tuple[int, int]
) -> bool:
    """Could any day reach the energy band with servings in bounds? Optimistic (ignores that a
    recipe can't repeat in a day), so a False is certain and a True still goes to validation."""
    pool = list(recipes)
    lo, hi = SERVINGS
    most = least = 0.0
    for slot in slots:
        kcal = [r.per_serving.energy_kcal for r in pool if r.suits(slot)]
        if not kcal:
            return False
        most += max(kcal) * hi
        least += min(kcal) * lo
    return least <= band[1] and most >= band[0]


def referral_reasons(
    screening: NutritionScreening,
    energy_target_kcal: int | None,
    eligible: Mapping[str, RecipeFacts],
    slots: Sequence[MealSlot],
    band: tuple[int, int],
) -> list[ReferralReason]:
    """Reasons to refer instead of planning, in a stable order. Empty = go ahead."""
    reasons: list[ReferralReason] = []
    if screening.medical_condition:
        reasons.append("medical_condition")
    if screening.pregnant_or_breastfeeding:
        reasons.append("pregnancy")
    if screening.eating_disorder:
        reasons.append("eating_disorder")
    low, high = SAFE_ENERGY_KCAL
    if energy_target_kcal is not None and not low <= energy_target_kcal <= high:
        reasons.append("energy_target_out_of_range")
    if not reasons and not (
        covers(eligible.values(), slots) and energy_reachable(eligible.values(), slots, band)
    ):
        reasons.append("restrictions_unsupported")
    return reasons


def referral_message(reasons: Sequence[ReferralReason]) -> str:
    return (
        RESTRICTIONS_MESSAGE
        if list(reasons) == ["restrictions_unsupported"]
        else (REFERRAL_MESSAGE)
    )
