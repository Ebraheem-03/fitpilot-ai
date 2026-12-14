import type { TrainingPlanResource } from "@fitpilot/exercise-contracts";
import { SOURCE_LABELS } from "./labels";

/** The current version came from the member's trainer (FR-11, ADR-0016 §4): say so, with the
 * trainer's reason. Nothing for any other source. */
export function TrainerChangeNotice({ plan }: { plan: TrainingPlanResource }) {
  if (plan.source !== "trainer") return null;
  return (
    <p
      data-testid="trainer-change-notice"
      className="rounded-xl border border-border bg-surface p-4"
    >
      <span className="font-semibold">{SOURCE_LABELS.trainer}</span>
      {plan.reason && <span>: {plan.reason}</span>}
    </p>
  );
}
