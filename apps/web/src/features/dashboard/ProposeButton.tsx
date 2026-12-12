"use client";

import Link from "next/link";
import { useActionState } from "react";
import { proposeAdjustmentsAction } from "./actions";
import { PROPOSE_ERRORS, PROPOSE_UNKNOWN } from "./labels";
import { PROPOSE_IDLE } from "./propose-state";

/**
 * Stores the current suggestions as one proposal. It is not their plan until they accept it; the
 * message after the click is the API's answer, never assumed.
 */
export function ProposeButton({ disabled }: { disabled: boolean }) {
  const [state, formAction, pending] = useActionState(proposeAdjustmentsAction, PROPOSE_IDLE);
  return (
    <form action={formAction} className="flex flex-col gap-2" aria-busy={pending}>
      <div>
        <button
          type="submit"
          disabled={disabled || pending || state.status === "proposed"}
          className="rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
        >
          {pending ? "Saving…" : "Review these changes"}
        </button>
      </div>
      <div role="status" aria-live="polite" data-testid="propose-status">
        {state.status === "proposed" && (
          <p data-testid="propose-done">
            Saved as a suggestion waiting for your decision. Your plan is unchanged.{" "}
            <Link href="/app/plan" className="font-medium underline">
              See it on your plan
            </Link>
          </p>
        )}
        {state.status === "error" && (
          <p data-testid={`propose-error-${state.code}`} className="text-danger">
            {state.code === "unknown" ? PROPOSE_UNKNOWN : PROPOSE_ERRORS[state.code]}
          </p>
        )}
      </div>
    </form>
  );
}
