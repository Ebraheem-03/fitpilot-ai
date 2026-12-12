import type { PlanChangeRecord } from "@fitpilot/exercise-contracts";
import { capitalise, describeChange } from "./labels";
import type { ExerciseIndex } from "./PlanView";

/** What a version changed, one line per exercise (FR-02: the history says what changed). */
export function ChangeSummary({
  changes,
  exercises,
}: {
  changes: PlanChangeRecord[];
  exercises: ExerciseIndex;
}) {
  if (changes.length === 0) return null;
  const nameOf = (id: string) => exercises.get(id)?.name ?? id.replaceAll("_", " ");
  return (
    <ul className="list-disc pl-5 text-sm" data-testid="change-summary">
      {changes.map((change, i) => (
        <li key={`${change.day_of_week}-${change.before.exercise_id}-${i}`}>
          <span className="font-medium">{capitalise(change.day_of_week)}:</span>{" "}
          {describeChange(change, nameOf)}
        </li>
      ))}
    </ul>
  );
}
