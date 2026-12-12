import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  IngredientTable,
  MealPlan,
  MealPlanResource,
  NutritionGenerateResult,
  NutritionPreferences,
  Recipe,
} from "../src";

const dataDir = join(__dirname, "../../../data/nutrition");
const recipeDir = join(dataDir, "recipes");
const table = () => JSON.parse(readFileSync(join(dataDir, "ingredients.json"), "utf8"));

const messages = (schema: { safeParse: (v: unknown) => unknown }, input: unknown): string[] => {
  const result = schema.safeParse(input) as {
    success: boolean;
    error?: { issues: { message: string }[] };
  };
  return result.success ? [] : result.error!.issues.map((i) => i.message);
};

describe("approved nutrition data (ADR-0013)", () => {
  const parsed = IngredientTable.parse(table());
  const ids = new Set(parsed.ingredients.map((i) => i.id));
  const recipes = readdirSync(recipeDir).filter((f) => f.endsWith(".json"));

  it("has about 150 ingredients, flagged as transcribed until verified", () => {
    expect(parsed.ingredients.length).toBeGreaterThanOrEqual(140);
    expect(parsed.values_source).toBe("USDA FoodData Central, transcribed; verify before hosting");
  });

  it("keeps diet tags consistent: vegan ⊂ vegetarian ⊂ pescatarian", () => {
    for (const i of parsed.ingredients) {
      if (i.diet_tags.includes("vegan")) expect(i.diet_tags, i.id).toContain("vegetarian");
      if (i.diet_tags.includes("vegetarian")) expect(i.diet_tags, i.id).toContain("pescatarian");
    }
  });

  it.each(recipes)("%s is a valid recipe of approved ingredients only", (file) => {
    const raw = JSON.parse(readFileSync(join(recipeDir, file), "utf8"));
    const recipe = Recipe.parse(raw);
    expect(file).toBe(`${recipe.id}.json`);
    for (const item of recipe.ingredients)
      expect(ids.has(item.ingredient_id), item.ingredient_id).toBe(true);
  });

  it("rejects duplicate ingredient ids in the table", () => {
    const t = table();
    t.ingredients.push(t.ingredients[0]);
    expect(messages(IngredientTable, t)).toContain("ingredient ids must be unique");
  });

  it("rejects impossible macronutrients", () => {
    const t = table();
    t.ingredients[0].per_100g = {
      energy_kcal: 400,
      protein_g: 60,
      carbohydrate_g: 60,
      fat_g: 0,
      fibre_g: 0,
    };
    expect(messages(IngredientTable, t)).toContain(
      "protein, carbohydrate and fat add up to more than 100 g per 100 g",
    );
  });
});

const meal = (recipe_id: string, slot = "lunch", time = "12:30", servings = 1) => ({
  slot,
  time,
  recipe_id,
  servings,
});
const plan = () => ({
  days: [
    {
      day_of_week: "monday",
      meals: [meal("overnight_oats_berries", "breakfast", "07:30"), meal("chickpea_quinoa_salad")],
    },
  ],
  rationale: "Simple vegetarian meals built from approved recipes.",
});

describe("MealPlan (the LLM's output)", () => {
  it("accepts a valid plan", () => {
    expect(messages(MealPlan, plan())).toEqual([]);
  });

  it("allows servings only in quarters between 0.5 and 2", () => {
    for (const servings of [0.5, 1.25, 2]) {
      const p = plan();
      p.days[0]!.meals[0]!.servings = servings;
      expect(messages(MealPlan, p), String(servings)).toEqual([]);
    }
    for (const servings of [0.25, 1.1, 2.5]) {
      const p = plan();
      p.days[0]!.meals[0]!.servings = servings;
      expect(messages(MealPlan, p), String(servings)).not.toEqual([]);
    }
  });

  it("needs a 24-hour HH:MM time", () => {
    const p = plan();
    p.days[0]!.meals[0]!.time = "7:30";
    expect(messages(MealPlan, p)).not.toEqual([]);
  });

  it("rejects a repeated day and a repeated recipe in a day", () => {
    const twiceDay = plan();
    twiceDay.days.push(structuredClone(twiceDay.days[0]!));
    expect(messages(MealPlan, twiceDay)).toContain("day_of_week values must be distinct");
    const twiceRecipe = plan();
    twiceRecipe.days[0]!.meals[1]!.recipe_id = "overnight_oats_berries";
    expect(messages(MealPlan, twiceRecipe)).toContain("monday: a recipe appears more than once");
  });

  it("is closed: no extra fields (strict LLM output)", () => {
    expect(messages(MealPlan, { ...plan(), calories: 2000 })).not.toEqual([]);
  });
});

