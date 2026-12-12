"use client";

import Link from "next/link";
import { useActionState } from "react";
import { decideProposalAction } from "./actions";
import { DECISION_IDLE } from "./change-state";
import { CHANGE_ISSUE_EXPLANATIONS, changeErrorMessage } from "./labels";

/**
 * Accept or decline a proposed change. Accepting is the only way a proposal becomes the member's
 * plan; the message after it is the API's answer, never assumed.
 */
export function DecisionButtons({ planId }: { planId: string }) {
  const [state, formAction, pending] = useActionState(decideProposalAction, DECISION_IDLE);
  const finished = state.status === "confirmed" || state.status === "declined";
  return (
    <form action={formAction} className="flex flex-col gap-2" aria-busy={pending}>
      <input type="hidden" name="plan_id" value={planId} />
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          name="decision"
          value="confirm"
          disabled={pending || finished}
          className="rounded-md bg-brand px-4 py-2 font-medium text-brand-foreground hover:bg-brand-hover disabled:opacity-60"
        >
          Accept this change
        </button>
        <button
          type="submit"
          name="decision"
          value="decline"
          disabled={pending || finished}
          className="rounded-md border border-border px-4 py-2 font-medium hover:bg-surface disabled:opacity-60"
        >
          Decline
        </button>
      </div>
      <div role="status" aria-live="polite" data-testid="decision-status">
        {state.status === "confirmed" && (
          <p data-testid="decision-confirmed">
            Done: version {state.version} is now your plan.{" "}
            <Link href="/app/plan" className="font-medium underline">
              See your plan
            </Link>
          </p>
        )}
        {state.status === "declined" && (
          <p data-testid="decision-declined">Declined. Your plan is unchanged.</p>
        )}
        {state.status === "error" && (
          <div data-testid={`decision-error-${state.code}`} className="text-danger">
            <p>{changeErrorMessage(state.code, state.retryAfterS).title}</p>
            {state.issues.length > 0 && (
              <ul className="list-disc pl-5">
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
