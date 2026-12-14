"use client";

import { ESCALATION_REASONS, GYM_LIMITS } from "@fitpilot/exercise-contracts";
import { useActionState, useId } from "react";
import { TRAINER_REASON_LABELS, nameOrFallback } from "@/lib/gym-labels";
import { raiseEscalationAction } from "./actions";
import { QUEUE_ERRORS, RAISE_IDLE, message } from "./state";

const field = "rounded-md border border-border bg-background px-3 py-2";

/** The trainer raises an escalation for one of their members (one member fixed, or a choice). */
export function RaiseEscalation({
  members,
}: {
  members: { member_id: string; display_name: string | null }[];
}) {
  const [state, formAction, pending] = useActionState(raiseEscalationAction, RAISE_IDLE);
  const id = useId();
  if (members.length === 0) return null;
  const only = members.length === 1 ? members[0]! : null;
  return (
    <form
      action={formAction}
      aria-labelledby={`${id}-heading`}
      aria-busy={pending}
      className="flex flex-col gap-3 rounded-xl border border-border p-5"
    >
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        Raise an escalation
      </h2>
      {only ? (
        <input type="hidden" name="member_id" value={only.member_id} />
      ) : (
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-member`} className="text-sm font-medium">
            Member
          </label>
          <select
            id={`${id}-member`}
            name="member_id"
            required
            defaultValue=""
            className={`${field} w-fit`}
          >
            <option value="" disabled>
              Choose a member
            </option>
            {members.map((m) => (
              <option key={m.member_id} value={m.member_id}>
                {nameOrFallback(m.display_name)}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-reason`} className="text-sm font-medium">
          Reason
        </label>
        <select
          id={`${id}-reason`}
          name="reason_code"
          required
          defaultValue=""
          className={`${field} w-fit`}
        >
          <option value="" disabled>
            Choose a reason
          </option>
          {ESCALATION_REASONS.map((r) => (
            <option key={r} value={r}>
              {TRAINER_REASON_LABELS[r]}
            </option>
          ))}
        </select>
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-note`} className="text-sm font-medium">
          Note (optional)
        </label>
        <textarea
          id={`${id}-note`}
          name="note"
          rows={2}
          maxLength={GYM_LIMITS.noteLength}
          className={`${field} w-full max-w-lg`}
        />
      </div>
      <div>
        <button
          type="submit"
          disabled={pending}
          className="rounded-md border border-border px-4 py-2 font-medium hover:bg-surface disabled:opacity-60"
        >
          Raise escalation
        </button>
      </div>
      <div role="status" aria-live="polite">
        {state.status === "raised" && <p>Escalation raised. It is in your queue.</p>}
        {state.status === "error" && (
          <p role="alert" className="text-danger">
            {message(QUEUE_ERRORS, state.code)}
          </p>
        )}
      </div>
    </form>
  );
}
