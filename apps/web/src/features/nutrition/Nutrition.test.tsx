// @vitest-environment jsdom
import { MealPlanView } from "@fitpilot/exercise-contracts";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MealGenerateState, PreferencesState } from "./state";

const generate = vi.fn<(prev: MealGenerateState, form: FormData) => Promise<MealGenerateState>>();
const save = vi.fn<(prev: PreferencesState, form: FormData) => Promise<PreferencesState>>();
vi.mock("./actions", () => ({
  generateMealPlanAction: (p: MealGenerateState, f: FormData) => generate(p, f),
  savePreferencesAction: (p: PreferencesState, f: FormData) => save(p, f),
}));

const { GenerateMealPlan } = await import("./GenerateMealPlan");
const { MealPlanDisplay } = await import("./MealPlanDisplay");
const { PreferencesForm } = await import("./PreferencesForm");
const { NotMedicalAdvice } = await import("./NotMedicalAdvice");

const range = (min: number, max: number) => ({ min, max });
const PLAN = MealPlanView.parse({
  days: [
    {
      day_of_week: "monday",
      meals: [
        {
          slot: "breakfast",
          time: "07:30",
          recipe_id: "avocado_egg_rye_toast",
          recipe_name: "Avocado and egg on rye",
          servings: 1.25,
          prep_minutes: 10,
          ingredients: [
            { ingredient_id: "egg", name: "Egg", grams: 125 },
            { ingredient_id: "black_pepper", name: "Black pepper", grams: 0.5 },
          ],
          steps: ["Boil the eggs.", "Serve on toast."],
          energy_kcal: range(440, 610),
          protein_g: range(21, 29),
          carbohydrate_g: range(38, 52),
          fat_g: range(22, 31),
        },
      ],
      energy_kcal: range(1580, 2140),
      protein_g: range(80, 108),
      carbohydrate_g: range(170, 230),
      fat_g: range(60, 82),
    },
  ],
  grocery_list: [
    {
      ingredient_id: "egg",
      name: "Egg",
      category: "egg",
      grams: 875,
      unit_hint: "about 18 eggs",
      substitutes: [{ ingredient_id: "egg_white", name: "Egg white" }],
    },
  ],
  assumptions: ["Recipes containing peanuts were left out, based on what you told us."],
  energy_basis: { kind: "reference", min_kcal: 1600, max_kcal: 2800 },
  rationale: "A varied vegetarian week.",
  data_source: { table_version: 1, values_source: "USDA FoodData Central, transcribed" },
});

beforeEach(() => {
  generate.mockReset();
  save.mockReset();
});
afterEach(cleanup);

describe("MealPlanDisplay (FR-08)", () => {
  it("shows meals with timing, servings and portions in grams", () => {
    render(<MealPlanDisplay plan={PLAN} />);
    const meal = screen.getByTestId("meal");
    expect(within(meal).getByTestId("meal-time").textContent).toBe("07:30");
    expect(meal.textContent).toContain("Breakfast: Avocado and egg on rye");
    expect(meal.textContent).toContain("1.25 servings");
    const portions = within(meal).getByTestId("meal-portions").textContent;
    expect(portions).toContain("125 g egg");
    expect(portions).toContain("0.5 g black pepper");
  });

  it("shows every estimate as a range, never a single value", () => {
    render(<MealPlanDisplay plan={PLAN} />);
    expect(screen.getByTestId("meal-energy").textContent).toMatch(
      /^about 440–610 kcal · protein 21–29 g/,
    );
    expect(screen.getByRole("heading", { name: /Monday/ }).textContent).toContain(
      "about 1,580–2,140 kcal",
    );
    expect(screen.getByTestId("energy-basis").textContent).toContain("1,600–2,800 kcal");
  });

  it("lists groceries with unit hints and approved swaps, plus the assumptions", () => {
    render(<MealPlanDisplay plan={PLAN} />);
    const item = screen.getByTestId("grocery-item");
    expect(item.textContent).toContain("Egg: 875 g (about 18 eggs)");
    expect(within(item).getByTestId("grocery-substitutes").textContent).toContain("egg white");
    expect(screen.getByTestId("plan-assumptions").textContent).toContain("peanuts were left out");
    expect(screen.getByText(/USDA FoodData Central/)).toBeTruthy();
  });

  it("carries the not-medical-advice notice", () => {
    render(<NotMedicalAdvice />);
    expect(screen.getByTestId("not-medical-advice").textContent).toContain(
      "Not medical or dietary advice",
    );
  });
});

