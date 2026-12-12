"""A rule-based stand-in for the model when `LLM_PROVIDER=fake` (local dev, web e2e, CI).

Registered with the fake provider for the `meal_plan` schema. It reads only what the real model
gets: the `recipe_id` enum in the wire schema and the preferences JSON in the user message
(prompt `meal-v1`). Per-serving energy comes from the same approved table the prompt shows. It
builds a deterministic week that passes validation whenever the recipes allow one.
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

from app.schemas.nutrition import MealPlan, MealPlanDay, MealSlot, PlannedMeal
from app.schemas.plan import DAYS_OF_WEEK
from app.services.llm import CompletionRequest, FakeReply, ProviderResponse, register_responder
from app.services.nutrition.data import NutritionData, RecipeFacts, load_nutrition_data

MARKER = "Member preferences:"
STEP = 0.25
MAIN_TIMES: dict[str, str] = {"breakfast": "07:30", "lunch": "12:30", "dinner": "19:00"}


def _preferences(request: CompletionRequest) -> dict[str, Any]:
    user = next(m["content"] for m in reversed(request.messages) if m["role"] == "user")
    if MARKER not in user:  # a repair turn: the preferences are in the first user message
        user = next(m["content"] for m in request.messages if m["role"] == "user")
    prefs: dict[str, Any] = json.loads(user.split(MARKER, 1)[1])
    return prefs


def _times(slots: Sequence[MealSlot]) -> list[str]:
    lunch = slots.index("lunch") if "lunch" in slots else len(slots)
    return [
        MAIN_TIMES[s] if s != "snack" else ("10:00" if i < lunch else "16:00")
        for i, s in enumerate(slots)
    ]


def _servings(recipes: list[RecipeFacts], low: float, high: float) -> list[float]:
    base = sum(r.per_serving.energy_kcal for r in recipes)
    factor = (low + high) / 2 / base
    servings = [min(2.0, max(0.5, round(factor / STEP) * STEP)) for _ in recipes]

    def energy() -> float:
        return sum(r.per_serving.energy_kcal * s for r, s in zip(recipes, servings, strict=True))

    for _ in range(60):
        total = energy()
        if low <= total <= high:
            break
        up = total < low
        movable = [i for i, s in enumerate(servings) if (s < 2.0 if up else s > 0.5)]
        if not movable:
            break
        i = max(movable, key=lambda j: recipes[j].per_serving.energy_kcal)
        servings[i] += STEP if up else -STEP
    return servings


def _energy(recipe: RecipeFacts) -> float:
    return recipe.per_serving.energy_kcal


def _pick(
    pool: list[RecipeFacts],
    slots: Sequence[MealSlot],
    choose: Callable[..., RecipeFacts],
) -> list[RecipeFacts]:
    chosen: list[RecipeFacts] = []
    for k, slot in enumerate(slots):
        candidates = [r for r in pool if r.suits(slot) and r not in chosen]
        if not candidates:
            candidates = [r for r in pool if r not in chosen] or pool
        chosen.append(choose(candidates, k))
    return chosen


def build_meal_plan(
    recipe_ids: Sequence[str],
    slots: Sequence[MealSlot],
    energy_min: float,
    energy_max: float,
    data: NutritionData,
    pattern: str = "omnivore",
) -> MealPlan:
    pool = [data.recipes[r] for r in recipe_ids]
    times = _times(slots)
    days = []
    for d, day in enumerate(DAYS_OF_WEEK):
        chosen = _pick(pool, slots, lambda c, k, d=d: c[(d + k) % len(c)])
        servings = _servings(chosen, energy_min, energy_max)
        total = sum(r.per_serving.energy_kcal * s for r, s in zip(chosen, servings, strict=True))
        if not energy_min <= total <= energy_max:
            # rotation missed the band: take the most (or least) energy-dense recipes instead
            pick = max if total < energy_min else min
            chosen = _pick(pool, slots, lambda c, _k, pick=pick: pick(c, key=_energy))
            servings = _servings(chosen, energy_min, energy_max)
        days.append(
            MealPlanDay(
                day_of_week=day,
                meals=[
                    PlannedMeal(slot=slot, time=t, recipe_id=r.id, servings=s)
                    for slot, t, r, s in zip(slots, times, chosen, servings, strict=True)
                ],
            )
        )
    kind = "" if pattern == "omnivore" else f"{pattern} "
    return MealPlan(
        days=days,
        rationale=(
            f"A varied week of approved {kind}recipes with {_words(len(slots))} meals a day, "
            "chosen to fit your budget and portioned to your daily energy range."
        ),
    )


def _words(n: int) -> str:
    return {2: "two", 3: "three", 4: "four", 5: "five"}.get(n, "several")


def respond(request: CompletionRequest) -> ProviderResponse:
    ids = request.json_schema["$defs"]["PlannedMeal"]["properties"]["recipe_id"]["enum"]
    prefs = _preferences(request)
    energy = prefs["daily_energy_kcal"]
    plan = build_meal_plan(
        list(ids),
        prefs["slots_in_order"],
        float(energy["min"]),
        float(energy["max"]),
        load_nutrition_data(),
        str(prefs["dietary_pattern"]),
    )
    reply: ProviderResponse = FakeReply.ok(plan)
    return reply


register_responder("meal_plan", respond)
