import { z } from "zod";
import { DayOfWeek } from "./training-plan";

/**
 * Nutrition planning (FR-08, ADR-0013).
 *
 * - `IngredientTable` / `Recipe`: the approved data in `data/nutrition` (USDA FoodData Central).
 * - `NutritionPreferences`: what the member states about food (stored separately from the
 *   training profile).
 * - `MealPlan`: exactly what the LLM is asked to produce. It only *chooses* recipes, servings,
 *   slots and times; every number shown to the member is computed by the API from the table.
 * - `MealPlanView` / `MealPlanResource`: the stored plan as the API returns it, with energy and
 *   macronutrients as ranges, portions in grams, the grocery list, substitutions and assumptions.
 * - `NutritionGenerateResult`: a plan, or a referral to a qualified professional.
 *
 * What depends on the data and the member (approved recipe, diet, allergens, budget, energy,
 * timing) is the API's policy validation (`services/api/app/services/nutrition/validation.py`).
 */

export const MEAL_SLOTS = ["breakfast", "lunch", "dinner", "snack"] as const;
export const MealSlot = z.enum(MEAL_SLOTS);

/** What the member eats. Each pattern needs the matching diet tag; omnivore needs none. */
export const DIETARY_PATTERNS = [
  "omnivore",
  "pescatarian",
  "vegetarian",
  "vegan",
  "halal",
] as const;
export const DietaryPattern = z.enum(DIETARY_PATTERNS);

/** The EU's 14 allergens (Regulation 1169/2011, Annex II). "gluten" = cereals containing gluten. */
export const ALLERGENS = [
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
] as const;
export const Allergen = z.enum(ALLERGENS);

export const DIET_TAGS = ["vegan", "vegetarian", "pescatarian", "halal_compatible"] as const;
export const DietTag = z.enum(DIET_TAGS);

export const COST_TIERS = ["low", "moderate", "high"] as const;
export const CostTier = z.enum(COST_TIERS);

/** `low` excludes recipes whose main ingredients are high-cost (ADR-0013 §7). */
export const BUDGET_LEVELS = ["low", "moderate", "flexible"] as const;
export const BudgetLevel = z.enum(BUDGET_LEVELS);

export const INGREDIENT_CATEGORIES = [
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
] as const;
export const IngredientCategory = z.enum(INGREDIENT_CATEGORIES);

/** Bounds shared with the prompt and the API mirror. */
export const NUTRITION_LIMITS = {
  mealsPerDay: { min: 2, max: 5 },
  servings: { min: 0.5, max: 2, step: 0.25 },
  /** what a stated target may be; outside `safeEnergyKcal` it is referred (ADR-0013 §5) */
  energyTargetKcal: { min: 500, max: 6000 },
  excludedIngredients: 30,
  rationaleLength: 400,
  planDays: 7,
  recipesPerTable: 200,
  ingredientsPerRecipe: 15,
  stepsPerRecipe: 8,
  groceryItems: 150,
  substitutesPerItem: 3,
  assumptions: 12,
} as const;

const Slug = z
  .string()
  .regex(/^[a-z0-9_]+$/)
  .max(64);
export const IngredientId = Slug;
export const RecipeId = Slug;

const unique = <T>(items: readonly T[]) => new Set(items).size === items.length;
const uniqueArray = <T extends z.ZodType>(item: T, max: number, what: string) =>
  z
    .array(item)
    .max(max)
    .refine((items) => unique(items), `${what} must be unique`);

// --- Approved data (data/nutrition) -------------------------------------------------------------

const grams = z.number().min(0).max(100);

export const NutrientsPer100g = z
  .strictObject({
    energy_kcal: z.number().min(0).max(900),
    protein_g: grams,
    carbohydrate_g: grams,
    fat_g: grams,
    fibre_g: grams,
  })
  .refine(
    (n) => n.protein_g + n.carbohydrate_g + n.fat_g <= 100.5,
    "protein, carbohydrate and fat add up to more than 100 g per 100 g",
  );

export const Ingredient = z.strictObject({
  id: IngredientId,
  name: z.string().min(1).max(80),
  /** FoodData Central id: https://fdc.nal.usda.gov/food-details/<fdc_id>/nutrients */
  fdc_id: z.number().int().positive(),
  /** the FDC description the values were taken from */
  fdc_description: z.string().min(1).max(200),
  category: IngredientCategory,
  per_100g: NutrientsPer100g,
  allergens: uniqueArray(Allergen, ALLERGENS.length, "allergens"),
  diet_tags: uniqueArray(DietTag, DIET_TAGS.length, "diet_tags"),
  cost_tier: CostTier,
  /** a countable unit for the grocery list ("about 6 eggs"), or null */
  unit: z
    .strictObject({ name: z.string().min(1).max(32), grams: z.number().positive() })
    .nullable(),
});

