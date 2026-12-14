"use client";

import {
  ALLERGENS,
  BUDGET_LEVELS,
  DIETARY_PATTERNS,
  type IngredientCategory,
  type NutritionPreferences,
} from "@fitpilot/exercise-contracts";
import { useActionState, useState } from "react";
import { savePreferencesAction } from "./actions";
import { ALLERGEN_LABELS, BUDGET_LABELS, PATTERN_LABELS, capitalise } from "./labels";
import { PREFERENCES_IDLE } from "./state";

const input = "rounded-md border border-border bg-background px-3 py-2 text-base text-foreground";

export type IngredientOption = { id: string; name: string; category: IngredientCategory };

type Props = { initial: NutritionPreferences | null; ingredients: IngredientOption[] };

/** FR-08: food preferences, dietary pattern, allergies (as stated) and budget. */
export function PreferencesForm(props: Props) {
  // Preferences deleted (DeletePreferences): start a fresh form with the empty defaults, not the
  // values that were just removed (uncontrolled fields keep what they showed otherwise).
  const saved = props.initial !== null;
  const [wasSaved, setWasSaved] = useState(saved);
  const [generation, setGeneration] = useState(0);
  if (saved !== wasSaved) {
    setWasSaved(saved); // adjusting state while rendering (react.dev "you might not need an effect")
    if (!saved) setGeneration((g) => g + 1);
  }
  return <PreferencesFields key={generation} {...props} />;
}

function PreferencesFields({ initial, ingredients }: Props) {
  const [state, formAction, pending] = useActionState(savePreferencesAction, PREFERENCES_IDLE);
  const byCategory = new Map<string, IngredientOption[]>();
  for (const i of ingredients)
    byCategory.set(i.category, [...(byCategory.get(i.category) ?? []), i]);

  return (
    <form
      action={formAction}
      className="flex flex-col gap-5"
      aria-busy={pending}
      data-testid="nutrition-preferences"
    >
      <label className="flex flex-col gap-1 font-medium">
        How you eat
        <select
          name="dietary_pattern"
          required
          defaultValue={initial?.dietary_pattern ?? "omnivore"}
          className={input}
        >
          {DIETARY_PATTERNS.map((p) => (
            <option key={p} value={p}>
              {PATTERN_LABELS[p]}
            </option>
          ))}
        </select>
      </label>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium">Food allergies</legend>
        <p className="text-sm text-muted">
          Tick only what you know applies. We store exactly what you tick and leave out every recipe
          containing it. Always check product labels too.
        </p>
        <div className="grid gap-1 sm:grid-cols-2">
          {ALLERGENS.map((a) => (
            <label key={a} className="flex items-center gap-2">
              <input
                type="checkbox"
                name="allergies"
                value={a}
                defaultChecked={initial?.allergies.includes(a) ?? false}
              />
              {ALLERGEN_LABELS[a]}
            </label>
          ))}
        </div>
      </fieldset>

      <label className="flex flex-col gap-1 font-medium">
        Foods to leave out (optional)
        <span className="text-sm font-normal text-muted">
          Hold Ctrl (or ⌘ on a Mac) to choose more than one.
        </span>
        <select
          name="excluded_ingredients"
          multiple
          size={8}
          defaultValue={initial?.excluded_ingredients ?? []}
          className={input}
        >
          {[...byCategory.entries()].map(([category, items]) => (
            <optgroup key={category} label={capitalise(category.replaceAll("_", " "))}>
              {items.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium">Food budget</legend>
        <div className="flex flex-wrap gap-4">
          {BUDGET_LEVELS.map((b) => (
            <label key={b} className="flex items-center gap-2">
              <input
                type="radio"
                name="budget_level"
                value={b}
                defaultChecked={(initial?.budget_level ?? "moderate") === b}
              />
              {BUDGET_LABELS[b]}
            </label>
          ))}
        </div>
      </fieldset>

      <div className="flex flex-wrap gap-4">
        <label className="flex flex-col gap-1 font-medium">
          Meals per day
          <input
            name="meals_per_day"
            type="number"
            min={2}
            max={5}
            required
            defaultValue={initial?.meals_per_day ?? 3}
            className={`${input} w-28`}
          />
        </label>
        <label className="flex flex-col gap-1 font-medium">
          Daily energy target in kcal (optional)
          <input
            name="energy_target_kcal"
            type="number"
            min={500}
            max={6000}
            step={50}
            defaultValue={initial?.energy_target_kcal ?? ""}
            className={`${input} w-40`}
          />
        </label>
      </div>
      <p className="-mt-3 text-sm text-muted">
        Leave the target empty if you don&apos;t have one from a professional: plans then aim for a
        typical adult range.
      </p>

      <div role="status" aria-live="polite" data-testid="preferences-status">
        {state.status === "saved" && <p>Preferences saved.</p>}
        {state.status === "error" && <p className="text-danger">{state.message}</p>}
      </div>
      <button
        type="submit"
        disabled={pending}
        className="self-start rounded-md border border-border px-4 py-2 font-medium hover:bg-surface disabled:opacity-60"
      >
        {pending ? "Saving…" : "Save preferences"}
      </button>
    </form>
  );
}
