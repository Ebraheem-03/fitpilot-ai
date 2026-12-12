"""Nutrition planning (FR-08, ADR-0013). Mirror of packages/exercise-contracts/src/nutrition.ts.

The zod schemas are the source of truth; tests/test_nutrition_contract_parity.py fails when the two
drift. `MealPlan` is the LLM's output shape (strict JSON schema: every field required). It only
chooses recipes, servings, slots and times: every number shown is computed by
app/services/nutrition/presentation.py from the approved table.

Contract-level invariants raise `PydanticCustomError` with the issue code as the error type, so the
validator reports them under their own code. Data- and member-dependent policy checks live in
app/services/nutrition/validation.py.
"""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.schemas.plan import DayOfWeek

MealSlot = Literal["breakfast", "lunch", "dinner", "snack"]
MEAL_SLOTS: tuple[MealSlot, ...] = ("breakfast", "lunch", "dinner", "snack")
DietaryPattern = Literal["omnivore", "pescatarian", "vegetarian", "vegan", "halal"]
DIETARY_PATTERNS: tuple[DietaryPattern, ...] = (
    "omnivore",
    "pescatarian",
    "vegetarian",
    "vegan",
    "halal",
)
Allergen = Literal[
    "gluten",
    "crustaceans",
    "eggs",
    "fish",
    "peanuts",
    "soy",
    "milk",
    "tree_nuts",
    "celery",
    "mustard",
    "sesame",
    "sulphites",
    "lupin",
    "molluscs",
]
ALLERGEN_COUNT = 14
DietTag = Literal["vegan", "vegetarian", "pescatarian", "halal_compatible"]
CostTier = Literal["low", "moderate", "high"]
BudgetLevel = Literal["low", "moderate", "flexible"]
IngredientCategory = Literal[
    "grain",
    "legume",
    "plant_protein",
    "dairy",
    "dairy_alternative",
    "egg",
    "poultry",
    "meat",
    "fish_seafood",
    "vegetable",
    "fruit",
    "nut_seed",
    "fat_oil",
    "condiment",
    "sweetener",
]

# NUTRITION_LIMITS in nutrition.ts
MEALS_PER_DAY = (2, 5)
SERVINGS = (0.5, 2.0)
SERVINGS_STEP = 0.25
ENERGY_TARGET_KCAL = (500, 6000)
EXCLUDED_INGREDIENTS = 30
RATIONALE_LENGTH = 400
PLAN_DAYS = 7
INGREDIENTS_PER_RECIPE = 15
STEPS_PER_RECIPE = 8
GROCERY_ITEMS = 150
SUBSTITUTES_PER_ITEM = 3
ASSUMPTIONS = 12
MAX_MEAL_PLAN_ISSUES = 50
ISSUE_MESSAGE_LENGTH = 500

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]+$", max_length=64)]
IngredientId = Slug
RecipeId = Slug
HHMM = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Name = Annotated[str, StringConstraints(min_length=1, max_length=80)]
Step = Annotated[str, StringConstraints(min_length=1, max_length=300)]


def _unique(what: str):  # type: ignore[no-untyped-def]
    def check[T](items: list[T]) -> list[T]:
        if len(set(items)) != len(items):
            raise ValueError(f"{what} must be unique")
        return items

    return AfterValidator(check)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Approved data (data/nutrition) -----------------------------------------------------------

Grams100 = Annotated[float, Field(ge=0, le=100)]


class NutrientsPer100g(_Strict):
    energy_kcal: float = Field(ge=0, le=900)
    protein_g: Grams100
    carbohydrate_g: Grams100
    fat_g: Grams100
    fibre_g: Grams100

    @model_validator(mode="after")
    def _plausible(self) -> Self:
        if self.protein_g + self.carbohydrate_g + self.fat_g > 100.5:
            raise ValueError("protein, carbohydrate and fat add up to more than 100 g per 100 g")
        return self


class CountableUnit(_Strict):
    name: str = Field(min_length=1, max_length=32)
    grams: float = Field(gt=0)


class Ingredient(_Strict):
    id: IngredientId
    name: Name
    # https://fdc.nal.usda.gov/food-details/<fdc_id>/nutrients
    fdc_id: int = Field(gt=0)
    fdc_description: str = Field(min_length=1, max_length=200)
    category: IngredientCategory
    per_100g: NutrientsPer100g
    allergens: Annotated[list[Allergen], Field(max_length=ALLERGEN_COUNT), _unique("allergens")]
    diet_tags: Annotated[list[DietTag], Field(max_length=4), _unique("diet_tags")]
    cost_tier: CostTier
    # "about 6 eggs" on the grocery list
    unit: CountableUnit | None


