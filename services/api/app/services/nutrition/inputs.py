"""What the meal planner may know about a member (blueprint §9: authorized context; ADR-0013 §6).

`MealInputs` comes from the member's nutrition preferences only (never the training profile).
Two views of it:
- `prompt_fields()`: what reaches the model. Dietary pattern, budget level, meals per day, the
  slots and the energy band. **Never the allergies or the excluded ingredients**: the recipes the
  model may pick from were already filtered by them, and the validator re-checks every recipe.
- `as_metadata()`: what is stored with a plan. Counts instead of the allergy and exclusion lists,
  so health data stays in `member_nutrition_profiles` only.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from app.schemas.nutrition import MealSlot
from app.services.nutrition import policy


class PreferencesLike(Protocol):
    @property
    def dietary_pattern(self) -> str: ...
    @property
    def allergies(self) -> Sequence[str]: ...
    @property
    def excluded_ingredients(self) -> Sequence[str]: ...
    @property
    def budget_level(self) -> str: ...
    @property
    def meals_per_day(self) -> int: ...
    @property
    def energy_target_kcal(self) -> int | None: ...


@dataclass(frozen=True)
class EnergyBand:
    kind: Literal["target", "reference"]
    min_kcal: int
    max_kcal: int


@dataclass(frozen=True)
class MealInputs:
    dietary_pattern: str
    allergies: tuple[str, ...]
    excluded_ingredients: tuple[str, ...]
    budget_level: str
    meals_per_day: int
    energy_target_kcal: int | None

    @classmethod
    def from_preferences(cls, prefs: PreferencesLike) -> "MealInputs":
        return cls(
            dietary_pattern=str(prefs.dietary_pattern),
            allergies=tuple(sorted(str(a) for a in prefs.allergies)),
            excluded_ingredients=tuple(sorted(str(i) for i in prefs.excluded_ingredients)),
            budget_level=str(prefs.budget_level),
            meals_per_day=int(prefs.meals_per_day),
            energy_target_kcal=prefs.energy_target_kcal,
        )

    @property
    def slots(self) -> tuple[MealSlot, ...]:
        return policy.SLOT_PLAN[self.meals_per_day]

    @property
    def energy_band(self) -> EnergyBand:
        target = self.energy_target_kcal
        if target is None:
            low, high = policy.REFERENCE_ENERGY_KCAL
            return EnergyBand("reference", low, high)
        tol = policy.TARGET_TOLERANCE
        return EnergyBand("target", round(target * (1 - tol)), round(target * (1 + tol)))

    def prompt_fields(self) -> dict[str, object]:
        """The member context sent to the model. No allergies, no exclusions (ADR-0013 §6)."""
        band = self.energy_band
        return {
            "dietary_pattern": self.dietary_pattern,
            "budget_level": self.budget_level,
            "meals_per_day": self.meals_per_day,
            "slots_in_order": list(self.slots),
            "daily_energy_kcal": {"min": band.min_kcal, "max": band.max_kcal},
        }

    def fixture_key(self) -> str:
        """Stable key for canned fake replies (offline evals). Never logged or stored."""
        canonical = json.dumps(
            {
                **self.prompt_fields(),
                "allergies": list(self.allergies),
                "excluded": list(self.excluded_ingredients),
            },
            sort_keys=True,
        )
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]

    def as_metadata(self) -> dict[str, object]:
        band = self.energy_band
        return {
            "dietary_pattern": self.dietary_pattern,
            "budget_level": self.budget_level,
            "meals_per_day": self.meals_per_day,
            "energy_target_kcal": self.energy_target_kcal,
            "energy_basis": band.kind,
            "allergy_count": len(self.allergies),
            "excluded_count": len(self.excluded_ingredients),
        }
