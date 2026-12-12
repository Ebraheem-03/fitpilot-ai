import type { TrainingPlanResource } from "@fitpilot/exercise-contracts";
import { ChangeSummary } from "./ChangeSummary";
import { DecisionButtons } from "./DecisionButtons";
import { SOURCE_LABELS } from "./labels";
import type { ExerciseIndex } from "./PlanView";

/**
 * Changes waiting for the member (FR-02, FR-10). A proposal is stored but is NOT their plan until
 * they accept it; it says who suggested it, why, and exactly what it would change.
 */
export function PendingProposals({
  proposals,
  exercises,
}: {
  proposals: TrainingPlanResource[];
  exercises: ExerciseIndex;
}) {
  if (proposals.length === 0) return null;
  return (
    <section aria-labelledby="proposals-heading" className="flex flex-col gap-3">
      <h2 id="proposals-heading" className="text-lg font-semibold">
        Waiting for your decision
      </h2>
      <p className="text-sm text-muted">
        Nothing here is part of your plan until you accept it. Your current plan stays as it is.
      </p>
      <ul className="flex flex-col gap-3">
        {proposals.map((proposal) => (
          <li
            key={proposal.id}
            data-testid="pending-proposal"
            data-plan-source={proposal.source}
            className="flex flex-col gap-3 rounded-xl border border-border bg-surface p-5"
          >
            <div>
              <p className="font-medium">{SOURCE_LABELS[proposal.source]}</p>
              {proposal.reason && (
                <p className="text-sm text-muted" data-testid="proposal-reason">
                  Why: {proposal.reason}
                </p>
              )}
            </div>
            <ChangeSummary changes={proposal.changes} exercises={exercises} />
            <DecisionButtons planId={proposal.id} />
          </li>
        ))}
      </ul>
    </section>
  );
}
