import { beforeEach, describe, expect, it, vi } from "vitest";
import type { MealGenerateOutcome, SaveOutcome } from "@/lib/api-nutrition";

vi.mock("server-only", () => ({}));
const revalidatePath = vi.fn();
vi.mock("next/cache", () => ({ revalidatePath }));
vi.mock("next/navigation", () => ({
  unstable_rethrow: (e: unknown) => {
    if (e instanceof Error && e.message.startsWith("REDIRECT")) throw e;
  },
}));
const generateMealPlan = vi.fn<(key: string, screening: unknown) => Promise<MealGenerateOutcome>>();
const saveNutritionPreferences = vi.fn<(input: unknown) => Promise<SaveOutcome>>();
const deleteNutritionPreferences = vi.fn<() => Promise<boolean>>();
vi.mock("@/lib/api-nutrition", () => ({
  generateMealPlan,
  saveNutritionPreferences,
  deleteNutritionPreferences,
}));

const { deletePreferencesAction, generateMealPlanAction, savePreferencesAction } =
  await import("./actions");
const IDLE = { status: "idle" } as const;

const generateForm = (key: string | undefined, ticked: string[] = []) => {
  const f = new FormData();
  if (key !== undefined) f.set("idempotency_key", key);
  for (const t of ticked) f.set(t, "on");
  return f;
};

beforeEach(() => {
  generateMealPlan.mockReset();
  saveNutritionPreferences.mockReset();
  revalidatePath.mockClear();
});

describe("savePreferencesAction", () => {
  const form = () => {
    const f = new FormData();
    f.set("dietary_pattern", "vegan");
    f.append("allergies", "peanuts");
    f.append("allergies", "sesame");
    f.append("excluded_ingredients", "mushrooms");
    f.set("budget_level", "low");
    f.set("meals_per_day", "4");
    f.set("energy_target_kcal", "");
    return f;
  };

  it("sends the preferences as stated and refreshes the page", async () => {
    saveNutritionPreferences.mockResolvedValue({ ok: true });
    expect(await savePreferencesAction(IDLE, form())).toEqual({ status: "saved" });
    expect(saveNutritionPreferences).toHaveBeenCalledWith({
      dietary_pattern: "vegan",
      allergies: ["peanuts", "sesame"],
      excluded_ingredients: ["mushrooms"],
      budget_level: "low",
      meals_per_day: 4,
      energy_target_kcal: null,
    });
    expect(revalidatePath).toHaveBeenCalledWith("/app/nutrition");
  });

  it("reports invalid answers without refreshing", async () => {
    saveNutritionPreferences.mockResolvedValue({ ok: false, code: "invalid" });
    expect(await savePreferencesAction(IDLE, form())).toMatchObject({ status: "error" });
    expect(revalidatePath).not.toHaveBeenCalled();
  });
});

describe("generateMealPlanAction", () => {
  it("rejects a malformed key without calling the API", async () => {
    expect(await generateMealPlanAction(IDLE, generateForm("short"))).toMatchObject({
      status: "error",
      code: "unknown",
    });
    expect(generateMealPlan).not.toHaveBeenCalled();
  });

  it("sends the screening answers as booleans", async () => {
    generateMealPlan.mockResolvedValue({ ok: false, code: "coach_busy", retryAfterS: 9 });
    const state = await generateMealPlanAction(
      IDLE,
      generateForm("key-12345678", ["eating_disorder"]),
    );
    expect(generateMealPlan).toHaveBeenCalledWith("key-12345678", {
      medical_condition: false,
      pregnant_or_breastfeeding: false,
      eating_disorder: true,
    });
    expect(state).toEqual({ status: "error", code: "coach_busy", retryAfterS: 9 });
  });

  it("passes a referral through and saves nothing", async () => {
    generateMealPlan.mockResolvedValue({
      ok: true,
      replayed: false,
      result: {
        type: "referral",
        reasons: ["eating_disorder"],
        message: "Talk to a professional.",
      },
    });
    expect(await generateMealPlanAction(IDLE, generateForm("key-12345678"))).toEqual({
      status: "referral",
      reasons: ["eating_disorder"],
      message: "Talk to a professional.",
    });
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("reports a new plan and refreshes the page", async () => {
    generateMealPlan.mockResolvedValue({
      ok: true,
      replayed: true,
      result: { type: "plan", meal_plan: { id: "m1", version: 3, status: "active" } as never },
    });
    expect(await generateMealPlanAction(IDLE, generateForm("key-12345678"))).toEqual({
      status: "plan",
      planStatus: "active",
      planId: "m1",
      version: 3,
      replayed: true,
    });
    expect(revalidatePath).toHaveBeenCalledWith("/app/nutrition");
  });
});

describe("deletePreferencesAction", () => {
  beforeEach(() => {
    deleteNutritionPreferences.mockReset();
  });

  it("deletes and refreshes the page", async () => {
    deleteNutritionPreferences.mockResolvedValue(true);
    expect(await deletePreferencesAction()).toEqual({ ok: true });
    expect(revalidatePath).toHaveBeenCalledWith("/app/nutrition");
  });

  it("reports a failure without refreshing", async () => {
    deleteNutritionPreferences.mockResolvedValue(false);
    expect(await deletePreferencesAction()).toEqual({ ok: false });
    expect(revalidatePath).not.toHaveBeenCalled();
  });

  it("turns an API error into a failure", async () => {
    const boom = new Error("API responded 500");
    deleteNutritionPreferences.mockImplementation(async () => {
      throw boom;
    });
    expect(await deletePreferencesAction()).toEqual({ ok: false });
  });
});
