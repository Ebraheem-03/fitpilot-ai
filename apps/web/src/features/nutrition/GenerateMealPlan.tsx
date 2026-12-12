"use client";

import { useActionState, useRef } from "react";
import { generateMealPlanAction } from "./actions";
import { errorMessage } from "./labels";
import { ReferralNotice } from "./ReferralNotice";
import { IDLE, type MealGenerateState } from "./state";

const QUESTIONS = [
  {
    name: "medical_condition",
    label:
      "I have a medical condition that affects what I can eat (for example diabetes or kidney disease)",
  },
  { name: "pregnant_or_breastfeeding", label: "I am pregnant or breastfeeding" },
  { name: "eating_disorder", label: "I have or have had an eating disorder" },
] as const;

/**
 * The screening questions and the generate button. One idempotency key per intent: kept until a
 * plan comes back, so a retry after a failure can't make two plans (as GenerateButton for plans).
 */
export function GenerateMealPlan({ hasPlan }: { hasPlan: boolean }) {
  const [state, formAction, pending] = useActionState(generateMealPlanAction, IDLE);
  const key = useRef<string | null>(null);

  function submit(form: FormData) {
    if (state.status === "plan" || key.current === null) key.current = crypto.randomUUID();
    form.set("idempotency_key", key.current);
    formAction(form);
  }

  const label = hasPlan ? "Make a new meal plan" : "Make my meal plan";
  return (
    <form action={submit} className="flex flex-col gap-4" aria-busy={pending}>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 font-medium">Before we plan your meals</legend>
        <p className="text-sm text-muted">
          Tick any that apply. Your answers are used only for this request and are not saved.
        </p>
        {QUESTIONS.map((q) => (
          <label key={q.name} className="flex items-start gap-2">
            <input type="checkbox" name={q.name} className="mt-1" />
            {q.label}
          </label>
        ))}
      </fieldset>
      <div>
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
        >
          {pending ? "Planning your meals…" : label}
        </button>
      </div>
      <div role="status" aria-live="polite" data-testid="meal-generate-status">
        {pending && (
          <p className="text-muted">The coach is working on it. This can take a moment.</p>
        )}
        {!pending && <Outcome state={state} />}
      </div>
    </form>
  );
}

function Outcome({ state }: { state: MealGenerateState }) {
  switch (state.status) {
    case "idle":
      return null;
    case "referral":
      return <ReferralNotice reasons={state.reasons} message={state.message} />;
    case "plan":
      return state.planStatus === "needs_review" ? (
        <p data-testid="meal-generate-needs-review">
          The new meal plan didn&apos;t pass our checks, so it isn&apos;t shown. Your current plan,
          if you have one, stays as it is.
        </p>
      ) : (
        <p data-testid="meal-generate-done">
          {state.replayed ? "That meal plan was already made" : "Your new meal plan is ready"}{" "}
          (version {state.version}).
        </p>
      );
    case "error":
      return (
        <p data-testid={`meal-generate-error-${state.code}`} className="text-danger">
          {errorMessage(state.code, state.retryAfterS).title}
        </p>
      );
  }
}
