import type { TrainingPlanResource } from "@fitpilot/exercise-contracts";
import Link from "next/link";
import { ChangeSummary } from "./ChangeSummary";
import { SOURCE_LABELS, STATUS_LABELS } from "./labels";
import type { ExerciseIndex } from "./PlanView";

const date = new Intl.DateTimeFormat("en", { dateStyle: "medium" });

const changeCount = (n: number) => `${n} ${n === 1 ? "exercise" : "exercises"} changed`;

/** Every version of the member's plan, newest first (FR-02: current plan and previous versions). */
export function PlanVersions({
  plans,
  exercises,
}: {
  plans: TrainingPlanResource[];
  /** with it, each changed version lists what it changed under its row */
  exercises?: ExerciseIndex;
}) {
  if (plans.length === 0) return null;
  return (
    <section aria-labelledby="versions-heading" className="flex flex-col gap-2">
      <h2 id="versions-heading" className="text-lg font-semibold">
        Plan versions
      </h2>
      <ul className="flex flex-col divide-y divide-border rounded-xl border border-border">
        {plans.map((plan) => (
          <li
            key={plan.id}
            data-testid="plan-version"
            data-plan-status={plan.status}
            data-plan-source={plan.source}
          >
            <Link
              href={`/app/plan/${plan.id}`}
              className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3 hover:bg-surface"
            >
              <span>
                <span className="font-medium">Version {plan.version}</span>
                {plan.source !== "generated" && (
                  <span className="block text-sm text-muted" data-testid="plan-version-source">
                    {SOURCE_LABELS[plan.source]} · {changeCount(plan.changes.length)}
                  </span>
                )}
              </span>
              <span className="text-sm text-muted">
                {STATUS_LABELS[plan.status]} · {date.format(new Date(plan.created_at))}
              </span>
            </Link>
            {exercises && plan.changes.length > 0 && (
              <div className="px-4 pb-3">
                {plan.reason && <p className="text-sm text-muted">Why: {plan.reason}</p>}
                <ChangeSummary changes={plan.changes} exercises={exercises} />
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
