import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";
import { DeletePreferences } from "@/features/nutrition/DeletePreferences";
import { GenerateMealPlan } from "@/features/nutrition/GenerateMealPlan";
import { MealPlanDisplay } from "@/features/nutrition/MealPlanDisplay";
import { MealNeedsReviewNotice } from "@/features/nutrition/NeedsReviewNotice";
import { NotMedicalAdvice } from "@/features/nutrition/NotMedicalAdvice";
import { PreferencesForm } from "@/features/nutrition/PreferencesForm";
import {
  getCurrentMealPlan,
  getNutritionPreferences,
  listIngredients,
  listMealPlans,
} from "@/lib/api-nutrition";

export const metadata: Metadata = { title: "Your meal plan · FitPilot AI" };

async function NutritionContent() {
  await connection();
  const [preferences, ingredients, current, versions] = await Promise.all([
    getNutritionPreferences(),
    listIngredients(),
    getCurrentMealPlan(),
    listMealPlans(1),
  ]);
  const review = versions[0]?.status === "needs_review" ? versions[0] : null;

  return (
    <>
      <section aria-labelledby="preferences-heading" className="flex flex-col gap-3">
        <h2 id="preferences-heading" className="text-lg font-semibold">
          Your food preferences
        </h2>
        <PreferencesForm
          key={preferences?.updated_at ?? "none"}
          initial={preferences}
          ingredients={ingredients.map(({ id, name, category }) => ({ id, name, category }))}
        />
        {preferences && <DeletePreferences />}
      </section>

      {preferences ? (
        <section aria-labelledby="generate-heading" className="flex flex-col gap-3">
          <h2 id="generate-heading" className="text-lg font-semibold">
            Plan your week
          </h2>
          <GenerateMealPlan hasPlan={current !== null} />
        </section>
      ) : (
        <p
          data-testid="no-preferences"
          className="rounded-xl border border-dashed border-border p-5"
        >
          Save your food preferences above, then we can plan your meals.
        </p>
      )}

      {review && <MealNeedsReviewNotice issues={review.validation_issues} />}
      {current?.plan && (
        <section aria-labelledby="meal-plan-heading" className="flex flex-col gap-3">
          <h2 id="meal-plan-heading" className="text-lg font-semibold">
            Current meal plan{" "}
            <span className="font-normal text-muted" data-testid="meal-plan-version">
              · version {current.version}
            </span>
          </h2>
          <MealPlanDisplay plan={current.plan} />
        </section>
      )}
    </>
  );
}

export default function NutritionPage() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Your meal plan</h1>
        <p className="mt-1 text-muted">
          A week of meals from approved recipes, built around how you eat and your budget.
        </p>
      </div>
      <NotMedicalAdvice />
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <NutritionContent />
      </Suspense>
    </div>
  );
}
