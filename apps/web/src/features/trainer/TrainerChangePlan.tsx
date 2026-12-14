"use client";

import {
  MODIFICATION_LIMITS,
  type PlannedExercise,
  type TrainingPlan,
} from "@fitpilot/exercise-contracts";
import { useActionState, useId, useRef, useState } from "react";
import { changeMemberPlanAction } from "./actions";
import { CHANGE_ERRORS, CHANGE_IDLE, message } from "./state";

export interface ExerciseOption {
  id: string;
  name: string;
}

const field = "rounded-md border border-border bg-background px-3 py-2";
const capitalise = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/**
 * The trainer's "Change plan" (FR-11, ADR-0016 §4), in the same shape as the member's "Change this
 * exercise": adjust sets, reps or seconds and rest, or swap for another approved exercise. A reason
 * is required (the member sees it). The change applies at once as a new version; whatever the
 * plan's checks refuse is shown with the reasons and nothing is saved. One Idempotency-Key per
 * intent, like every plan change.
 */
export function TrainerChangePlan({
  memberId,
  memberName,
  plan,
  names,
  swapOptions,
}: {
  memberId: string;
  memberName: string;
  plan: TrainingPlan;
  names: ReadonlyMap<string, string>;
  /** approved exercises; the API checks the member's equipment and session length */
  swapOptions: ExerciseOption[];
}) {
  const [state, formAction, pending] = useActionState(changeMemberPlanAction, CHANGE_IDLE);
  const key = useRef<string | null>(null);
  const id = useId();
  const targets = plan.days.flatMap((day) =>
    day.exercises.map((exercise) => ({ day: day.day_of_week, exercise })),
  );
  const [target, setTarget] = useState(
    targets[0] ? `${targets[0].day}|${targets[0].exercise.exercise_id}` : "",
  );
  const [kind, setKind] = useState<"adjust" | "swap">("adjust");
  // controlled, so a refused change keeps what the trainer typed (React resets uncontrolled fields)
  const [reason, setReason] = useState("");
  const [swapTo, setSwapTo] = useState("");
  const nameOf = (exerciseId: string) => names.get(exerciseId) ?? exerciseId.replaceAll("_", " ");
  const selected = targets.find((t) => `${t.day}|${t.exercise.exercise_id}` === target)?.exercise;

  function submit(form: FormData) {
    if (state.status === "changed" || key.current === null) key.current = crypto.randomUUID();
    form.set("idempotency_key", key.current);
    formAction(form);
  }

  return (
    <form
      action={submit}
      aria-labelledby={`${id}-heading`}
      aria-busy={pending}
      data-testid="trainer-change-form"
      className="flex flex-col gap-3 rounded-xl border border-border p-5"
    >
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        Change {memberName}&apos;s plan
      </h2>
      <p className="text-sm text-muted">
        Your change applies at once as a new version. {memberName} sees &ldquo;Changed by your
        trainer&rdquo; with your reason.
      </p>
      <input type="hidden" name="member_id" value={memberId} />
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-target`} className="text-sm font-medium">
          Exercise to change
        </label>
        <select
          id={`${id}-target`}
          name="target"
          required
          value={target}
          onChange={(e) => setTarget(e.target.value)}
          className={`${field} w-fit`}
        >
          {targets.map((t) => (
            <option
              key={`${t.day}|${t.exercise.exercise_id}`}
              value={`${t.day}|${t.exercise.exercise_id}`}
            >
              {capitalise(t.day)} · {nameOf(t.exercise.exercise_id)}
            </option>
          ))}
        </select>
      </div>
      <fieldset className="flex flex-wrap gap-4">
        <legend className="text-sm font-semibold">What do you want to do?</legend>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name="kind"
            value="adjust"
            checked={kind === "adjust"}
            onChange={() => setKind("adjust")}
          />
          Change sets, {selected?.duration_s != null ? "seconds" : "reps"} or rest
        </label>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name="kind"
            value="swap"
            checked={kind === "swap"}
            onChange={() => setKind("swap")}
            disabled={swapOptions.length === 0}
          />
          Swap for another exercise
        </label>
      </fieldset>
      {kind === "adjust" && selected ? (
        <Prescription key={target} planned={selected} />
      ) : kind === "swap" ? (
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-new`} className="text-sm font-medium">
            New exercise
          </label>
          <select
            id={`${id}-new`}
            name="new_exercise_id"
            required
            value={swapTo}
            onChange={(e) => setSwapTo(e.target.value)}
            aria-describedby={`${id}-new-hint`}
            className={`${field} w-fit`}
          >
            <option value="" disabled>
              Choose an exercise
            </option>
            {swapOptions
              .filter((o) => o.id !== selected?.exercise_id)
              .map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
          </select>
          <span id={`${id}-new-hint`} className="text-sm text-muted">
            Approved exercises only. The plan&apos;s checks (equipment, session length) still apply.
          </span>
        </div>
      ) : null}
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-reason`} className="text-sm font-medium">
          Reason (shown to {memberName})
        </label>
        <input
          id={`${id}-reason`}
          name="reason"
          required
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          maxLength={MODIFICATION_LIMITS.reasonLength}
          aria-describedby={`${id}-reason-hint`}
          className={`${field} w-full max-w-lg`}
        />
        <span id={`${id}-reason-hint`} className="text-sm text-muted">
          Up to {MODIFICATION_LIMITS.reasonLength} characters. Describe training only.
        </span>
      </div>
      <div>
        <button
          type="submit"
          disabled={pending || targets.length === 0}
          className="rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
        >
          {pending ? "Checking…" : "Change plan"}
        </button>
      </div>
      <div role="status" aria-live="polite" data-testid="trainer-change-status">
        {state.status === "changed" && (
          <p data-testid="trainer-change-done">
            {state.replayed ? "That change was already saved" : "Saved"}: version {state.version} is
            now {memberName}&apos;s plan.
          </p>
        )}
        {state.status === "error" && (
          <div
            role="alert"
            className="text-danger"
            data-testid={`trainer-change-error-${state.code}`}
          >
            <p>{message(CHANGE_ERRORS, state.code)}</p>
            {state.issues.length > 0 && (
              <ul className="list-disc pl-5">
                {state.issues.map((issue, i) => (
                  <li key={`${issue.code}-${i}`}>{issue.message}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </form>
  );
}

function Prescription({ planned }: { planned: PlannedExercise }) {
  const timed = planned.duration_s !== null;
  return (
    <div className="flex flex-wrap gap-4">
      <NumberField label="Sets" name="sets" value={planned.sets} min={1} max={6} />
      {timed ? (
        <NumberField
          label="Seconds per set"
          name="duration_s"
          value={planned.duration_s ?? 30}
          min={10}
          max={180}
        />
      ) : (
        <NumberField label="Reps per set" name="reps" value={planned.reps ?? 10} min={1} max={30} />
      )}
      <NumberField
        label="Rest between sets (s)"
        name="rest_s"
        value={planned.rest_s}
        min={15}
        max={240}
      />
    </div>
  );
}

function NumberField(props: {
  label: string;
  name: string;
  value: number;
  min: number;
  max: number;
}) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-sm font-medium">{props.label}</span>
      <input
        type="number"
        name={props.name}
        defaultValue={props.value}
        min={props.min}
        max={props.max}
        step={1}
        required
        inputMode="numeric"
        className={`${field} w-28`}
      />
    </label>
  );
}
