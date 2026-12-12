"use client";

import type { PlannedExercise } from "@fitpilot/exercise-contracts";
import Link from "next/link";
import { useActionState, useId, useRef, useState } from "react";
import { proposeChangeAction } from "./actions";
import { CHANGE_IDLE } from "./change-state";
import { CHANGE_ISSUE_EXPLANATIONS, changeErrorMessage, capitalise } from "./labels";

export interface SwapOption {
  id: string;
  name: string;
}

/**
 * "Change this exercise" (FR-02): adjust sets, reps or seconds, and rest, or swap it for another
 * approved exercise the member's equipment allows. "Review the change" stores a PROPOSAL; the
 * member accepts or declines it in the list above the plan. Whatever the server refuses is shown
 * with its reasons, and nothing is saved. One idempotency key per intent, like plan generation.
 */
export function ChangeExercise({
  day,
  planned,
  name,
  swapOptions,
  blocked,
}: {
  day: string;
  planned: PlannedExercise;
  name: string;
  swapOptions: SwapOption[];
  /** a proposal is already waiting: decide on it first */
  blocked: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<"adjust" | "swap">("adjust");
  const [state, formAction, pending] = useActionState(proposeChangeAction, CHANGE_IDLE);
  const key = useRef<string | null>(null);
  const id = useId();
  const timed = planned.duration_s !== null;

  function submit(form: FormData) {
    if (state.status === "proposed" || key.current === null) key.current = crypto.randomUUID();
    form.set("idempotency_key", key.current);
    formAction(form);
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        disabled={blocked}
        aria-describedby={blocked ? `${id}-blocked` : undefined}
        className="w-fit text-sm font-medium underline disabled:no-underline disabled:opacity-60"
      >
        Change this exercise<span className="sr-only">: {name}</span>
        {blocked && (
          <span id={`${id}-blocked`} className="sr-only">
            . Decide on the change waiting for you first.
          </span>
        )}
      </button>
    );
  }

  return (
    <form
      action={submit}
      data-testid="change-form"
      aria-label={`Change ${name} on ${capitalise(day)}`}
      className="mt-2 flex flex-col gap-3 rounded-lg border border-border p-4"
      aria-busy={pending}
    >
      <input type="hidden" name="day_of_week" value={day} />
      <input type="hidden" name="exercise_id" value={planned.exercise_id} />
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
          Change sets, {timed ? "seconds" : "reps"} or rest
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

      {kind === "adjust" ? (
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
            <NumberField
              label="Reps per set"
              name="reps"
              value={planned.reps ?? 10}
              min={1}
              max={30}
            />
          )}
          <NumberField
            label="Rest between sets (s)"
            name="rest_s"
            value={planned.rest_s}
            min={15}
            max={240}
          />
        </div>
      ) : (
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-new`} className="text-sm font-medium">
            New exercise
          </label>
          <select
            id={`${id}-new`}
            name="new_exercise_id"
            required
            defaultValue=""
            aria-describedby={`${id}-new-hint`}
            className="w-fit rounded-md border border-border bg-background px-3 py-2"
          >
            <option value="" disabled>
              Choose an exercise
            </option>
            {swapOptions.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
          <span id={`${id}-new-hint`} className="text-sm text-muted">
            Only approved exercises your equipment allows. Sets and rest carry over.
          </span>
        </div>
      )}

      <label className="flex flex-col gap-1">
        <span className="text-sm font-medium">Why? (optional)</span>
        <input
          type="text"
          name="reason"
          maxLength={200}
          className="rounded-md border border-border bg-background px-3 py-2"
        />
      </label>

      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
        >
          {pending ? "Checking…" : "Review the change"}
        </button>
        <button
          type="button"
          onClick={() => setOpen(false)}
          className="rounded-md border border-border px-4 py-2 font-medium hover:bg-surface"
        >
          Close
        </button>
      </div>

      <div role="status" aria-live="polite" data-testid="change-status">
        {/* only while it is still waiting: once decided, the page above says what happened */}
        {state.status === "proposed" && blocked && (
          <p data-testid="change-proposed">
            {state.replayed ? "That change was already saved" : "Change ready"}: version{" "}
            {state.version} is waiting for your decision.{" "}
            <Link href="#proposals-heading" className="font-medium underline">
              Review it
            </Link>
          </p>
        )}
        {state.status === "error" && (
          <div data-testid={`change-error-${state.code}`} role="alert" className="text-danger">
            <p>{changeErrorMessage(state.code, state.retryAfterS).title}</p>
            {state.issues.length > 0 && (
              <ul className="list-disc pl-5" data-testid="change-issues">
                {state.issues.map((issue, i) => (
                  <li key={`${issue.code}-${i}`}>
                    {CHANGE_ISSUE_EXPLANATIONS[issue.code]} ({issue.message})
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </form>
  );
}

function NumberField({
  label,
  name,
  value,
  min,
  max,
}: {
  label: string;
  name: string;
  value: number;
  min: number;
  max: number;
}) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-sm font-medium">{label}</span>
      <input
        type="number"
        name={name}
        defaultValue={value}
        min={min}
        max={max}
        step={1}
        required
        inputMode="numeric"
        className="w-28 rounded-md border border-border bg-background px-3 py-2"
      />
    </label>
  );
}
