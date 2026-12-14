"use client";

import { GYM_LIMITS } from "@fitpilot/exercise-contracts";
import { useActionState, useId } from "react";
import { SHARING_SCOPE } from "@/lib/gym-labels";
import { joinGymAction } from "./actions";
import { JOIN_ERRORS, JOIN_IDLE, message } from "./state";

const field = "rounded-md border border-border bg-background px-3 py-2";

/**
 * Join a gym with the code it gave you (FR-11, ADR-0016 §1). Joining shares your training with
 * the gym's trainers, so the form says exactly what they see and asks for an explicit tick.
 */
export function JoinGymForm() {
  const [state, formAction, pending] = useActionState(joinGymAction, JOIN_IDLE);
  const id = useId();
  return (
    <form
      action={formAction}
      aria-labelledby={`${id}-heading`}
      aria-busy={pending}
      data-testid="join-gym-form"
      className="flex flex-col gap-4 rounded-xl border border-border p-5"
    >
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        Join a gym
      </h2>
      <p className="text-sm text-muted">
        Ask your gym for its join code. You can belong to one gym at a time.
      </p>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-code`} className="text-sm font-medium">
          Join code
        </label>
        <input
          id={`${id}-code`}
          name="join_code"
          required
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          minLength={GYM_LIMITS.joinCodeLength}
          maxLength={GYM_LIMITS.joinCodeLength}
          aria-describedby={`${id}-code-hint`}
          className={`${field} w-48 font-mono tracking-widest uppercase`}
        />
        <span id={`${id}-code-hint`} className="text-sm text-muted">
          10 letters and numbers.
        </span>
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-name`} className="text-sm font-medium">
          Your name at this gym
        </label>
        <input
          id={`${id}-name`}
          name="display_name"
          required
          autoComplete="nickname"
          maxLength={GYM_LIMITS.displayName.max}
          aria-describedby={`${id}-name-hint`}
          className={`${field} w-full max-w-xs`}
        />
        <span id={`${id}-name-hint`} className="text-sm text-muted">
          Your trainer and the gym&apos;s admins see this name, nothing else about who you are.
        </span>
      </div>
      <div className="flex items-start gap-2">
        <input
          id={`${id}-consent`}
          type="checkbox"
          name="sharing_consent"
          required
          aria-describedby={`${id}-scope`}
          className="mt-1"
        />
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-consent`} className="font-medium">
            I agree that this gym&apos;s trainers can see my training
          </label>
          <p id={`${id}-scope`} className="text-sm" data-testid="sharing-scope">
            {SHARING_SCOPE} Leaving the gym ends their access at once.
          </p>
        </div>
      </div>
      <div>
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
        >
          {pending ? "Joining…" : "Join gym"}
        </button>
      </div>
      <div role="status" aria-live="polite">
        {state.status === "joined" && <p>You joined {state.gymName}.</p>}
        {state.status === "error" && (
          <p role="alert" className="text-danger" data-testid={`join-error-${state.code}`}>
            {message(JOIN_ERRORS, state.code)}
          </p>
        )}
      </div>
    </form>
  );
}
