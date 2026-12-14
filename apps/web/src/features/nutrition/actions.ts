"use server";

import { revalidatePath } from "next/cache";
import { unstable_rethrow } from "next/navigation";
import {
  deleteNutritionPreferences,
  generateMealPlan,
  saveNutritionPreferences,
} from "@/lib/api-nutrition";
import type { MealGenerateState, PreferencesState } from "./state";

const KEY = /^[A-Za-z0-9_.:-]{8,128}$/;
const PAGE = "/app/nutrition";

// Non-numeric input is passed through as text so the API rejects it (422) rather than JSON
// silently turning NaN into null.
function optionalInt(value: FormDataEntryValue | null): number | string | null {
  const text = String(value ?? "").trim();
  if (text === "") return null;
  const n = Number(text);
  return Number.isNaN(n) ? text : n;
}

/** Save the member's food preferences. The API validates everything again. */
export async function savePreferencesAction(
  _prev: PreferencesState,
  form: FormData,
): Promise<PreferencesState> {
  const input = {
    dietary_pattern: String(form.get("dietary_pattern") ?? ""),
    allergies: form.getAll("allergies").map(String),
    excluded_ingredients: form.getAll("excluded_ingredients").map(String),
    budget_level: String(form.get("budget_level") ?? ""),
    meals_per_day: optionalInt(form.get("meals_per_day")),
    energy_target_kcal: optionalInt(form.get("energy_target_kcal")),
  };
  try {
    const outcome = await saveNutritionPreferences(input);
    if (!outcome.ok) {
      return {
        status: "error",
        message: "Some answers aren't valid. Please check them and try again.",
      };
    }
  } catch (e) {
    unstable_rethrow(e);
    return { status: "error", message: "We couldn't save your preferences. Please try again." };
  }
  revalidatePath(PAGE);
  return { status: "saved" };
}

/** Delete the member's saved food preferences, allergies included (FR-08). */
export async function deletePreferencesAction(): Promise<{ ok: boolean }> {
  try {
    const ok = await deleteNutritionPreferences();
    if (ok) revalidatePath(PAGE);
    return { ok };
  } catch (e) {
    unstable_rethrow(e);
    return { ok: false };
  }
}

/**
 * Make a meal plan, or a referral. The screening answers go to the API for this request only; they
 * are not stored anywhere (ADR-0013 §5). One idempotency key per intent, as for training plans.
 */
export async function generateMealPlanAction(
  _prev: MealGenerateState,
  form: FormData,
): Promise<MealGenerateState> {
  const key = String(form.get("idempotency_key") ?? "");
  if (!KEY.test(key)) return { status: "error", code: "unknown", retryAfterS: null };
  const screening = {
    medical_condition: form.get("medical_condition") === "on",
    pregnant_or_breastfeeding: form.get("pregnant_or_breastfeeding") === "on",
    eating_disorder: form.get("eating_disorder") === "on",
  };
  try {
    const outcome = await generateMealPlan(key, screening);
    if (!outcome.ok) {
      return { status: "error", code: outcome.code, retryAfterS: outcome.retryAfterS };
    }
    const { result } = outcome;
    if (result.type === "referral") {
      return { status: "referral", reasons: result.reasons, message: result.message };
    }
    revalidatePath(PAGE);
    const plan = result.meal_plan;
    return {
      status: "plan",
      planStatus: plan.status === "needs_review" ? "needs_review" : "active",
      planId: plan.id,
      version: plan.version,
      replayed: outcome.replayed,
    };
  } catch (e) {
    unstable_rethrow(e);
    return { status: "error", code: "unknown", retryAfterS: null };
  }
}
