import type { PlanVersionSummary } from "@fitpilot/exercise-contracts";
import { TRAINER_SOURCE_LABELS, formatDate } from "@/lib/gym-labels";

const STATUS: Record<PlanVersionSummary["status"], string> = {
  active: "Current",
  needs_review: "Failed the checks",
  superseded: "Earlier version",
  proposed: "Waiting for the member",
  declined: "Declined by the member",
  expired: "Out of date",
};

/** The member's plan versions, newest first, with who made each one and why. */
export function TrainerPlanVersions({ versions }: { versions: PlanVersionSummary[] }) {
  return (
    <section aria-labelledby="trainer-versions-heading" className="flex flex-col gap-2">
      <h2 id="trainer-versions-heading" className="text-lg font-semibold">
        Plan versions
      </h2>
      {versions.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border p-5">No plan versions yet.</p>
      ) : (
        <ol className="flex flex-col divide-y divide-border rounded-xl border border-border">
          {versions.map((v) => (
            <li
              key={v.id}
              data-testid="trainer-plan-version"
              data-plan-source={v.source}
              className="flex flex-col gap-0.5 px-4 py-3"
            >
              <p className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-medium">Version {v.version}</span>
                <span className="text-sm text-muted">
                  {STATUS[v.status]} · {formatDate(v.created_at)}
                </span>
              </p>
              <p className="text-sm" data-testid="trainer-plan-version-source">
                {TRAINER_SOURCE_LABELS[v.source]}
                {v.reason && <span className="text-muted">. Why: {v.reason}</span>}
              </p>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