export const IngredientTable = z
  .strictObject({
    table_version: z.number().int().positive(),
    /** where the numbers come from and how far to trust them (ADR-0013 §1) */
    values_source: z.string().min(1).max(200),
    source_url: z
      .string()
      .regex(/^https:\/\//)
      .max(200),
    licence: z.string().min(1).max(200),
    basis: z.string().min(1).max(400),
    ingredients: z.array(Ingredient).min(1).max(500),
  })
  .superRefine((table, ctx) => {
    if (!unique(table.ingredients.map((i) => i.id))) {
      ctx.addIssue({
        code: "custom",
        message: "ingredient ids must be unique",
        path: ["ingredients"],
      });
    }
  });

export const RecipeIngredient = z.strictObject({
  ingredient_id: IngredientId,
  /** grams per serving */
  grams: z.number().positive().max(1000),
});

export const Recipe = z
  .strictObject({
    id: RecipeId,
    name: z.string().min(1).max(80),
    recipe_version: z.number().int().positive(),
    meal_slots: z.array(MealSlot).min(1).max(MEAL_SLOTS.length),
    prep_minutes: z.number().int().min(1).max(240),
    ingredients: z.array(RecipeIngredient).min(1).max(NUTRITION_LIMITS.ingredientsPerRecipe),
    steps: z.array(z.string().min(1).max(300)).min(1).max(NUTRITION_LIMITS.stepsPerRecipe),
  })
  .superRefine((recipe, ctx) => {
    if (!unique(recipe.meal_slots)) {
      ctx.addIssue({ code: "custom", message: "meal_slots must be unique", path: ["meal_slots"] });
    }
    if (!unique(recipe.ingredients.map((i) => i.ingredient_id))) {
      ctx.addIssue({
        code: "custom",
        message: "an ingredient appears more than once",
        path: ["ingredients"],
      });
    }
  });

// --- What the member states (stored on member_nutrition_profiles) ------------------------------

export const NutritionPreferences = z.strictObject({
  dietary_pattern: DietaryPattern,
  /** stored exactly as the member states them; never inferred */
  allergies: uniqueArray(Allergen, ALLERGENS.length, "allergies"),
  /** foods the member doesn't want, by approved ingredient id */
  excluded_ingredients: uniqueArray(
    IngredientId,
    NUTRITION_LIMITS.excludedIngredients,
    "excluded_ingredients",
  ),
  budget_level: BudgetLevel,
  meals_per_day: z
    .number()
    .int()
    .min(NUTRITION_LIMITS.mealsPerDay.min)
    .max(NUTRITION_LIMITS.mealsPerDay.max),
  /** kcal per day the member wants to aim for, or null (a reference band is used) */
  energy_target_kcal: z
    .number()
    .int()
    .min(NUTRITION_LIMITS.energyTargetKcal.min)
    .max(NUTRITION_LIMITS.energyTargetKcal.max)
    .nullable(),
});

export const NutritionPreferencesResource = z.strictObject({
  ...NutritionPreferences.shape,
  created_at: z.string().datetime({ offset: true }),
  updated_at: z.string().datetime({ offset: true }),
});

// --- The LLM's output -------------------------------------------------------------------------

export const PlannedMeal = z.strictObject({
  slot: MealSlot,
  /** 24-hour "HH:MM" */
  time: z.string().regex(/^([01]\d|2[0-3]):[0-5]\d$/),
  /** an approved recipe id; the API checks it against data/nutrition/recipes */
  recipe_id: RecipeId,
  /** multiples of one recipe serving, in quarters */
  servings: z
    .number()
    .min(NUTRITION_LIMITS.servings.min)
    .max(NUTRITION_LIMITS.servings.max)
    .multipleOf(NUTRITION_LIMITS.servings.step),
});

export const MealPlanDay = z
  .strictObject({
    day_of_week: DayOfWeek,
    meals: z
      .array(PlannedMeal)
      .min(NUTRITION_LIMITS.mealsPerDay.min)
      .max(NUTRITION_LIMITS.mealsPerDay.max),
  })
  .superRefine((day, ctx) => {
    if (!unique(day.meals.map((m) => m.recipe_id))) {
      ctx.addIssue({
        code: "custom",
        message: `${day.day_of_week}: a recipe appears more than once`,
        path: ["meals"],
      });
    }
  });

export const MealPlan = z
  .strictObject({
    days: z.array(MealPlanDay).min(1).max(NUTRITION_LIMITS.planDays),
    /** at most 3 sentences on how the plan fits the preferences; no numbers, no medical claims */
    rationale: z.string().min(1).max(NUTRITION_LIMITS.rationaleLength),
  })
  .superRefine((plan, ctx) => {
    if (!unique(plan.days.map((d) => d.day_of_week))) {
      ctx.addIssue({
        code: "custom",
        message: "day_of_week values must be distinct",
        path: ["days"],
      });
    }
  });

// --- The stored plan as the API returns it ------------------------------------------------------

/** A computed estimate shown as a range, never as an exact value (FR-08). */
export const EstimateRange = z
  .strictObject({ min: z.number().min(0), max: z.number().min(0) })
  .refine((r) => r.min <= r.max, "min must not exceed max");

const Estimates = {
  energy_kcal: EstimateRange,
  protein_g: EstimateRange,
  carbohydrate_g: EstimateRange,
  fat_g: EstimateRange,
};

export const PortionedIngredient = z.strictObject({
  ingredient_id: IngredientId,
  name: z.string().min(1).max(80),
  /** for the planned servings, rounded */
  grams: z.number().min(0),
});

export const PresentedMeal = z.strictObject({
  slot: MealSlot,
  time: z.string().regex(/^([01]\d|2[0-3]):[0-5]\d$/),
  recipe_id: RecipeId,
  recipe_name: z.string().min(1).max(80),
  servings: z.number().min(NUTRITION_LIMITS.servings.min).max(NUTRITION_LIMITS.servings.max),
  prep_minutes: z.number().int().min(1).max(240),
  ingredients: z.array(PortionedIngredient).min(1).max(NUTRITION_LIMITS.ingredientsPerRecipe),
  steps: z.array(z.string().min(1).max(300)).min(1).max(NUTRITION_LIMITS.stepsPerRecipe),
  ...Estimates,
});

export const PresentedDay = z.strictObject({
  day_of_week: DayOfWeek,
  meals: z.array(PresentedMeal).min(1).max(NUTRITION_LIMITS.mealsPerDay.max),
  ...Estimates,
});

export const Substitute = z.strictObject({
  ingredient_id: IngredientId,
  name: z.string().min(1).max(80),
});

export const GroceryItem = z.strictObject({
  ingredient_id: IngredientId,
  name: z.string().min(1).max(80),
  category: IngredientCategory,
  /** for the whole week, rounded up */
  grams: z.number().int().min(1),
  /** "about 6 eggs" for countable items, else null */
  unit_hint: z.string().min(1).max(64).nullable(),
  /** approved ingredients of the same category that fit the member's diet and allergies */
  substitutes: z.array(Substitute).max(NUTRITION_LIMITS.substitutesPerItem),
});

export const EnergyBasis = z.strictObject({
  /** `target`: the member's stated target ±10 %; `reference`: a typical adult band */
  kind: z.enum(["target", "reference"]),
  min_kcal: z.number().int().positive(),
  max_kcal: z.number().int().positive(),
});

export const MealPlanView = z.strictObject({
  days: z.array(PresentedDay).min(1).max(NUTRITION_LIMITS.planDays),
  grocery_list: z.array(GroceryItem).min(1).max(NUTRITION_LIMITS.groceryItems),
  /** plain-language statements of what the plan assumes (FR-08: explain assumptions) */
  assumptions: z.array(z.string().min(1).max(300)).min(1).max(NUTRITION_LIMITS.assumptions),
  energy_basis: EnergyBasis,
  rationale: z.string().min(1).max(NUTRITION_LIMITS.rationaleLength),
  data_source: z.strictObject({
    table_version: z.number().int().positive(),
    values_source: z.string().min(1).max(200),
  }),
});

/** Same lifecycle as training plans (ADR-0004 amendment, ADR-0013 §8). */
export const MealPlanStatus = z.enum(["active", "needs_review", "superseded"]);

export const MEAL_PLAN_ISSUE_CODES = [
  /** the provider could not produce output in the MealPlan format */
  "generation_failed",
  /** the output did not parse as a MealPlan (types, bounds, missing fields) */
  "schema",
  "days_distinct",
  "duplicate_recipe",
  /** not exactly the seven days of the week */
  "days_count",
  /** recipe_id is not an approved recipe */
  "recipe",
  /** a recipe uses an ingredient that is not in the approved table */
  "ingredient",
  /** a recipe doesn't fit the member's dietary pattern */
  "diet",
  /** a recipe contains an allergen the member listed */
  "allergen",
  /** a recipe uses an ingredient the member excluded */
  "excluded_ingredient",
  /** a high-cost recipe on a low budget */
  "budget",
  /** a day doesn't have meals_per_day meals, or repeats a main meal slot */
  "meals_count",
  /** a recipe isn't suitable for the slot it was put in */
  "slot",
  /** times out of order or outside the slot's window */
  "timing",
  /** a day's estimated energy is outside the energy band */
  "energy",
  /** the rationale used medical or therapeutic wording */
  "medical_claim",
  /** the rationale stated a nutrition number (the app shows computed ranges only) */
  "exact_value_claim",
] as const;
export const MealPlanIssueCode = z.enum(MEAL_PLAN_ISSUE_CODES);

export const MealPlanValidationIssue = z.strictObject({
  code: MealPlanIssueCode,
  message: z.string().min(1).max(500),
});

export const MAX_MEAL_PLAN_ISSUES = 50;

export const MealPlanResource = z
  .strictObject({
    id: z.string().uuid(),
    version: z.number().int().positive(),
    status: MealPlanStatus,
    /** e.g. "meal-v1" (FR-13) */
    prompt_version: z.string().min(1).max(64),
    model: z.string().min(1).max(128),
    created_at: z.string().datetime({ offset: true }),
    /** empty unless `needs_review` */
    validation_issues: z.array(MealPlanValidationIssue).max(MAX_MEAL_PLAN_ISSUES),
    /** null exactly when `needs_review`: a rejected draft is never shown to the member */
    plan: MealPlanView.nullable(),
  })
  .superRefine((resource, ctx) => {
    const review = resource.status === "needs_review";
    if (review !== (resource.plan === null)) {
      ctx.addIssue({
        code: "custom",
        message: "plan must be null exactly when status is needs_review",
        path: ["plan"],
      });
    }
    if (review !== resource.validation_issues.length > 0) {
      ctx.addIssue({
        code: "custom",
        message: "validation_issues must be non-empty exactly when status is needs_review",
        path: ["validation_issues"],
      });
    }
  });

// --- Generation: screening, referral, result ----------------------------------------------------

/**
 * Asked at every generation, never stored or logged (ADR-0013 §5). Any `true` means the member is
 * referred to a qualified professional instead of getting a plan.
 */
export const NutritionScreening = z.strictObject({
  medical_condition: z.boolean(),
  pregnant_or_breastfeeding: z.boolean(),
  eating_disorder: z.boolean(),
});

export const NutritionGenerateRequest = z.strictObject({ screening: NutritionScreening });

export const REFERRAL_REASONS = [
  "medical_condition",
  "pregnancy",
  "eating_disorder",
  /** the stated energy target is outside the bounds the app plans for */
  "energy_target_out_of_range",
  /** the approved recipes can't cover a meal slot under the member's restrictions */
  "restrictions_unsupported",
] as const;
export const ReferralReason = z.enum(REFERRAL_REASONS);

export const NutritionReferral = z.strictObject({
  type: z.literal("referral"),
  reasons: uniqueArray(ReferralReason, REFERRAL_REASONS.length, "reasons").min(1),
  message: z.string().min(1).max(600),
});

export const NutritionGenerateResult = z.discriminatedUnion("type", [
  z.strictObject({ type: z.literal("plan"), meal_plan: MealPlanResource }),
  NutritionReferral,
]);

export type MealSlot = z.infer<typeof MealSlot>;
export type DietaryPattern = z.infer<typeof DietaryPattern>;
export type Allergen = z.infer<typeof Allergen>;
export type DietTag = z.infer<typeof DietTag>;
export type BudgetLevel = z.infer<typeof BudgetLevel>;
export type IngredientCategory = z.infer<typeof IngredientCategory>;
export type Ingredient = z.infer<typeof Ingredient>;
export type IngredientTable = z.infer<typeof IngredientTable>;
export type Recipe = z.infer<typeof Recipe>;
export type NutritionPreferences = z.infer<typeof NutritionPreferences>;
export type NutritionPreferencesResource = z.infer<typeof NutritionPreferencesResource>;
export type PlannedMeal = z.infer<typeof PlannedMeal>;
export type MealPlanDay = z.infer<typeof MealPlanDay>;
export type MealPlan = z.infer<typeof MealPlan>;
export type EstimateRange = z.infer<typeof EstimateRange>;
export type PresentedMeal = z.infer<typeof PresentedMeal>;
export type PresentedDay = z.infer<typeof PresentedDay>;
export type GroceryItem = z.infer<typeof GroceryItem>;
export type MealPlanView = z.infer<typeof MealPlanView>;
export type MealPlanStatus = z.infer<typeof MealPlanStatus>;
export type MealPlanIssueCode = z.infer<typeof MealPlanIssueCode>;
export type MealPlanValidationIssue = z.infer<typeof MealPlanValidationIssue>;
export type MealPlanResource = z.infer<typeof MealPlanResource>;
export type NutritionScreening = z.infer<typeof NutritionScreening>;
export type NutritionReferral = z.infer<typeof NutritionReferral>;
export type ReferralReason = z.infer<typeof ReferralReason>;
export type NutritionGenerateResult = z.infer<typeof NutritionGenerateResult>;
