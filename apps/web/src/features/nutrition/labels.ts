import type {
  Allergen,
  BudgetLevel,
  DietaryPattern,
  EstimateRange,
  MealPlanIssueCode,
  MealSlot,
  ReferralReason,
} from "@fitpilot/exercise-contracts";
import type { MealGenerateErrorCode } from "./state";

export const PATTERN_LABELS: Record<DietaryPattern, string> = {
  omnivore: "I eat everything",
  pescatarian: "Pescatarian (fish, no meat)",
  vegetarian: "Vegetarian",
  vegan: "Vegan",
  halal: "Halal",
};

export const BUDGET_LABELS: Record<BudgetLevel, string> = {
  low: "Tight",
  moderate: "Moderate",
  flexible: "Flexible",
};

export const ALLERGEN_LABELS: Record<Allergen, string> = {
  gluten: "Gluten (wheat, rye, barley, oats)",
  crustaceans: "Crustaceans (prawns, crab)",
  eggs: "Eggs",
  fish: "Fish",
  peanuts: "Peanuts",
  soy: "Soya",
  milk: "Milk",
  tree_nuts: "Tree nuts (almonds, walnuts, cashews…)",
  celery: "Celery",
  mustard: "Mustard",
  sesame: "Sesame",
  sulphites: "Sulphites",
  lupin: "Lupin",
  molluscs: "Molluscs (mussels, squid)",
};

export const SLOT_LABELS: Record<MealSlot, string> = {
  breakfast: "Breakfast",
  lunch: "Lunch",
  dinner: "Dinner",
  snack: "Snack",
};

export const REFERRAL_LABELS: Record<ReferralReason, string> = {
  medical_condition: "You told us about a medical condition that affects what you eat.",
  pregnancy: "You told us you are pregnant or breastfeeding.",
  eating_disorder: "You told us you have or have had an eating disorder.",
  energy_target_out_of_range:
    "Your energy target is outside the 1,500 to 3,500 kcal a day this app plans for.",
  restrictions_unsupported:
    "Our approved recipes can't cover every meal with your current preferences.",
};

export const ISSUE_EXPLANATIONS: Record<MealPlanIssueCode, string> = {
  generation_failed: "The coach could not put a meal plan together this time.",
  schema: "The draft was not in the format a meal plan needs.",
  days_distinct: "The same day was used twice.",
  duplicate_recipe: "A recipe appeared twice on the same day.",
  days_count: "The draft did not cover all seven days.",
  recipe: "The draft used a recipe that is not in our approved recipes.",
  ingredient: "The draft used an ingredient that is not approved.",
  diet: "A recipe did not fit your dietary pattern.",
  allergen: "A recipe contained something you told us you are allergic to.",
  excluded_ingredient: "A recipe used a food you asked us to leave out.",
  budget: "A recipe was over your budget.",
  meals_count: "A day did not have the meals you asked for.",
  slot: "A recipe was used for the wrong meal of the day.",
  timing: "Meal times were out of order or at odd hours.",
  energy: "A day's food came out above or below your energy range.",
  medical_claim: "The draft used medical wording.",
  exact_value_claim: "The draft stated nutrition numbers as if they were exact.",
};

export const capitalise = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const n = (value: number) => Math.round(value).toLocaleString("en-GB");

/** "about 450–620 kcal": estimates are always ranges (FR-08). */
export const kcalRange = (r: EstimateRange) => `about ${n(r.min)}–${n(r.max)} kcal`;
export const gramRange = (r: EstimateRange) => `${n(r.min)}–${n(r.max)} g`;

export const servingsLabel = (servings: number) =>
  servings === 1 ? "1 serving" : `${servings} servings`;

export const portionLabel = (grams: number) => `${grams < 10 ? grams : n(grams)} g`;

export interface GenerateMessage {
  title: string;
  link?: { href: string; label: string };
}

/** What to tell the member when generation fails. Never offers a made-up plan. */
export function errorMessage(
  code: MealGenerateErrorCode,
  retryAfterS: number | null,
): GenerateMessage {
  switch (code) {
    case "nutrition_preferences_required":
      return { title: "Save your food preferences first." };
    case "coach_busy":
      return {
        title: retryAfterS
          ? `The coach is busy, try again in ${retryAfterS} s.`
          : "The coach is busy, try again in a moment.",
      };
    case "generation_in_progress":
      return { title: "A meal plan is already being made. Wait a moment and try again." };
    case "meal_plan_limit_reached":
      return { title: "You have made today's limit of meal plans. Try again tomorrow." };
    case "ai_unavailable":
      return { title: "Meal planning is unavailable right now. Nothing was saved." };
    case "unknown":
      return { title: "Something went wrong and no meal plan was made. Please try again." };
  }
}
