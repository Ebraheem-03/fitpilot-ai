import "server-only";
import {
  Ingredient,
  MealPlanResource,
  NutritionGenerateResult,
  NutritionPreferencesResource,
  type NutritionScreening,
} from "@fitpilot/exercise-contracts";
import type { MealGenerateErrorCode } from "@/features/nutrition/state";
import { ApiError, apiFetch, json } from "@/lib/api";

/**
 * Server-side calls for nutrition (FR-08, ADR-0013). Every response is parsed with the shared zod
 * contract; nothing the API didn't return is ever shown.
 */

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The member's food preferences, or null before they first saved them. */
export async function getNutritionPreferences(): Promise<NutritionPreferencesResource | null> {
  const res = await apiFetch("/profiles/me/nutrition");
  if (res.status === 404) return null;
  return NutritionPreferencesResource.parse(await json<unknown>(res));
}

export type SaveOutcome = { ok: true } | { ok: false; code: "invalid" };

/** Create or replace the preferences. A 422 (bad value, unknown food) comes back as data. */
export async function saveNutritionPreferences(input: unknown): Promise<SaveOutcome> {
  const res = await apiFetch("/profiles/me/nutrition", {
    method: "PUT",
    body: JSON.stringify(input),
  });
  if (res.status === 422) return { ok: false, code: "invalid" };
  NutritionPreferencesResource.parse(await json<unknown>(res));
  return { ok: true };
}

/** Delete the saved preferences, allergies included (204, also when nothing was saved). */
export async function deleteNutritionPreferences(): Promise<boolean> {
  const res = await apiFetch("/profiles/me/nutrition", { method: "DELETE" });
  return res.status === 204;
}

/** The approved ingredient table (USDA FoodData Central). */
export async function listIngredients(): Promise<Ingredient[]> {
  return Ingredient.array().parse(await json<unknown>(await apiFetch("/nutrition/ingredients")));
}

export async function getCurrentMealPlan(): Promise<MealPlanResource | null> {
  const res = await apiFetch("/nutrition-plans/current");
  if (res.status === 404) return null;
  return MealPlanResource.parse(await json<unknown>(res));
}

/** Every version, newest first (includes `needs_review` and `superseded`). */
export async function listMealPlans(limit = 20): Promise<MealPlanResource[]> {
  return MealPlanResource.array().parse(
    await json<unknown>(await apiFetch(`/nutrition-plans?limit=${limit}`)),
  );
}

/** One of the caller's meal plans, or null (another member's plan is also a 404). */
export async function getMealPlan(id: string): Promise<MealPlanResource | null> {
  if (!UUID.test(id)) return null;
  const res = await apiFetch(`/nutrition-plans/${id}`);
  if (res.status === 404) return null;
  return MealPlanResource.parse(await json<unknown>(res));
}

export type MealGenerateOutcome =
  | { ok: true; result: NutritionGenerateResult; replayed: boolean }
  | { ok: false; code: MealGenerateErrorCode; retryAfterS: number | null };

const KNOWN: readonly Exclude<MealGenerateErrorCode, "unknown">[] = [
  "nutrition_preferences_required",
  "generation_in_progress",
  "meal_plan_limit_reached",
  "coach_busy",
  "ai_unavailable",
];

/**
 * 201 active, 202 needs_review, 200 a referral or a replay of the same key. Known failures come
 * back as data; a plan is never fabricated on failure.
 */
export async function generateMealPlan(
  idempotencyKey: string,
  screening: NutritionScreening,
): Promise<MealGenerateOutcome> {
  const res = await apiFetch("/nutrition-plans/generate", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ screening }),
  });
  if (res.ok) {
    return {
      ok: true,
      result: NutritionGenerateResult.parse(await res.json()),
      replayed: res.headers.get("Idempotent-Replayed") === "true",
    };
  }
  const body = (await res.json().catch(() => null)) as { detail?: { code?: string } } | null;
  const code = KNOWN.find((c) => c === body?.detail?.code);
  if (!code) throw new ApiError(res.status, body);
  const retry = Number(res.headers.get("Retry-After"));
  return {
    ok: false,
    code,
    retryAfterS: Number.isFinite(retry) && retry > 0 ? Math.ceil(retry) : null,
  };
}