describe("NutritionPreferences", () => {
  const prefs = () => ({
    dietary_pattern: "vegetarian",
    allergies: ["peanuts"],
    excluded_ingredients: ["mushrooms"],
    budget_level: "low",
    meals_per_day: 3,
    energy_target_kcal: null,
  });

  it("accepts stated preferences", () => {
    expect(messages(NutritionPreferences, prefs())).toEqual([]);
  });

  it("only knows the EU allergens and rejects duplicates", () => {
    expect(messages(NutritionPreferences, { ...prefs(), allergies: ["strawberries"] })).not.toEqual(
      [],
    );
    expect(messages(NutritionPreferences, { ...prefs(), allergies: ["milk", "milk"] })).toContain(
      "allergies must be unique",
    );
  });

  it("bounds meals per day and the energy target", () => {
    expect(messages(NutritionPreferences, { ...prefs(), meals_per_day: 6 })).not.toEqual([]);
    expect(messages(NutritionPreferences, { ...prefs(), energy_target_kcal: 100 })).not.toEqual([]);
  });
});

const view = () => ({
  days: [
    {
      day_of_week: "monday",
      meals: [
        {
          slot: "lunch",
          time: "12:30",
          recipe_id: "chickpea_quinoa_salad",
          recipe_name: "Chickpea and quinoa salad",
          servings: 1,
          prep_minutes: 15,
          ingredients: [{ ingredient_id: "quinoa_cooked", name: "Quinoa, cooked", grams: 180 }],
          steps: ["Toss everything together."],
          energy_kcal: { min: 460, max: 630 },
          protein_g: { min: 17, max: 25 },
          carbohydrate_g: { min: 60, max: 80 },
          fat_g: { min: 15, max: 22 },
        },
      ],
      energy_kcal: { min: 460, max: 630 },
      protein_g: { min: 17, max: 25 },
      carbohydrate_g: { min: 60, max: 80 },
      fat_g: { min: 15, max: 22 },
    },
  ],
  grocery_list: [
    {
      ingredient_id: "quinoa_cooked",
      name: "Quinoa, cooked",
      category: "grain",
      grams: 180,
      unit_hint: null,
      substitutes: [{ ingredient_id: "brown_rice_cooked", name: "Brown rice, cooked" }],
    },
  ],
  assumptions: ["Values are estimates from USDA FoodData Central."],
  energy_basis: { kind: "reference", min_kcal: 1600, max_kcal: 2800 },
  rationale: "Simple meals.",
  data_source: { table_version: 1, values_source: "USDA FoodData Central" },
});
const resource = (overrides: Record<string, unknown> = {}) => ({
  id: "0b3f6a52-6a0b-4f43-8d4e-5f4a5f6a7b8c",
  version: 1,
  status: "active",
  prompt_version: "meal-v1",
  model: "openai/gpt-oss-120b",
  created_at: "2026-12-12T10:00:00.123456+00:00",
  validation_issues: [],
  plan: view(),
  ...overrides,
});

describe("MealPlanResource and the generate result", () => {
  it("accepts an active plan and a needs_review one without a plan", () => {
    expect(messages(MealPlanResource, resource())).toEqual([]);
    const issue = [{ code: "allergen", message: "monday: x contains peanuts" }];
    expect(
      messages(
        MealPlanResource,
        resource({ status: "needs_review", plan: null, validation_issues: issue }),
      ),
    ).toEqual([]);
  });

  it("never shows a draft that needs review", () => {
    const issue = [{ code: "energy", message: "monday: too low" }];
    expect(
      messages(MealPlanResource, resource({ status: "needs_review", validation_issues: issue })),
    ).toContain("plan must be null exactly when status is needs_review");
  });

  it("shows estimates as ranges with min <= max", () => {
    const v = view();
    v.days[0]!.energy_kcal = { min: 700, max: 600 };
    expect(messages(MealPlanResource, resource({ plan: v }))).toContain("min must not exceed max");
  });

  it("is either a plan or a referral", () => {
    expect(messages(NutritionGenerateResult, { type: "plan", meal_plan: resource() })).toEqual([]);
    const referral = {
      type: "referral",
      reasons: ["pregnancy"],
      message: "Please talk to a qualified professional.",
    };
    expect(messages(NutritionGenerateResult, referral)).toEqual([]);
    expect(messages(NutritionGenerateResult, { ...referral, reasons: [] })).not.toEqual([]);
  });
});
