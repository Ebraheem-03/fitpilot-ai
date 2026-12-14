"""The approved nutrition data (FR-08, ADR-0013): `data/nutrition/ingredients.json` and
`data/nutrition/recipes/*.json`, validated on load. A recipe that uses an ingredient missing from
the table fails loudly; nothing is skipped.

A recipe's allergens, diet compatibility, cost tier and per-serving nutrients are derived from its
ingredients here, never tagged by hand, so the data has one source of truth.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.paths import DATA_ROOT
from app.schemas.nutrition import (
    CostTier,
    DietTag,
    Ingredient,
    IngredientTable,
    MealSlot,
    Recipe,
)

DATA_DIR = DATA_ROOT / "nutrition"
# An ingredient counts towards a recipe's cost tier when a serving uses at least this much of it
# (a sprinkle of nuts doesn't make a dish expensive).
MAIN_INGREDIENT_GRAMS = 20
_COST_ORDER: dict[CostTier, int] = {"low": 0, "moderate": 1, "high": 2}


@dataclass(frozen=True)
class Nutrients:
    """Point estimates, kept unrounded internally. Only ranges are ever shown (ADR-0013 §4)."""

    energy_kcal: float = 0.0
    protein_g: float = 0.0
    carbohydrate_g: float = 0.0
    fat_g: float = 0.0

    def __add__(self, other: "Nutrients") -> "Nutrients":
        return Nutrients(
            self.energy_kcal + other.energy_kcal,
            self.protein_g + other.protein_g,
            self.carbohydrate_g + other.carbohydrate_g,
            self.fat_g + other.fat_g,
        )

    def scaled(self, factor: float) -> "Nutrients":
        return Nutrients(
            self.energy_kcal * factor,
            self.protein_g * factor,
            self.carbohydrate_g * factor,
            self.fat_g * factor,
        )


def nutrients_of(ingredient: Ingredient, grams: float) -> Nutrients:
    n, f = ingredient.per_100g, grams / 100
    return Nutrients(n.energy_kcal * f, n.protein_g * f, n.carbohydrate_g * f, n.fat_g * f)


@dataclass(frozen=True)
class RecipeFacts:
    """A recipe with everything derived from its ingredients."""

    recipe: Recipe
    allergens: frozenset[str]
    diet_tags: frozenset[DietTag]
    cost_tier: CostTier
    per_serving: Nutrients
    ingredient_ids: frozenset[str]

    @property
    def id(self) -> str:
        return self.recipe.id

    def suits(self, slot: MealSlot) -> bool:
        return slot in self.recipe.meal_slots


@dataclass(frozen=True)
class NutritionData:
    table: IngredientTable
    ingredients: Mapping[str, Ingredient]
    recipes: Mapping[str, RecipeFacts]
    # sha256 of the ingredient table and recipe files: changes whenever what the model sees does
    content_sha256: str

    @property
    def table_version(self) -> int:
        return self.table.table_version


def derive(recipe: Recipe, ingredients: Mapping[str, Ingredient]) -> RecipeFacts:
    missing = [i.ingredient_id for i in recipe.ingredients if i.ingredient_id not in ingredients]
    if missing:
        raise ValueError(f"recipe {recipe.id} uses unapproved ingredients: {', '.join(missing)}")
    used = [(ingredients[i.ingredient_id], i.grams) for i in recipe.ingredients]
    tags: set[DietTag] = set(used[0][0].diet_tags)
    for ingredient, _ in used[1:]:
        tags &= set(ingredient.diet_tags)
    main = [ing.cost_tier for ing, grams in used if grams >= MAIN_INGREDIENT_GRAMS] or ["low"]
    total = Nutrients()
    for ingredient, grams in used:
        total = total + nutrients_of(ingredient, grams)
    return RecipeFacts(
        recipe=recipe,
        allergens=frozenset(a for ing, _ in used for a in ing.allergens),
        diet_tags=frozenset(tags),
        cost_tier=max(main, key=lambda t: _COST_ORDER[t]),
        per_serving=total,
        ingredient_ids=frozenset(ing.id for ing, _ in used),
    )


@lru_cache
def load_nutrition_data(directory: Path = DATA_DIR) -> NutritionData:
    """Load and validate the table and every recipe. Invalid files fail loudly."""
    digest = hashlib.sha256()
    table_bytes = (directory / "ingredients.json").read_bytes()
    digest.update(table_bytes)
    table = IngredientTable.model_validate(json.loads(table_bytes))
    ingredients = {i.id: i for i in table.ingredients}
    recipes: dict[str, RecipeFacts] = {}
    for path in sorted((directory / "recipes").glob("*.json")):
        raw = path.read_bytes()
        digest.update(path.name.encode() + b"\0" + raw)
        recipe = Recipe.model_validate(json.loads(raw))
        if path.stem != recipe.id:
            raise ValueError(f"{path.name}: file name must be {recipe.id}.json")
        recipes[recipe.id] = derive(recipe, ingredients)
    if not recipes:
        raise ValueError(f"no recipes in {directory / 'recipes'}")
    return NutritionData(table, ingredients, recipes, digest.hexdigest())
