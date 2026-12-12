import type { MealPlanValidationIssue } from "@fitpilot/exercise-contracts";
import { ISSUE_EXPLANATIONS } from "./labels";

/** A drafted meal plan that failed the checks after one repair. The draft is never shown. */
export function MealNeedsReviewNotice({ issues }: { issues: MealPlanValidationIssue[] }) {
  const codes = [...new Set(issues.map((i) => i.code))];
  return (
    <section
      aria-labelledby="meal-review-heading"
      data-testid="meal-needs-review"
      className="rounded-xl border border-border bg-surface p-5"
    >
      <h2 id="meal-review-heading" className="font-semibold">
        Your latest meal plan didn&apos;t pass our checks
      </h2>
      <p className="mt-1 text-muted">
        We are not showing it, and nothing was made up to replace it. Your current plan, if you have
        one, stays as it is.
      </p>
      <ul className="mt-2 list-disc pl-5">
        {codes.map((code) => (
          <li key={code}>{ISSUE_EXPLANATIONS[code]}</li>
        ))}
      </ul>
    </section>
  );
}