describe("PreferencesForm", () => {
  const ingredients = [
    { id: "egg", name: "Egg", category: "egg" as const },
    { id: "mushrooms", name: "Mushrooms", category: "vegetable" as const },
  ];

  it("prefills what the member stated", () => {
    render(
      <PreferencesForm
        ingredients={ingredients}
        initial={{
          dietary_pattern: "vegan",
          allergies: ["sesame"],
          excluded_ingredients: ["mushrooms"],
          budget_level: "low",
          meals_per_day: 4,
          energy_target_kcal: null,
        }}
      />,
    );
    expect((screen.getByLabelText("How you eat") as HTMLSelectElement).value).toBe("vegan");
    expect((screen.getByRole("checkbox", { name: "Sesame" }) as HTMLInputElement).checked).toBe(
      true,
    );
    expect((screen.getByRole("checkbox", { name: "Milk" }) as HTMLInputElement).checked).toBe(
      false,
    );
    expect((screen.getByRole("option", { name: "Mushrooms" }) as HTMLOptionElement).selected).toBe(
      true,
    );
    expect((screen.getByRole("radio", { name: "Tight" }) as HTMLInputElement).checked).toBe(true);
  });

  it("submits the form and confirms the save", async () => {
    save.mockResolvedValue({ status: "saved" });
    render(<PreferencesForm ingredients={ingredients} initial={null} />);
    await userEvent.click(screen.getByRole("checkbox", { name: "Peanuts" }));
    await userEvent.click(screen.getByRole("button", { name: "Save preferences" }));
    expect((await screen.findByText("Preferences saved.")).textContent).toBeTruthy();
    const sent = save.mock.calls[0]![1];
    expect(sent.getAll("allergies")).toEqual(["peanuts"]);
    expect(sent.get("dietary_pattern")).toBe("omnivore");
  });

  it("shows empty defaults once the saved preferences are deleted", () => {
    const saved = {
      dietary_pattern: "vegan" as const,
      allergies: ["sesame" as const],
      excluded_ingredients: [],
      budget_level: "low" as const,
      meals_per_day: 4,
      energy_target_kcal: null,
    };
    const { rerender } = render(<PreferencesForm ingredients={ingredients} initial={saved} />);
    expect((screen.getByRole("checkbox", { name: "Sesame" }) as HTMLInputElement).checked).toBe(
      true,
    );
    rerender(<PreferencesForm ingredients={ingredients} initial={null} />);
    expect((screen.getByLabelText("How you eat") as HTMLSelectElement).value).toBe("omnivore");
    expect((screen.getByRole("checkbox", { name: "Sesame" }) as HTMLInputElement).checked).toBe(
      false,
    );
  });
});

describe("GenerateMealPlan", () => {
  it("asks the screening questions and sends the answers with the request", async () => {
    generate.mockResolvedValue({ status: "idle" });
    render(<GenerateMealPlan hasPlan={false} />);
    expect(screen.getByText(/are not saved/)).toBeTruthy();
    await userEvent.click(screen.getByRole("checkbox", { name: "I am pregnant or breastfeeding" }));
    await userEvent.click(screen.getByRole("button", { name: "Make my meal plan" }));
    const sent = generate.mock.calls[0]![1];
    expect(sent.get("pregnant_or_breastfeeding")).toBe("on");
    expect(sent.get("medical_condition")).toBeNull();
    expect(String(sent.get("idempotency_key"))).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("shows a referral instead of a plan", async () => {
    generate.mockResolvedValue({
      status: "referral",
      reasons: ["pregnancy"],
      message: "We can't make a meal plan for you here.",
    });
    render(<GenerateMealPlan hasPlan />);
    await userEvent.click(screen.getByRole("button", { name: "Make a new meal plan" }));
    const notice = await screen.findByTestId("meal-referral");
    expect(notice.textContent).toContain("Please talk to a qualified professional");
    expect(notice.textContent).toContain("pregnant or breastfeeding");
    expect(notice.textContent).toContain("answers were not saved");
  });

  it("keeps the key across a failed attempt and makes a new one after a plan", async () => {
    generate
      .mockResolvedValueOnce({ status: "error", code: "coach_busy", retryAfterS: 5 })
      .mockResolvedValueOnce({
        status: "plan",
        planStatus: "active",
        planId: "p1",
        version: 1,
        replayed: false,
      })
      .mockResolvedValueOnce({ status: "idle" });
    render(<GenerateMealPlan hasPlan={false} />);
    const button = () => screen.getByRole("button", { name: /meal plan/ });
    fireEvent.click(button());
    expect((await screen.findByTestId("meal-generate-error-coach_busy")).textContent).toContain(
      "try again in 5 s",
    );
    fireEvent.click(button());
    expect((await screen.findByTestId("meal-generate-done")).textContent).toContain("version 1");
    fireEvent.click(button());
    await vi.waitFor(() => expect(generate).toHaveBeenCalledTimes(3));
    const key = (n: number) => generate.mock.calls[n]![1].get("idempotency_key");
    expect(key(1)).toBe(key(0));
    expect(key(2)).not.toBe(key(1));
  });

  it("says a plan that failed the checks is not shown", async () => {
    generate.mockResolvedValue({
      status: "plan",
      planStatus: "needs_review",
      planId: "p2",
      version: 2,
      replayed: false,
    });
    render(<GenerateMealPlan hasPlan />);
    await userEvent.click(screen.getByRole("button", { name: "Make a new meal plan" }));
    expect((await screen.findByTestId("meal-generate-needs-review")).textContent).toContain(
      "isn't shown",
    );
  });
});