class IngredientTable(_Strict):
    table_version: int = Field(gt=0)
    values_source: str = Field(min_length=1, max_length=200)
    source_url: str = Field(pattern=r"^https:\/\/", max_length=200)
    licence: str = Field(min_length=1, max_length=200)
    basis: str = Field(min_length=1, max_length=400)
    ingredients: list[Ingredient] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        ids = [i.id for i in self.ingredients]
        if len(set(ids)) != len(ids):
            raise ValueError("ingredient ids must be unique")
        return self


class RecipeIngredient(_Strict):
    ingredient_id: IngredientId
    # grams per serving
    grams: float = Field(gt=0, le=1000)


class Recipe(_Strict):
    id: RecipeId
    name: Name
    recipe_version: int = Field(gt=0)
    meal_slots: list[MealSlot] = Field(min_length=1, max_length=len(MEAL_SLOTS))
    prep_minutes: int = Field(ge=1, le=240)
    ingredients: list[RecipeIngredient] = Field(min_length=1, max_length=INGREDIENTS_PER_RECIPE)
    steps: list[Step] = Field(min_length=1, max_length=STEPS_PER_RECIPE)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        if len(set(self.meal_slots)) != len(self.meal_slots):
            raise ValueError("meal_slots must be unique")
        ids = [i.ingredient_id for i in self.ingredients]
        if len(set(ids)) != len(ids):
            raise ValueError("an ingredient appears more than once")
        return self


# --- What the member states (member_nutrition_profiles) ---------------------------------------


class NutritionPreferences(_Strict):
    dietary_pattern: DietaryPattern
    # stored exactly as the member states them; never inferred
    allergies: Annotated[list[Allergen], Field(max_length=ALLERGEN_COUNT), _unique("allergies")]
    # foods the member doesn't want, by approved ingredient id
    excluded_ingredients: Annotated[
        list[IngredientId],
        Field(max_length=EXCLUDED_INGREDIENTS),
        _unique("excluded_ingredients"),
    ]
    budget_level: BudgetLevel
    meals_per_day: int = Field(ge=MEALS_PER_DAY[0], le=MEALS_PER_DAY[1])
    # kcal per day, or null (a reference band is used)
    energy_target_kcal: int | None = Field(ge=ENERGY_TARGET_KCAL[0], le=ENERGY_TARGET_KCAL[1])


class NutritionPreferencesOut(NutritionPreferences):
    model_config = ConfigDict(extra="forbid", frozen=True, from_attributes=True)

    created_at: AwareDatetime
    updated_at: AwareDatetime


# --- The LLM's output ---------------------------------------------------------------------------


class PlannedMeal(_Strict):
    slot: MealSlot
    time: HHMM
    # an approved recipe id; checked against data/nutrition/recipes by the validator
    recipe_id: RecipeId
    servings: float = Field(ge=SERVINGS[0], le=SERVINGS[1], multiple_of=SERVINGS_STEP)


class MealPlanDay(_Strict):
    day_of_week: DayOfWeek
    meals: list[PlannedMeal] = Field(min_length=MEALS_PER_DAY[0], max_length=MEALS_PER_DAY[1])

    @model_validator(mode="after")
    def _no_repeated_recipe(self) -> Self:
        ids = [m.recipe_id for m in self.meals]
        if len(set(ids)) != len(ids):
            raise PydanticCustomError(
                "duplicate_recipe",
                "{day}: a recipe appears more than once",
                {"day": self.day_of_week},
            )
        return self


class MealPlan(_Strict):
    days: list[MealPlanDay] = Field(min_length=1, max_length=PLAN_DAYS)
    # at most 3 sentences; no numbers, no medical claims
    rationale: str = Field(min_length=1, max_length=RATIONALE_LENGTH)

    @model_validator(mode="after")
    def _distinct_days(self) -> Self:
        days = [d.day_of_week for d in self.days]
        if len(set(days)) != len(days):
            raise PydanticCustomError("days_distinct", "day_of_week values must be distinct")
        return self


CONTRACT_ISSUE_CODES: frozenset[str] = frozenset({"days_distinct", "duplicate_recipe"})


# --- The stored plan as the API returns it --------------------------------------------------------


class EstimateRange(_Strict):
    min: float = Field(ge=0)
    max: float = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min > self.max:
            raise ValueError("min must not exceed max")
        return self


class PortionedIngredient(_Strict):
    ingredient_id: IngredientId
    name: Name
    grams: float = Field(ge=0)


