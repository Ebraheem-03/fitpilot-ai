import type { MealPlanView } from "@fitpilot/exercise-contracts";
import {
  SLOT_LABELS,
  capitalise,
  gramRange,
  kcalRange,
  portionLabel,
  servingsLabel,
} from "./labels";

/**
 * A validated meal plan as the API computed it (FR-08): meals with portions and timing, estimates
 * as ranges, the grocery list with substitutions, and the assumptions behind it. Nothing here is
 * computed in the browser.
 */
export function MealPlanDisplay({ plan }: { plan: MealPlanView }) {
  const basis = plan.energy_basis;
  return (
    <div data-testid="meal-plan" className="flex flex-col gap-6">
      <p className="text-muted">{plan.rationale}</p>
      <p data-testid="energy-basis">
        Daily energy aim: {basis.min_kcal.toLocaleString("en-GB")}–
        {basis.max_kcal.toLocaleString("en-GB")} kcal (
        {basis.kind === "target" ? "your target ±10 %" : "a typical adult range"}).
      </p>

      <section aria-labelledby="week-heading" className="flex flex-col gap-4">
        <h3 id="week-heading" className="text-lg font-semibold">
          Your week
        </h3>
        {plan.days.map((day) => (
          <section
            key={day.day_of_week}
            data-testid="meal-day"
            aria-labelledby={`day-${day.day_of_week}`}
            className="rounded-xl border border-border p-4"
          >
            <h4 id={`day-${day.day_of_week}`} className="font-semibold">
              {capitalise(day.day_of_week)}{" "}
              <span className="font-normal text-muted">
                · {kcalRange(day.energy_kcal)} · protein {gramRange(day.protein_g)}
              </span>
            </h4>
            <ul className="mt-2 flex flex-col gap-3">
              {day.meals.map((meal) => (
                <li key={`${meal.slot}-${meal.time}`} data-testid="meal" className="flex flex-col">
                  <span>
                    <span data-testid="meal-time" className="font-medium">
                      {meal.time}
                    </span>{" "}
                    {SLOT_LABELS[meal.slot]}: {meal.recipe_name}{" "}
                    <span className="text-muted">({servingsLabel(meal.servings)})</span>
                  </span>
                  <span data-testid="meal-energy" className="text-sm text-muted">
                    {kcalRange(meal.energy_kcal)} · protein {gramRange(meal.protein_g)} · carbs{" "}
                    {gramRange(meal.carbohydrate_g)} · fat {gramRange(meal.fat_g)} ·{" "}
                    {meal.prep_minutes} min
                  </span>
                  <details className="text-sm">
                    <summary className="cursor-pointer">Ingredients and steps</summary>
                    <ul className="mt-1 list-disc pl-5" data-testid="meal-portions">
                      {meal.ingredients.map((i) => (
                        <li key={i.ingredient_id}>
                          {portionLabel(i.grams)} {i.name.toLowerCase()}
                        </li>
                      ))}
                    </ul>
                    <ol className="mt-1 list-decimal pl-5">
                      {meal.steps.map((s, n) => (
                        <li key={n}>{s}</li>
                      ))}
                    </ol>
                  </details>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </section>

      <section aria-labelledby="grocery-heading">
        <h3 id="grocery-heading" className="text-lg font-semibold">
          Grocery list for the week
        </h3>
        <p className="text-sm text-muted">
          Amounts are rounded up. Swaps keep to your preferences.
        </p>
        <ul className="mt-2 flex flex-col gap-1" data-testid="grocery-list">
          {plan.grocery_list.map((item) => (
            <li key={item.ingredient_id} data-testid="grocery-item">
              <span className="font-medium">{item.name}</span>: {item.grams.toLocaleString("en-GB")}{" "}
              g{item.unit_hint ? ` (${item.unit_hint})` : ""}
              {item.substitutes.length > 0 && (
                <span className="text-sm text-muted" data-testid="grocery-substitutes">
                  {" "}
                  · swap for {item.substitutes.map((s) => s.name.toLowerCase()).join(", ")}
                </span>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="assumptions-heading">
        <h3 id="assumptions-heading" className="text-lg font-semibold">
          What this plan assumes
        </h3>
        <ul className="mt-2 list-disc pl-5" data-testid="plan-assumptions">
          {plan.assumptions.map((a) => (
            <li key={a}>{a}</li>
          ))}
        </ul>
        <p className="mt-2 text-sm text-muted">
          Nutrition values: {plan.data_source.values_source} (table version{" "}
          {plan.data_source.table_version}).
        </p>
      </section>
    </div>
  );
}