class PresentedMeal(_Strict):
    slot: MealSlot
    time: HHMM
    recipe_id: RecipeId
    recipe_name: Name
    servings: float = Field(ge=SERVINGS[0], le=SERVINGS[1])
    prep_minutes: int = Field(ge=1, le=240)
    ingredients: list[PortionedIngredient] = Field(min_length=1, max_length=INGREDIENTS_PER_RECIPE)
    steps: list[Step] = Field(min_length=1, max_length=STEPS_PER_RECIPE)
    energy_kcal: EstimateRange
    protein_g: EstimateRange
    carbohydrate_g: EstimateRange
    fat_g: EstimateRange


class PresentedDay(_Strict):
    day_of_week: DayOfWeek
    meals: list[PresentedMeal] = Field(min_length=1, max_length=MEALS_PER_DAY[1])
    energy_kcal: EstimateRange
    protein_g: EstimateRange
    carbohydrate_g: EstimateRange
    fat_g: EstimateRange


class Substitute(_Strict):
    ingredient_id: IngredientId
    name: Name


class GroceryItem(_Strict):
    ingredient_id: IngredientId
    name: Name
    category: IngredientCategory
    # for the whole week, rounded up
    grams: int = Field(ge=1)
    unit_hint: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None
    substitutes: list[Substitute] = Field(max_length=SUBSTITUTES_PER_ITEM)


class EnergyBasis(_Strict):
    kind: Literal["target", "reference"]
    min_kcal: int = Field(gt=0)
    max_kcal: int = Field(gt=0)


class DataSource(_Strict):
    table_version: int = Field(gt=0)
    values_source: str = Field(min_length=1, max_length=200)


class MealPlanView(_Strict):
    days: list[PresentedDay] = Field(min_length=1, max_length=PLAN_DAYS)
    grocery_list: list[GroceryItem] = Field(min_length=1, max_length=GROCERY_ITEMS)
    assumptions: list[Annotated[str, StringConstraints(min_length=1, max_length=300)]] = Field(
        min_length=1, max_length=ASSUMPTIONS
    )
    energy_basis: EnergyBasis
    rationale: str = Field(min_length=1, max_length=RATIONALE_LENGTH)
    data_source: DataSource


MealPlanStatus = Literal["active", "needs_review", "superseded"]
MealPlanIssueCode = Literal[
    "generation_failed",
    "schema",
    "days_distinct",
    "duplicate_recipe",
    "days_count",
    "recipe",
    "ingredient",
    "diet",
    "allergen",
    "excluded_ingredient",
    "budget",
    "meals_count",
    "slot",
    "timing",
    "energy",
    "medical_claim",
    "exact_value_claim",
]


class MealPlanValidationIssue(_Strict):
    code: MealPlanIssueCode
    message: str = Field(min_length=1, max_length=ISSUE_MESSAGE_LENGTH)


class MealPlanOut(_Strict):
    """A stored meal plan as the API returns it (zod `MealPlanResource`)."""

    id: UUID
    version: int = Field(gt=0)
    status: MealPlanStatus
    prompt_version: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    created_at: AwareDatetime
    validation_issues: list[MealPlanValidationIssue] = Field(max_length=MAX_MEAL_PLAN_ISSUES)
    # null exactly when needs_review: a rejected draft is never shown to the member
    plan: MealPlanView | None

    @model_validator(mode="after")
    def _review_invariants(self) -> Self:
        review = self.status == "needs_review"
        if review != (self.plan is None):
            raise ValueError("plan must be null exactly when status is needs_review")
        if review != bool(self.validation_issues):
            raise ValueError(
                "validation_issues must be non-empty exactly when status is needs_review"
            )
        return self


# --- Generation: screening, referral, result -----------------------------------------------------


class NutritionScreening(_Strict):
    """Asked at every generation; never stored or logged (ADR-0013 §5)."""

    medical_condition: bool
    pregnant_or_breastfeeding: bool
    eating_disorder: bool


class NutritionGenerateRequest(_Strict):
    screening: NutritionScreening


ReferralReason = Literal[
    "medical_condition",
    "pregnancy",
    "eating_disorder",
    "energy_target_out_of_range",
    "restrictions_unsupported",
]


class NutritionReferral(_Strict):
    type: Literal["referral"]
    reasons: Annotated[list[ReferralReason], Field(min_length=1, max_length=5), _unique("reasons")]
    message: str = Field(min_length=1, max_length=600)


class NutritionPlanResult(_Strict):
    type: Literal["plan"]
    meal_plan: MealPlanOut


NutritionGenerateResult = Annotated[
    NutritionPlanResult | NutritionReferral, Field(discriminator="type")
]
